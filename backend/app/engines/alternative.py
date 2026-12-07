"""Optional Russian engines, owned exclusively by the managed inference process."""

from __future__ import annotations

import json
import multiprocessing
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from .. import bundles
from ..audio import ffmpeg
from ..config import data_dir
from ..hashing import digest
from ..text import has_words


def pieces(text: str, limit: int) -> list[str]:
    result: list[str] = []
    for sentence in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()):
        sentence = sentence.strip()
        if not has_words(sentence):
            continue
        while len(sentence) > limit:
            at = sentence.rfind(" ", 0, limit + 1)
            if at <= 0:
                if not has_words(sentence):
                    sentence = ""
                    break
                raise ValueError("Слишком длинное слово для синтеза")
            result.append(sentence[:at])
            sentence = sentence[at:].lstrip()
        if sentence:
            result.append(sentence)
    return [part for part in result if has_words(part)]


def tiny_runtime(folder: Path, threads: int):
    import onnxruntime as ort
    from tiny_voca_ru.frontend import SYMBOLS, FullStress
    from tiny_voca_ru.infer import OnnxSynthesizer

    class CpuSynthesizer(OnnxSynthesizer):
        """Upstream 0.2.3 constructor with explicit CPU session thread limits."""

        def __init__(self):
            meta = json.loads((folder / "onnx/model.json").read_text(encoding="utf-8"))
            if list(meta["symbols"]) != list(SYMBOLS):
                raise ValueError("Не совпадает фонетический словарь tiny-voca-ru")
            self.sample_rate = int(meta["sample_rate"])
            self.hop = int(meta["hop"])
            self.voices = tuple(meta["voices"])
            self.max_tokens = int(meta["max_tokens"])
            self.max_frames = int(meta["max_frames"])
            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            self.session = ort.InferenceSession(
                str(folder / "onnx/model.onnx"), options, providers=["CPUExecutionProvider"]
            )
            self._input_names = {item.name for item in self.session.get_inputs()}

    return CpuSynthesizer(), FullStress(model_path=folder / "onnx/omograph.onnx")


def reference_24k(source: Path) -> Path:
    target = data_dir("cache") / ("f5-" + digest(source) + ".wav")
    if not target.is_file():
        subprocess.run(
            [
                ffmpeg(),
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-i",
                str(source),
                "-ar",
                "24000",
                "-ac",
                "1",
                str(target),
            ],
            check=True,
            capture_output=True,
            timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return target


def worker_main(inbox, outbox, threads: int, engine: str) -> None:
    parent = multiprocessing.parent_process()

    def watch_parent():
        while parent is not None:
            if not parent.is_alive():
                os._exit(0)
            time.sleep(1)

    threading.Thread(target=watch_parent, daemon=True).start()
    runtime: Any = None
    stress = None
    while request := inbox.get():
        key = request["id"]
        try:
            if runtime is None:
                outbox.put({"id": key, "type": "loading"})
                started = time.perf_counter()
                bundles.validate(engine)
                folder = bundles.root(engine)
                if engine == "tiny-voca-ru":
                    runtime, stress = tiny_runtime(folder, threads)
                elif engine == "kokoro-ru":
                    from .russian import KokoroRussian

                    runtime = KokoroRussian(folder, threads)
                elif engine == "f5-ru":
                    from .russian import F5Russian

                    runtime = F5Russian(folder, threads)
                else:
                    raise ValueError("Неизвестная русская модель")
                outbox.put({"id": key, "type": "loaded", "seconds": time.perf_counter() - started})
            texts = pieces(
                request["text"], 400 if engine == "tiny-voca-ru" else 120 if engine == "f5-ru" else 200
            )
            if not texts:
                raise ValueError("В тексте нет слов для озвучивания")
            folder = Path(request["output_dir"])
            folder.mkdir(parents=True, exist_ok=True)
            rate = runtime.sample_rate
            total = 0
            started = time.perf_counter()
            with sf.SoundFile(
                folder / "full.wav", mode="w", samplerate=rate, channels=1, subtype="PCM_16"
            ) as full:
                for index, text in enumerate(texts):
                    if engine == "tiny-voca-ru":
                        waveform = runtime.synthesize(
                            text,
                            voice=request["voice"][-1],
                            stress=stress,
                            speed=request.get("speech_rate", 1),
                        ).audio
                    else:
                        if engine == "f5-ru":
                            runtime.on_progress = lambda value, index=index, key=key, count=len(texts): (
                                outbox.put(
                                    {"id": key, "type": "progress", "progress": (index + value) / count}
                                )
                            )
                        waveform = runtime.synthesize(text, request)
                    waveform = np.asarray(waveform, dtype=np.float32)
                    if not waveform.size or not np.isfinite(waveform).all():
                        raise ValueError("Нейросеть вернула пустое или повреждённое аудио")
                    filename = f"{index}.wav"
                    sf.write(folder / filename, waveform, rate, subtype="PCM_16")
                    full.write(waveform)
                    total += len(waveform)
                    outbox.put(
                        {
                            "id": key,
                            "type": "chunk",
                            "index": index,
                            "text": text,
                            "file": filename,
                            "duration": len(waveform) / rate,
                            "progress": (index + 1) / len(texts),
                            "elapsed": time.perf_counter() - started,
                        }
                    )
            outbox.put(
                {
                    "id": key,
                    "type": "done",
                    "duration": total / rate,
                    "seconds": time.perf_counter() - started,
                }
            )
        except Exception as exc:
            import traceback

            traceback.print_exc(file=sys.stderr)
            message = str(exc)
            if engine == "tiny-voca-ru":
                from tiny_voca_ru.frontend import NothingToPronounce

                if isinstance(exc, NothingToPronounce):
                    message = "Этот фрагмент не поддерживается русской моделью tiny-voca. Выберите другой голос или измените текст."
            outbox.put({"id": key, "type": "error", "error": message})
