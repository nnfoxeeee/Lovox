"""Pinned Russian neural models, used only inside the managed CPU worker."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
import soundfile as sf

from ..config import RESOURCE


def session(path: Path, threads: int):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class KokoroRussian:
    sample_rate = 24000

    def __init__(self, folder: Path, threads: int):
        from tiny_voca_ru.frontend import FullStress

        sys.path.insert(0, str(RESOURCE / "vendor/kokoro"))
        import ru_phonology

        self.phonology = ru_phonology
        self.folder = folder
        self.vocab = json.loads((folder / "config.json").read_text(encoding="utf-8"))["vocab"]
        self.stress = FullStress(model_path=folder / "omograph.onnx")
        self.net = session(folder / "onnx/model_quantized.onnx", threads)
        self.styles = {
            name: np.fromfile(folder / f"voices/{name}.bin", dtype=np.float32).reshape(510, 256)
            for name in ("masha", "sveta")
        }
        self.executable = RESOURCE / "components/espeak/espeak-ng.exe"
        if not self.executable.is_file():
            raise ValueError("Фонетический компонент Kokoro отсутствует. Переустановите Lovox.")

    def phonemes(self, text: str) -> str:
        marked = self.phonology.respell(self.phonology._plus_to_acute(self.stress.accentuate(text)).lower())
        output = []
        # eSpeak is a separate CLI phonemizer, never an audio source or an in-process DLL.
        # Preserve sentence punctuation: the CLI itself drops it from IPA output.
        for part in re.split(r"([;:,.!?—…“”«»()])", marked):
            if not part.strip():
                continue
            if re.fullmatch(r"[;:,.!?—…“”«»()]", part):
                output.append(part.replace("«", "(").replace("»", ")"))
                continue
            result = subprocess.run(
                [
                    str(self.executable),
                    "--path=" + str(self.folder),
                    "-q",
                    "-v",
                    "ru",
                    "--ipa=3",
                    "-b",
                    "1",
                    "--stdin",
                ],
                input=part,
                encoding="utf-8",
                capture_output=True,
                check=True,
                timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            ps = " ".join(result.stdout.split()).replace("\u200d", "^")
            ps = re.sub(r"\([a-z-]+\)", "", ps)
            for old, new in {"d^z": "ʣ", "d^ʒ": "ʤ", "t^s": "ʦ", "t^ʃ": "ʧ"}.items():
                ps = ps.replace(old, new)
            output.append(ps.replace("^", "").replace("-", ""))
        ps = " ".join(output)
        for old, new in self.phonology.NORMALIZE.items():
            ps = ps.replace(old, new)
        ps = self.phonology.lengthen_sch(self.phonology.reduce_vowels(ps))
        unknown = {c for c in ps if c not in self.vocab and c != " "}
        if unknown:
            raise ValueError("Kokoro не поддерживает символы произношения: " + ", ".join(sorted(unknown)))
        return ps

    def synthesize(self, text: str, request: dict) -> np.ndarray:
        ps = self.phonemes(text)
        ids = [self.vocab[c] for c in ps if c in self.vocab]
        if not 0 < len(ids) <= 510:
            raise ValueError("Слишком длинная фраза для Kokoro. Разделите её на предложения.")
        style = self.styles[request["voice"].removeprefix("kokoro-ru-")][len(ids) - 1][None]
        return self.net.run(
            None,
            {
                "input_ids": np.array([[0, *ids, 0]], dtype=np.int64),
                "style": style,
                "speed": np.array([request.get("speech_rate", 1)], dtype=np.float32),
            },
        )[0].reshape(-1)


class F5Russian:
    sample_rate = 24000

    def __init__(self, folder: Path, threads: int):
        self.on_progress = lambda value: None
        self.pre = session(folder / "F5_Preprocess.onnx", threads)
        self.net = session(folder / "F5_Transformer.onnx", threads)
        self.decoder = session(folder / "F5_Decode.onnx", threads)
        self.meta = session(folder / "F5_Metadata.onnx", threads).get_modelmeta().custom_metadata_map
        self.vocab = {
            c: i for i, c in enumerate((folder / "vocab.txt").read_text(encoding="utf-8").splitlines())
        }

    def synthesize(self, text: str, request: dict) -> np.ndarray:
        from .alternative import reference_24k

        reference = Path(request["reference"])
        audio, rate = sf.read(reference, dtype="float32")
        if rate != 24000:
            audio, rate = sf.read(reference_24k(reference), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        ref_text = request["reference_text"].strip()
        if not ref_text or not 3 <= len(audio) / rate <= 30:
            raise ValueError("Для F5 нужна запись 3–30 секунд и точный текст этой записи.")
        combined = ref_text.rstrip() + " " + text
        unknown = {c for c in combined if c not in self.vocab}
        if unknown:
            raise ValueError("F5 не поддерживает символы: " + ", ".join(sorted(unknown)))
        ids = np.array([[self.vocab[c] for c in combined]], np.int32)
        hop = int(self.meta["hop_length"])
        frames = len(audio) // hop
        duration = frames + int(frames * len(text) / len(ref_text) / request.get("speech_rate", 1)) + 15
        if duration > 4096:
            raise ValueError("Слишком длинная пара образца и текста для F5; сократите образец или фразу.")
        dtype = {"tensor(int16)": np.int16, "tensor(float16)": np.float16, "tensor(float)": np.float32}[
            self.pre.get_inputs()[0].type
        ]
        encoded = (
            np.clip(audio * 32767, -32768, 32767).astype(np.int16)
            if dtype == np.int16
            else audio.astype(dtype)
        )
        noise, cos, sin, cond, drop, ref_len, rms, tail = self.pre.run(
            None,
            {
                "audio": encoded.reshape(1, 1, -1),
                "text_ids": ids,
                "max_duration": np.array([duration], np.int64),
            },
        )
        for step in range(int(self.meta["nfe_step"])):
            noise = self.net.run(
                None,
                {
                    "noise": noise,
                    "rope_cos": cos,
                    "rope_sin": sin,
                    "cat_mel_text": cond,
                    "cat_mel_text_drop": drop,
                    "time_step": np.array([step], np.int32),
                },
            )[0]
            self.on_progress((step + 1) / int(self.meta["nfe_step"]) * 0.9)
        wave = (
            self.decoder.run(
                None,
                {
                    "denoised": noise,
                    "ref_signal_len": ref_len,
                    "rms_scale": rms,
                    "ref_mel_tail": tail,
                },
            )[0]
            .reshape(-1)
            .astype(np.float32)
        )
        # Author-documented Vocos tail defect, never a heuristic speech-length crop.
        wave = wave[: -2 * hop].copy()
        fade = min(len(wave), 240)
        if fade:
            wave[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
        return wave
