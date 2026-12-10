"""Bridge to the separately downloadable CPU runtime; owned by the managed worker."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

import soundfile as sf

from .. import bundles
from ..config import data_dir


def runtime_folder(folder: Path) -> Path:
    """Extract only the archive verified by bundles.validate, using an atomic directory."""
    item = next(f for f in bundles.manifest("cosyvoice3")["files"] if f["path"] == "runtime.zip")
    target = data_dir("cache") / ("cosyvoice-runtime-" + item["sha256"][:16])
    if (target / "python.exe").is_file() and (target / "worker.py").is_file():
        return target
    staging = target.with_name(target.name + "-" + uuid.uuid4().hex)
    staging.mkdir()
    try:
        with zipfile.ZipFile(folder / "runtime.zip") as archive:
            for entry in archive.infolist():
                path = (staging / entry.filename).resolve()
                if not path.is_relative_to(staging.resolve()) or ":" in entry.filename:
                    raise ValueError("Недопустимый путь в компоненте CosyVoice")
            archive.extractall(staging)
        if not (staging / "python.exe").is_file() or not (staging / "worker.py").is_file():
            raise ValueError("Компонент CosyVoice повреждён; восстановите файлы модели")
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return target


class CosyVoiceRussian:
    sample_rate = 24000

    def __init__(self, folder: Path, threads: int):
        runtime = runtime_folder(folder)
        self.temporary = tempfile.TemporaryDirectory(prefix="lovox-cosy-", dir=data_dir("cache"))
        self.log = (Path(self.temporary.name) / "worker.log").open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            [str(runtime / "python.exe"), "-u", str(runtime / "worker.py"), str(folder), str(threads)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
            encoding="utf-8",
            cwd=runtime,
            env={
                **os.environ,
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "CUDA_VISIBLE_DEVICES": "",
                "LOVOX_PARENT_PID": str(os.getpid()),
            },
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if not self.response().get("ready"):
            raise ValueError("Не удалось загрузить CosyVoice 3")

    def response(self) -> dict:
        assert self.process.stdout is not None
        line = self.process.stdout.readline()
        if not line:
            raise ValueError("Процесс CosyVoice завершился. Проверьте файлы модели и свободную память.")
        result = json.loads(line)
        if result.get("error"):
            raise ValueError(result["error"])
        return result

    def synthesize(self, text: str, request: dict):
        output = Path(self.temporary.name) / "chunk.wav"
        assert self.process.stdin is not None
        self.process.stdin.write(
            json.dumps({**request, "text": text, "output": str(output)}, ensure_ascii=False) + "\n"
        )
        self.process.stdin.flush()
        self.response()
        waveform, rate = sf.read(output, dtype="float32")
        if rate != self.sample_rate:
            raise ValueError("CosyVoice вернула неверную частоту аудио")
        return waveform

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=10)
        self.log.close()
        self.temporary.cleanup()
