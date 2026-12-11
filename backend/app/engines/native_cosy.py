"""Pinned audio.cpp C ABI, loaded only inside the managed inference/probe worker."""

from __future__ import annotations

import ctypes as c
import os
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from .. import bundles, compute
from ..schemas import ComputeChoice

P = c.c_void_p
S = c.c_char_p
Int = c.c_int
N = c.c_size_t
FP = c.POINTER(c.c_float)


class ModelConfig(c.Structure):
    _fields_ = [(name, S) for name in ("family_hint", "config_id", "weight_id", "model_spec_override")]


class BackendConfig(c.Structure):
    _fields_ = [("backend", S), ("device", Int), ("threads", Int)]


class NativeLibrary:
    def __init__(self, folder: Path):
        self.dll_directory = os.add_dll_directory(str(folder))
        self.core = c.CDLL(str(folder / "ggml-base.dll"))
        self.ggml = c.CDLL(str(folder / "ggml.dll"))
        self.api = c.CDLL(str(folder / "audiocpp.dll"))
        self.bind(self.ggml, "ggml_backend_load_all_from_path", None, S)(str(folder).encode("utf-8"))
        version = self.bind(self.api, "audiocpp_abi_version", c.c_uint32)()
        if version >> 16 != 0 or (version >> 8) & 255 < 6:
            raise ValueError("Несовместимый компонент CosyVoice GPU; восстановите его файлы")
        self.bind(self.api, "audiocpp_last_error", S)
        signatures: list[tuple[str, Any, list[Any]]] = [
            ("registry_create", Int, [S, c.POINTER(P)]),
            ("registry_free", None, [P]),
            ("model_load", Int, [P, S, c.POINTER(ModelConfig), P, c.POINTER(P)]),
            ("model_free", None, [P]),
            ("options_create", P, []),
            ("options_set", Int, [P, S, S]),
            ("options_free", None, [P]),
            ("session_create", Int, [P, S, S, c.POINTER(BackendConfig), P, c.POINTER(P)]),
            ("session_backend", Int, [P, c.POINTER(S), c.POINTER(Int), c.POINTER(S), c.POINTER(S)]),
            ("session_free", None, [P]),
            ("request_create", P, []),
            ("request_free", None, [P]),
            ("request_set_text", Int, [P, S, S]),
            ("request_set_option", Int, [P, S, S]),
            ("request_set_voice_audio", Int, [P, FP, N, Int, Int]),
            ("session_run", Int, [P, P, c.POINTER(P)]),
            ("result_audio", Int, [P, c.POINTER(FP), c.POINTER(N), c.POINTER(Int), c.POINTER(Int)]),
            ("result_free", None, [P]),
        ]
        for name, result, args in signatures:
            self.bind(self.api, "audiocpp_" + name, result, *args)

    @staticmethod
    def bind(library, name, result, *args):
        function = getattr(library, name)
        function.restype, function.argtypes = result, args
        return function

    def check(self, status: int) -> None:
        if status:
            detail = self.api.audiocpp_last_error().decode("utf-8", errors="replace")
            raise ValueError("CosyVoice GPU: " + detail)

    def devices(self, backend: str) -> list[dict]:
        count = self.bind(self.ggml, "ggml_backend_reg_count", N)
        get_reg = self.bind(self.ggml, "ggml_backend_reg_get", P, N)
        reg_name = self.bind(self.core, "ggml_backend_reg_name", S, P)
        dev_count = self.bind(self.core, "ggml_backend_reg_dev_count", N, P)
        get_dev = self.bind(self.core, "ggml_backend_reg_dev_get", P, P, N)
        description = self.bind(self.core, "ggml_backend_dev_description", S, P)
        memory = self.bind(self.core, "ggml_backend_dev_memory", None, P, c.POINTER(N), c.POINTER(N))
        rows = []
        for index in range(count()):
            reg = get_reg(index)
            if reg_name(reg).decode().lower() != backend:
                continue
            for device in range(dev_count(reg)):
                handle = get_dev(reg, device)
                free, total = N(), N()
                memory(handle, c.byref(free), c.byref(total))
                rows.append({"device": device, "name": description(handle).decode(), "memory": total.value})
        return rows


def ensure_selected(rows: list[dict], selected: ComputeChoice) -> None:
    if not any(row["device"] == selected.device and row["name"] == selected.name for row in rows):
        raise ValueError(
            "Выбранный GPU недоступен или список устройств изменился. Выберите его заново в настройках."
        )


class NativeCosy:
    sample_rate = 24000

    def __init__(self, threads: int, selected: ComputeChoice):
        self.library = NativeLibrary(compute.extract(compute.PROFILES[selected.backend][0]) / "libs")
        self.api = self.library.api
        self.registry, self.model, self.session = P(), P(), P()
        backend = "cuda" if selected.backend.startswith("cuda") else selected.backend
        ensure_selected(self.library.devices(backend), selected)
        self.prompts = compute.extract("cosyvoice3-native")
        options = self.api.audiocpp_options_create()
        try:
            self.library.check(self.api.audiocpp_registry_create(None, c.byref(self.registry)))
            config = ModelConfig(b"cosyvoice3", None, None, None)
            path = bundles.root("cosyvoice3-native") / "cosyvoice3-q8_0.gguf"
            self.library.check(
                self.api.audiocpp_model_load(
                    self.registry, str(path).encode("utf-8"), c.byref(config), None, c.byref(self.model)
                )
            )
            self.library.check(self.api.audiocpp_options_set(options, b"cosyvoice3.mem_saver", b"true"))
            device_config = BackendConfig(backend.encode(), selected.device, threads)
            self.library.check(
                self.api.audiocpp_session_create(
                    self.model, b"clon", b"offline", c.byref(device_config), options, c.byref(self.session)
                )
            )
            actual_backend, actual_device, name, description = S(), Int(), S(), S()
            self.library.check(
                self.api.audiocpp_session_backend(
                    self.session,
                    c.byref(actual_backend),
                    c.byref(actual_device),
                    c.byref(name),
                    c.byref(description),
                )
            )
            if (actual_backend.value or b"").decode() != backend or actual_device.value != selected.device:
                raise ValueError("Движок не применил выбранный GPU; генерация остановлена")
            self.compute_info = {
                "backend": selected.backend,
                "device": actual_device.value,
                "name": (description.value or b"").decode(),
            }
        except Exception:
            self.close()
            raise
        finally:
            self.api.audiocpp_options_free(options)

    def synthesize(self, text: str, request: dict):
        reference, transcript = request.get("reference"), request.get("reference_text", "").strip()
        if not reference:
            voice = request["voice"].removeprefix("cosyvoice3-")
            if voice not in {"F", "M"}:
                raise ValueError("Выберите голос CosyVoice или персональный профиль")
            reference = self.prompts / "prompts" / (voice + ".wav")
            transcript = (self.prompts / "prompts/text.txt").read_text(encoding="utf-8").strip()
        wave, rate = sf.read(reference, dtype="float32", always_2d=True)
        if not 3 <= len(wave) / rate <= 30 or not transcript:
            raise ValueError("Нужна запись 3–30 секунд и точный текст образца")
        if "<|" in text or "<|" in transcript:
            raise ValueError("Текст не должен содержать служебные токены модели <|…|>")
        wave = np.ascontiguousarray(wave.mean(axis=1), dtype=np.float32)
        handle, result = self.api.audiocpp_request_create(), P()
        try:
            check = self.library.check
            check(self.api.audiocpp_request_set_text(handle, text.encode("utf-8"), None))
            check(
                self.api.audiocpp_request_set_voice_audio(handle, wave.ctypes.data_as(FP), len(wave), rate, 1)
            )
            for key, value in {
                "reference_text": transcript,
                "template_name": "zero_shot",
                "speed": str(request.get("speech_rate", 1)),
                "seed": "1986",
            }.items():
                check(self.api.audiocpp_request_set_option(handle, key.encode(), value.encode("utf-8")))
            check(self.api.audiocpp_session_run(self.session, handle, c.byref(result)))
            samples, frames, sample_rate, channels = FP(), N(), Int(), Int()
            check(
                self.api.audiocpp_result_audio(
                    result, c.byref(samples), c.byref(frames), c.byref(sample_rate), c.byref(channels)
                )
            )
            if sample_rate.value != self.sample_rate or channels.value < 1:
                raise ValueError("CosyVoice вернула неверный формат аудио")
            return (
                np.ctypeslib.as_array(samples, shape=(frames.value * channels.value,))
                .copy()
                .reshape(-1, channels.value)
                .mean(axis=1)
            )
        finally:
            self.api.audiocpp_result_free(result)
            self.api.audiocpp_request_free(handle)

    def close(self):
        self.api.audiocpp_session_free(self.session)
        self.api.audiocpp_model_free(self.model)
        self.api.audiocpp_registry_free(self.registry)
        self.session, self.model, self.registry = P(), P(), P()
