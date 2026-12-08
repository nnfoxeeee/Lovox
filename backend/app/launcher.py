from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psutil

from .config import ROOT, VERSION, data_dir, home
from .location import complete_move, configuration, pending_move
from .processes import file_lock


def connection() -> dict | None:
    try:
        info = json.loads((home() / "connection.json").read_text(encoding="utf-8"))
        process = psutil.Process(info["pid"])
        if abs(process.create_time() - info["created"]) > 0.01:
            return None
        response = httpx.get(
            info["url"] + "/api/status",
            headers={"Authorization": "Bearer " + info["token"]},
            timeout=0.5,
            trust_env=False,
        )
        if response.status_code == 200 and response.json()["api_version"] == 1:
            return info
    except (OSError, ValueError, psutil.Error, httpx.HTTPError, KeyError):
        pass
    return None


def ensure_backend() -> dict:
    if pending_move():
        raise ValueError("Подготовлен перенос данных. Запустите Lovox через ярлык для его завершения.")
    with file_lock(home() / "bootstrap.lock"):
        info = connection()
        if info:
            return info
        executable = ROOT / "LocalVoice.Backend.exe"
        command = [str(executable)] if executable.is_file() else [sys.executable, "-m", "backend.app.main"]
        logdir = home() / "logs"
        logdir.mkdir(exist_ok=True)
        with (logdir / "backend.log").open("ab") as log:
            child = subprocess.Popen(
                command,
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        for _ in range(120):
            info = connection()
            if info:
                return info
            if child.poll() is not None:
                raise ValueError("Не удалось запустить LocalVoice. Проверьте журнал backend.log.")
            time.sleep(0.1)
        child.terminate()
        child.wait(timeout=5)
        raise ValueError("Превышено время запуска LocalVoice")


def launch(open_browser: bool = True, handoff: str = "") -> dict:
    info = ensure_backend()
    headers = {"Authorization": "Bearer " + info["token"]}
    with httpx.Client(trust_env=False, timeout=5) as client:
        session = client.post(info["url"] + "/api/sessions", headers=headers).json()["id"]
        if not open_browser:
            return {**info, "session": session}
        try:
            address = info["url"] + "/#token=" + info["token"]
            browser_command = os.environ.get("LOCALVOICE_BROWSER_COMMAND")
            if browser_command:
                # Explicit user/test override; argv only, never shell interpolation.
                command = json.loads(browser_command)
                if (
                    not isinstance(command, list)
                    or not command
                    or not all(isinstance(s, str) for s in command)
                ):
                    raise ValueError("LOCALVOICE_BROWSER_COMMAND должен содержать JSON-массив аргументов")
                subprocess.Popen(
                    command + [address],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                opened = True
            else:
                from .desktop import open_window

                open_window(info, session, handoff)
                return {"url": info["url"], "version": VERSION}
            if not opened:
                raise ValueError("Не удалось открыть браузер. Проверьте браузер по умолчанию Windows.")
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                status = client.get(info["url"] + "/api/status", headers=headers)
                status.raise_for_status()
                if status.json()["sessions"] > 1:
                    break
                client.post(info["url"] + f"/api/sessions/{session}/heartbeat", headers=headers)
                time.sleep(0.25)
        finally:
            try:
                client.delete(info["url"] + "/api/sessions/" + session, headers=headers)
            except httpx.HTTPError:
                pass
    return {"url": info["url"], "version": VERSION}


def recover_before_launch() -> bool:
    if not getattr(sys, "frozen", False):
        return False
    journal = ROOT.parent / "updates" / "transaction.json"
    if not journal.is_file():
        return False
    state = json.loads(journal.read_text(encoding="utf-8"))
    if state.get("phase") in {"complete", "rolled_back"}:
        return False
    executable = ROOT.parent / "updater" / "LocalVoice.Updater.exe"
    if not executable.is_file():
        executable = ROOT.parent / "backups/previous/updater/LocalVoice.Updater.exe"
        if not executable.is_file():
            raise ValueError("Обновление прервано. Восстановите программные файлы установщиком Lovox.")
    with (data_dir("logs") / "updater.log").open("ab") as log:
        subprocess.Popen(
            [
                str(executable),
                "--root",
                str(ROOT.parent),
                "--recover",
                "--wait-pids",
                str(os.getpid()),
                "--restart",
            ],
            cwd=ROOT.parent,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return True


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Lovox — локальная аудиостудия")
    parser.add_argument(
        "--no-browser", action="store_true", help="Запуск без открытия браузера для диагностики"
    )
    parser.add_argument("--move-data", help=argparse.SUPPRESS)
    parser.add_argument("--handoff", default="", help=argparse.SUPPRESS)
    parser.add_argument("--wait-pid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--wait-created", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.wait_pid:
            try:
                process = psutil.Process(args.wait_pid)
                if args.wait_created is None or abs(process.create_time() - args.wait_created) < 0.01:
                    process.wait(timeout=30)
            except psutil.NoSuchProcess:
                pass
        if args.move_data:
            plan = configuration().get("migration")
            if not plan or Path(plan["destination"]).resolve() != Path(args.move_data).resolve():
                raise ValueError("Перенос в эту папку не подготовлен")
        if pending_move():
            complete_move()
        if recover_before_launch():
            return
        if args.handoff and (
            len(args.handoff) > 100 or not all(c.isalnum() or c in "_-" for c in args.handoff)
        ):
            raise ValueError("Недопустимый идентификатор переноса")
        launch(open_browser=not args.no_browser, handoff=args.handoff)
    except Exception as exc:
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, str(exc), "Lovox — ошибка запуска", 0x10)
        else:
            raise


if __name__ == "__main__":
    main()
