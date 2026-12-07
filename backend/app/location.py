"""Explicit, recoverable relocation of user data; program files never move."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path

from .processes import file_lock

FOLDERS = ("data", "audio", "voices", "models", "cache", "components", "benchmarks", "logs")


def config_path() -> Path:
    return Path(
        os.environ.get(
            "LOCALVOICE_CONFIG",
            str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Lovox" / "launcher.json"),
        )
    )


def configuration() -> dict:
    path = config_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def selected_home() -> Path:
    default = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "LocalVoice"
    return Path(os.environ.get("LOCALVOICE_HOME") or configuration().get("data_home") or default)


def pending_move() -> bool:
    return not os.environ.get("LOCALVOICE_HOME") and bool(configuration().get("migration"))


def write_configuration(value: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


def owned_files(folder: Path, source: Path) -> list[Path]:
    """Reject links/junctions before traversing them or moving their contents."""
    pending = [folder]
    files = []
    while pending:
        path = pending.pop()
        if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(source.resolve()):
            raise ValueError(
                "Папка данных содержит ссылку или junction. Перенос отменён без изменения этих файлов."
            )
        if path.is_dir():
            pending.extend(path.iterdir())
        elif path.is_file():
            files.append(path)
    return files


def validate_destination(source: Path, destination: Path, program_root: Path, resume: bool = False) -> Path:
    if not destination.is_absolute() or destination.is_reserved():
        raise ValueError("Укажите полный путь к локальной папке Windows")
    target, origin, program = destination.resolve(), source.resolve(), program_root.resolve()
    if (
        target == target.parent
        or str(target).startswith("\\\\")
        or target.is_relative_to(origin)
        or origin.is_relative_to(target)
        or target.is_relative_to(program)
        or program.is_relative_to(target)
    ):
        raise ValueError("Выберите отдельную папку вне текущих данных и программных файлов Lovox")
    if destination.is_symlink() or destination.is_junction():
        raise ValueError("Для данных нужна обычная папка, а не ссылка")
    if target.exists() and (not target.is_dir() or (not resume and any(target.iterdir()))):
        raise ValueError("Новая папка должна быть пустой. Существующие файлы не будут перезаписаны.")
    return target


def stage_move(source: Path, destination: Path, program_root: Path) -> dict:
    if os.environ.get("LOCALVOICE_HOME"):
        raise ValueError(
            "Папка задана переменной LOCALVOICE_HOME. Уберите её перед переносом через настройки."
        )
    if pending_move():
        raise ValueError("Перенос уже подготовлен. Запустите Lovox для его завершения.")
    source = source.resolve()
    target = validate_destination(source, destination, program_root)
    for name in FOLDERS:
        if (source / name).exists():
            owned_files(source / name, source)
    probe = target / (".lovox-write-" + uuid.uuid4().hex)
    try:
        target.mkdir(parents=True, exist_ok=True)
        with probe.open("xb") as output:
            output.write(b"Lovox")
            output.flush()
            os.fsync(output.fileno())
        probe.unlink()
    except OSError:
        raise ValueError(
            "Не удаётся записать в выбранную папку. Выберите другую папку с правом записи."
        ) from None
    finally:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
    config = configuration()
    config["data_home"] = str(source)
    config["migration"] = {
        "source": str(source),
        "destination": str(target),
        "program_root": str(program_root.resolve()),
        "folders": {name: "pending" for name in FOLDERS},
    }
    write_configuration(config)
    return config["migration"]


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def copy_durable(source: str, target: str) -> str:
    existing = Path(target)
    if (
        existing.is_file()
        and existing.stat().st_size == Path(source).stat().st_size
        and digest(Path(source)) == digest(existing)
    ):
        return target
    with open(source, "rb") as origin, open(target, "wb") as destination:
        shutil.copyfileobj(origin, destination, length=1024 * 1024)
        destination.flush()
        os.fsync(destination.fileno())
    shutil.copystat(source, target)
    return target


def complete_move() -> Path | None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(path.with_suffix(".move.lock"), blocking=False):
        config = configuration()
        plan = config.get("migration")
        if not plan:
            return None
        source = Path(plan["source"]).resolve()
        target = validate_destination(
            source, Path(plan["destination"]), Path(plan["program_root"]), resume=True
        )
        if selected_home().resolve() != source:
            raise ValueError("Конфигурация переноса изменилась. Исходная папка сохранена.")
        target.mkdir(parents=True, exist_ok=True)
        for name in FOLDERS:
            origin, destination = source / name, target / name
            phase = plan["folders"][name]
            if phase == "moved":
                continue
            if not origin.exists():
                plan["folders"][name] = "moved"
                write_configuration(config)
                continue
            files = owned_files(origin, source)
            if phase == "pending" and not destination.exists():
                try:
                    os.replace(origin, destination)
                except OSError as exc:
                    if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
                        raise
                else:
                    plan["folders"][name] = "moved"
                    write_configuration(config)
                    continue
            if phase != "copied":
                plan["folders"][name] = "copying"
                write_configuration(config)
                if destination.exists():
                    owned_files(destination, target)
                shutil.copytree(origin, destination, dirs_exist_ok=True, copy_function=copy_durable)
                for item in files:
                    copied = destination / item.relative_to(origin)
                    if not copied.is_file() or digest(item) != digest(copied):
                        raise ValueError(
                            "Проверка скопированных файлов не прошла. Исходные данные сохранены."
                        )
                plan["folders"][name] = "copied"
                write_configuration(config)
            # Only the verified, explicitly selected original subtree is removed.
            shutil.rmtree(origin)
            plan["folders"][name] = "moved"
            write_configuration(config)
        config.pop("migration")
        config["data_home"] = str(target)
        write_configuration(config)
        return target


def choose_directory(title: str = "Lovox — выберите пустую папку для данных") -> str | None:
    if os.name != "nt":
        raise ValueError("Выбор папки доступен в Windows. Можно ввести путь вручную.")
    import ctypes
    from ctypes import wintypes

    class BrowseInfo(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("root", ctypes.c_void_p),
            ("display", wintypes.LPWSTR),
            ("title", wintypes.LPCWSTR),
            ("flags", wintypes.UINT),
            ("callback", ctypes.c_void_p),
            ("parameter", wintypes.LPARAM),
            ("image", ctypes.c_int),
        ]

    shell, ole = ctypes.windll.shell32, ctypes.windll.ole32
    shell.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BrowseInfo)]
    shell.SHBrowseForFolderW.restype = ctypes.c_void_p
    shell.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    initialized = ole.CoInitializeEx(None, 2)
    try:
        display, result = ctypes.create_unicode_buffer(32768), ctypes.create_unicode_buffer(32768)
        info = BrowseInfo(
            None,
            None,
            ctypes.cast(display, wintypes.LPWSTR),
            title,
            0x51,
            None,
            0,
            0,
        )
        selected = shell.SHBrowseForFolderW(ctypes.byref(info))
        if not selected:
            return None
        try:
            if not shell.SHGetPathFromIDListW(selected, result):
                raise ValueError("Нужна обычная папка файловой системы")
            return result.value
        finally:
            ole.CoTaskMemFree(selected)
    finally:
        if initialized in {0, 1}:
            ole.CoUninitialize()
