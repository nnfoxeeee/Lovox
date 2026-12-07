"""Temporarily register our host for an isolated QA browser, then restore prior registry values."""

import os
import socket
import subprocess
import sys
import winreg
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import BRAND, ROOT

browsers = [
    "Google\\Chrome",
    "Microsoft\\Edge",
    "Chromium",
    "BraveSoftware\\Brave-Browser",
    "Yandex\\YandexBrowser",
]
old = {}
host_manifest = ROOT / "dist/portable/app/native-host.json"
old_manifest = host_manifest.read_bytes() if host_manifest.is_file() else None
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    desktop_port = sock.getsockname()[1]
for browser in browsers:
    path = f"Software\\{browser}\\NativeMessagingHosts\\{BRAND['native_host']}"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            old[path] = winreg.QueryValueEx(key, "")
    except FileNotFoundError:
        old[path] = None
try:
    subprocess.run(
        [sys.executable, "scripts/register_host.py", "--root", str(ROOT / "dist/portable/app")], check=True
    )
    subprocess.run(
        [str(ROOT / ".tools/node-v22.16.0-win-x64/node.exe"), "scripts/extension_qa.mjs"],
        check=True,
        timeout=240,
        env={
            **os.environ,
            "LOCALVOICE_HOME": str(ROOT / ".runtime/extension-chat-qa"),
            "LOCALVOICE_MODELS": str(Path(os.environ["LOCALAPPDATA"]) / "LocalVoice/models"),
            "LOCALVOICE_DESKTOP_QA_PORT": str(desktop_port),
            "LOCALVOICE_PYTHON": sys.executable,
        },
    )
finally:
    for path, value in old.items():
        if value is None:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            except FileNotFoundError:
                pass
        else:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
                winreg.SetValueEx(key, "", 0, value[1], value[0])
    if old_manifest is None:
        host_manifest.unlink(missing_ok=True)
    else:
        host_manifest.write_bytes(old_manifest)
