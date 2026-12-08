"""Real signed old EXE -> isolated updater -> new EXE, without touching the user's session."""

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

import httpx
import psutil

parser = argparse.ArgumentParser()
parser.add_argument("--old", type=Path, required=True)
parser.add_argument("--new", type=Path, required=True)
parser.add_argument("--keep-old-updater", action="store_true")
args = parser.parse_args()


def process_elevated(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    process = kernel.OpenProcess(0x1000, False, pid)
    if not process:
        raise ctypes.WinError(ctypes.get_last_error())
    token = wintypes.HANDLE()
    try:
        if not advapi.OpenProcessToken(process, 8, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        value, length = wintypes.DWORD(), wintypes.DWORD()
        if not advapi.GetTokenInformation(
            token, 20, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(length)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return bool(value.value)
    finally:
        if token:
            kernel.CloseHandle(token)
        kernel.CloseHandle(process)


def wait(check, timeout=90, heartbeat=lambda: None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        heartbeat()
        time.sleep(0.2)
    raise AssertionError("Timed out waiting for isolated signed update")


def stop_owned(root):
    for process in psutil.process_iter(["exe"]):
        try:
            if process.info["exe"] and Path(process.info["exe"]).resolve().is_relative_to(root):
                process.terminate()
                try:
                    process.wait(timeout=5)
                except psutil.TimeoutExpired:
                    process.kill()
        except (OSError, psutil.Error):
            pass


with tempfile.TemporaryDirectory(prefix="lovox-update-acceptance-", ignore_cleanup_errors=True) as temporary:
    root = Path(temporary)
    try:
        shutil.copytree(args.old / "portable", root, dirs_exist_ok=True)
        # One-time recovery of the old broken module, exactly as with affected installations.
        if not args.keep_old_updater:
            shutil.rmtree(root / "updater")
            shutil.copytree(args.new / "portable/updater", root / "updater")
        (root / "updater/bootstrap-marker.txt").write_text("old module marker", encoding="utf-8")
        env = {**os.environ, "LOCALVOICE_HOME": str(root)}
        connection = root / "connection.json"
        log_path = Path(".runtime/signed-update-acceptance.log")
        with log_path.open("wb") as log:
            launcher = subprocess.Popen(
                [str(root / "app/Lovox.exe"), "--no-browser"], env=env, stdout=log, stderr=log
            )
            wait(connection.is_file)
            info = json.loads(connection.read_text(encoding="utf-8"))
            old_version = info["version"]
            with httpx.Client(
                base_url=info["url"], headers={"Authorization": "Bearer " + info["token"]}, trust_env=False
            ) as client:
                chat = client.post(
                    "/api/v1/chats", json={"text": "Сохранить при обновлении", "generate": False}
                ).json()["chat"]
                session = client.post("/api/sessions").json()["id"]
                marker = root / "models/keep.txt"
                marker.parent.mkdir(exist_ok=True)
                marker.write_text("user model data", encoding="utf-8")
                receipt = root / "launch.json"
                updater = subprocess.Popen(
                    [
                        str(root / "updater/LocalVoice.Updater.exe"),
                        "--root",
                        str(root),
                        "--archive",
                        str(args.new.resolve() / "LocalVoice-Update-x64.zip"),
                        "--manifest",
                        str(args.new.resolve() / "update-manifest.json"),
                        "--signature",
                        str(args.new.resolve() / "update-manifest.sig"),
                        "--wait-pids",
                        str(info["pid"]),
                        "--restart",
                        "--launch-result",
                        str(receipt),
                    ],
                    env=env,
                    cwd=root / "app",
                    stdout=log,
                    stderr=log,
                )
                print("Waiting for the isolated updater to start installation...", flush=True)
                wait(
                    receipt.is_file,
                    300,
                    heartbeat=lambda: client.post(f"/api/sessions/{session}/heartbeat").raise_for_status(),
                )
                launch = json.loads(receipt.read_text(encoding="utf-8"))
                assert launch.get("elevated") is False, "Per-user installation must not request elevation"
                if launch["state"] != "accepted":
                    client.post("/api/shutdown").raise_for_status()
                    raise AssertionError(launch)
                client.post("/api/shutdown").raise_for_status()
            result_path = root / "updates/result.json"
            wait(result_path.is_file, 120)
            result = json.loads(result_path.read_text(encoding="utf-8"))
            assert result["state"] == "complete", result
            expected = (args.new / "portable/app/_internal/VERSION").read_text(encoding="utf-8").strip()
            assert result["version"] == expected
            wait(connection.is_file)
            new_info = json.loads(connection.read_text(encoding="utf-8"))
            assert new_info["version"] == expected and expected != old_version
            assert not process_elevated(new_info["pid"]), "Updated GUI must keep ordinary user rights"
            assert not (root / "updater/bootstrap-marker.txt").exists()
            assert (root / "backups/previous/updater/bootstrap-marker.txt").is_file()
            assert marker.read_text(encoding="utf-8") == "user model data"
            with httpx.Client(
                base_url=new_info["url"],
                headers={"Authorization": "Bearer " + new_info["token"]},
                trust_env=False,
            ) as client:
                assert client.get("/api/v1/chats/" + chat["id"]).status_code == 200
                client.post("/api/shutdown").raise_for_status()
            wait(lambda: not psutil.pid_exists(new_info["pid"]), 40)
            updater.wait(timeout=10)
            launcher.wait(timeout=10)
            print(
                json.dumps(
                    {
                        "from": old_version,
                        "to": expected,
                        "real_signed_package": True,
                        "updater_replaced_itself": True,
                        "restarted_new_exe": True,
                        "chat_and_model_data_preserved": True,
                        "installer_started_before_old_app_shutdown": True,
                        "elevation_requested": launch.get("elevated", True),
                        "restarted_without_elevation": True,
                        "updater_started_with_old_app_as_cwd": True,
                        "kept_old_updater_for_installation": args.keep_old_updater,
                    }
                )
            )
    finally:
        stop_owned(root)
