"""Explicit compute selection and immutable optional runtime components.

Driver/DLL probing and inference only happen in disposable managed processes.
Importing this module neither loads a driver nor downloads anything.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import shutil
import uuid
import zipfile
from pathlib import Path

from . import bundles
from .config import data_dir
from .hashing import digest
from .schemas import ComputeChoice, Settings

PROFILES = {
    "vulkan": ("gpu-vulkan", "Vulkan · AMD / Intel / NVIDIA"),
    "cuda12": ("gpu-cuda12", "CUDA 12 · NVIDIA"),
    "cuda13": ("gpu-cuda13", "CUDA 13 · NVIDIA (новые драйверы)"),
    "directml": ("gpu-directml", "DirectML · AMD / Intel / NVIDIA"),
}
COMPONENTS = ("cosyvoice3-native", *(item[0] for item in PROFILES.values()))


def choice(settings: Settings, engine: str) -> ComputeChoice:
    return settings.cosy_compute if engine == "cosyvoice3" else settings.tiny_compute


def model_key(engine: str, selected: ComputeChoice) -> str:
    return "cosyvoice3-native" if engine == "cosyvoice3" and selected.backend != "cpu" else engine


def require(engine: str, selected: ComputeChoice) -> None:
    if not bundles.installed(model_key(engine, selected)):
        raise ValueError("Установите файлы выбранной модели и режима в разделе «Настройки → Вычисления»")
    if selected.backend != "cpu" and not bundles.installed(PROFILES[selected.backend][0]):
        raise ValueError("Установите компонент выбранного GPU в разделе «Настройки → Вычисления»")


def extract(key: str) -> Path:
    """Verify input archives, then atomically extract into a versioned cache."""
    entry = bundles.manifest(key)
    archives = [f for f in entry["files"] if f["path"].endswith((".zip", ".whl"))]
    for item in archives:
        path = bundles.root(key) / item["path"]
        if not path.is_file() or path.stat().st_size != item["size"] or digest(path) != item["sha256"]:
            raise ValueError("Компонент вычислений отсутствует или повреждён; восстановите его файлы")
    stamp = "-".join(f["sha256"][:12] for f in archives)
    target = data_dir("cache") / (key + "-" + stamp)
    if (target / ".complete").is_file():
        return target
    staging = target.with_name(target.name + "-" + uuid.uuid4().hex)
    staging.mkdir()
    try:
        for item in archives:
            destination = (
                staging / "libs"
                if key.startswith("gpu-cuda") and item["path"] == "dependencies.zip"
                else staging
            )
            with zipfile.ZipFile(bundles.root(key) / item["path"]) as archive:
                for member in archive.infolist():
                    path = (destination / member.filename).resolve()
                    if ":" in member.filename or not path.is_relative_to(destination.resolve()):
                        raise ValueError("Недопустимый путь в компоненте вычислений")
                archive.extractall(destination)
        (staging / ".complete").write_text(stamp, encoding="utf-8")
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return target


def probe_worker(outbox, backend: str) -> None:
    try:
        folder = extract(PROFILES[backend][0])
        if backend == "directml":
            from .engines.directml import devices

            rows = devices(folder)
        else:
            from .engines.native_cosy import NativeLibrary

            rows = NativeLibrary(folder / "libs").devices("cuda" if backend.startswith("cuda") else backend)
        outbox.put({"devices": [{**row, "backend": backend} for row in rows]})
    except Exception as exc:
        outbox.put({"devices": [], "error": str(exc)})


def probe(runtime, backend: str) -> dict:
    if backend not in PROFILES:
        raise ValueError("Неизвестный способ вычислений")
    context = mp.get_context("spawn")
    outbox = context.Queue(maxsize=1)
    process = context.Process(target=probe_worker, args=(outbox, backend), daemon=True)
    runtime.compute_process = process
    try:
        process.start()
        # Poll rather than blocking on Queue.get: a driver can abort without a message.
        import queue
        import time

        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not runtime.stopping:
            try:
                return outbox.get(timeout=0.25)
            except queue.Empty:
                if not process.is_alive():
                    break
        raise ValueError("Не удалось проверить GPU. Обновите драйвер или выберите другой способ вычислений.")
    finally:
        if process.pid:
            if process.is_alive():
                process.terminate()
            process.join(timeout=5)
        outbox.close()
        outbox.cancel_join_thread()
        runtime.compute_process = None
