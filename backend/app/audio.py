from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import RESOURCE, data_dir


def ffmpeg() -> str:
    installed = data_dir("components") / "ffmpeg.exe"
    if installed.is_file():
        return str(installed)
    bundled = RESOURCE / "ffmpeg.exe"
    executable = str(bundled) if bundled.is_file() else shutil.which("ffmpeg")
    if not executable:
        try:
            import imageio_ffmpeg

            executable = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            pass
    if not executable:
        raise ValueError(
            "Установите аудиокомпонент в разделе «Модели». Основная озвучка в WAV доступна без него."
        )
    return executable


def convert(
    source: Path,
    target: Path,
    *,
    start: float = 0,
    end: float | None = None,
    normalize: bool = False,
    denoise: bool = False,
) -> dict:
    filters = []
    if normalize:
        filters.append("loudnorm=I=-20:TP=-2:LRA=11")
    if denoise:
        filters.append("afftdn=nf=-25")
    args = [ffmpeg(), "-nostdin", "-v", "error", "-y", "-ss", str(start), "-i", str(source)]
    if end is not None:
        args += ["-t", str(end - start)]
    if filters:
        args += ["-af", ",".join(filters)]
    args += ["-ar", "48000", "-ac", "2", str(target)]
    subprocess.run(
        args,
        check=True,
        capture_output=True,
        timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    audio, rate = sf.read(target, dtype="float32", always_2d=True)
    duration = len(audio) / rate
    peak = float(np.max(np.abs(audio))) if len(audio) else 0
    if not 3 <= duration <= 30 or peak < 0.001:
        target.unlink(missing_ok=True)
        raise ValueError("Нужен образец с голосом длительностью от 3 до 30 секунд.")
    return {"duration": duration, "peak": peak, "quiet": peak < 0.05, "clipping": peak >= 0.999}
