"""Bounded process polling without Windows SYNCHRONIZE access requirements."""

import time
from pathlib import Path

import psutil


def wait_for_application(root: Path, pids: list[int], timeout: float = 25) -> None:
    pending = []
    for pid in dict.fromkeys(pids):
        process = None
        try:
            process = psutil.Process(pid)
            process.create_time()  # Capture identity before the old executable closes.
            if Path(process.exe()).resolve().is_relative_to(root / "app"):
                pending.append(process)
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            # Never mistake denied access for an exited process or kill an unverified PID.
            if process is None:
                raise RuntimeError(
                    "Не удалось проверить процесс Lovox. Закройте приложение и повторите обновление"
                ) from None
            pending.append(process)
    deadline = time.monotonic() + timeout
    while pending:
        alive = []
        for process in pending:
            try:
                if process.is_running():
                    alive.append(process)
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                alive.append(process)
        if not alive:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Закройте Lovox и активное расширение, затем повторите обновление")
        pending = alive
        time.sleep(0.1)
