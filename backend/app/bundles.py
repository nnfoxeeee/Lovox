"""Optional immutable models and compute components. Downloads require an explicit action."""

from __future__ import annotations

import json
import shutil
import socket
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path

from .config import RESOURCE, data_dir
from .hashing import digest

CATALOG = ("cosyvoice3", "tiny-voca-ru")
BUILTINS = {
    "cosyvoice3-F": ("CosyVoice · женский", "cosyvoice3"),
    "cosyvoice3-M": ("CosyVoice · мужской", "cosyvoice3"),
    "tiny-ru-F": ("Русский · женский", "tiny-voca-ru"),
    "tiny-ru-M": ("Русский · мужской", "tiny-voca-ru"),
}


def manifest(key: str) -> dict:
    entries = json.loads((RESOURCE / "models.lock.json").read_text(encoding="utf-8"))
    if key not in entries:
        raise ValueError("Неизвестная модель")
    return entries[key]


def root(key: str) -> Path:
    manifest(key)
    return data_dir("models") / key


def installed(key: str) -> bool:
    return all(
        (root(key) / f["path"]).is_file() and (root(key) / f["path"]).stat().st_size == f["size"]
        for f in manifest(key)["files"]
    )


def validate(key: str, folder: Path | None = None) -> None:
    folder = folder or root(key)
    for item in manifest(key)["files"]:
        path = folder / item["path"]
        if not path.is_file() or path.stat().st_size != item["size"] or digest(path) != item["sha256"]:
            raise ValueError("Модель отсутствует или повреждена. Откройте раздел «Модели».")


def download_error(exc: Exception) -> str:
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, socket.gaierror):
        return (
            "Не удалось определить адрес сервера загрузки Hugging Face. "
            "Проверьте доступ к huggingface.co или установите проверенные веса через «Из папки»."
        )
    return str(exc)


def import_models(key: str, source: Path, progress: Callable[[dict], None]) -> None:
    """Verify every source file before touching the installation; replace files atomically."""
    entry = manifest(key)
    if (source / key).is_dir():
        source = source / key
    validate(key, source)
    target = root(key)
    completed = 0
    total = sum(f["size"] for f in entry["files"])
    for item in entry["files"]:
        path = target / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.stat().st_size != item["size"] or digest(path) != item["sha256"]:
            temporary = path.with_name(path.name + ".import-" + uuid.uuid4().hex)
            try:
                shutil.copyfile(source / item["path"], temporary)
                if temporary.stat().st_size != item["size"] or digest(temporary) != item["sha256"]:
                    raise ValueError("Проверка скопированной модели не прошла; повторите импорт")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        completed += item["size"]
        progress({"bytes": completed, "total": total, "file": item["path"]})
    validate(key)
    progress({"bytes": total, "total": total, "state": "completed"})


def download(key: str, progress: Callable[[dict], None]) -> None:
    entry = manifest(key)
    total = sum(f["size"] for f in entry["files"])
    completed = 0
    for item in entry["files"]:
        path = root(key) / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size == item["size"] and digest(path) == item["sha256"]:
            completed += item["size"]
            continue
        part = path.with_suffix(path.suffix + ".part")
        offset = part.stat().st_size if part.exists() else 0
        if offset >= item["size"]:
            part.unlink()
            offset = 0
        url = item.get("url") or (
            f"https://huggingface.co/{item['repo']}/resolve/{item['revision']}/{item['remote']}"
        )
        while offset < item["size"]:
            end = min(offset + 16 * 1024 * 1024, item["size"]) - 1
            ranged = item["size"] > 16 * 1024 * 1024 or offset > 0
            request = urllib.request.Request(
                url, headers={"Range": f"bytes={offset}-{end}"} if ranged else {}
            )
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status != 206:
                    offset = 0
                elif not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                    raise ValueError("Сервер вернул неверный диапазон файла модели")
                before = offset
                with part.open("ab" if offset else "wb") as stream:
                    while block := response.read(1024 * 1024):
                        offset += len(block)
                        if offset > item["size"]:
                            raise ValueError("Размер загружаемой модели превышает закреплённый")
                        stream.write(block)
                        progress({"bytes": completed + offset, "total": total, "file": item["path"]})
                if offset <= before:
                    raise ValueError("Сервер вернул пустой фрагмент модели; повторите загрузку")
        if part.stat().st_size != item["size"] or digest(part) != item["sha256"]:
            part.unlink(missing_ok=True)
            raise ValueError("Ошибка контрольной суммы загруженной модели")
        part.replace(path)
        completed += item["size"]
    validate(key)
    progress({"bytes": total, "total": total, "state": "completed"})


def voices() -> list[dict]:
    return [
        {"id": key, "name": name, "builtin": True, "engine": engine}
        for key, (name, engine) in BUILTINS.items()
        if installed(engine) or (engine == "cosyvoice3" and installed("cosyvoice3-native"))
    ]
