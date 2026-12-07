"""Optional audio tooling fetched directly from its upstream distributor on user request."""

from __future__ import annotations

import hashlib
import os
import shutil
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

from .config import data_dir

URL = "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip"
ARCHIVE_SIZE = 114768076
ARCHIVE_SHA256 = "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba"
EXE_SHA256 = "3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def install_archive(archive: Path, folder: Path) -> Path:
    if archive.stat().st_size != ARCHIVE_SIZE or sha256(archive) != ARCHIVE_SHA256:
        raise ValueError("Контрольная сумма аудиокомпонента не совпадает")
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "ffmpeg.exe.part"
    try:
        with zipfile.ZipFile(archive) as package:
            matches = [f for f in package.infolist() if f.filename.endswith("/bin/ffmpeg.exe")]
            if len(matches) != 1 or matches[0].file_size > 256 * 1024 * 1024:
                raise ValueError("Недопустимый пакет аудиокомпонента")
            with package.open(matches[0]) as source, temporary.open("wb") as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
        if sha256(temporary) != EXE_SHA256:
            raise ValueError("Контрольная сумма FFmpeg не совпадает")
        target = folder / "ffmpeg.exe"
        os.replace(temporary, target)
        return target
    finally:
        temporary.unlink(missing_ok=True)


def download(progress: Callable[[dict], None]) -> None:
    folder = data_dir("components")
    archive = folder / "ffmpeg.zip.part"
    try:
        downloaded = 0
        with urllib.request.urlopen(URL, timeout=60) as response, archive.open("wb") as output:
            while block := response.read(1024 * 1024):
                downloaded += len(block)
                if downloaded > ARCHIVE_SIZE:
                    raise ValueError("Недопустимый размер аудиокомпонента")
                output.write(block)
                progress({"bytes": downloaded, "total": ARCHIVE_SIZE, "state": "downloading"})
        progress({"bytes": downloaded, "total": ARCHIVE_SIZE, "state": "verifying"})
        install_archive(archive, folder)
        progress({"bytes": downloaded, "total": ARCHIVE_SIZE, "state": "completed"})
    finally:
        archive.unlink(missing_ok=True)
