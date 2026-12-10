"""Exercise native Windows launch using a unique host name and a separate Chrome profile."""

import json
import os
import socket
import subprocess
import uuid
import winreg
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
build = Path(os.environ.get("LOCALVOICE_BUILD_ROOT", str(ROOT / "dist"))).resolve()
host = build / "portable/app/LocalVoice.Host.exe"
if not host.is_file():
    raise SystemExit("Build the frozen application first")
brand = json.loads((ROOT / "brand.json").read_text(encoding="utf-8"))
name = brand["native_host"] + ".qa" + uuid.uuid4().hex[:12]
assert name != brand["native_host"]
folder = ROOT / ".runtime" / ("native-extension-qa-" + uuid.uuid4().hex)
folder.mkdir(parents=True)
manifest = folder / "native-host.json"
manifest.write_text(
    json.dumps(
        {
            "name": name,
            "description": "Isolated Lovox native QA",
            "path": str(host),
            "type": "stdio",
            "allowed_origins": [f"chrome-extension://{brand['extension_id']}/"],
        },
        indent=2,
    ),
    encoding="utf-8",
)
keys = [
    rf"Software\{browser}\NativeMessagingHosts\{name}"
    for browser in [r"Google\Chrome", "Chromium", r"Microsoft\Edge"]
]
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
env = {
    **os.environ,
    "LOCALVOICE_NATIVE_QA_DIR": str(folder),
    "LOCALVOICE_NATIVE_QA_HOST": name,
    "LOCALVOICE_HOME": str(folder / "data"),
    "LOCALVOICE_DESKTOP_QA_PORT": str(port),
}
env.pop("LOCALVOICE_BROWSER_COMMAND", None)
try:
    for key in keys:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key):
                raise RuntimeError("Unexpected existing QA registry key")
        except FileNotFoundError:
            pass
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as opened:
            winreg.SetValueEx(opened, "", 0, winreg.REG_SZ, str(manifest))
    subprocess.run(
        [str(ROOT / ".tools/node-v22.16.0-win-x64/node.exe"), str(ROOT / "scripts/extension_native_qa.mjs")],
        check=True,
        timeout=120,
        cwd=ROOT,
        env=env,
    )
finally:
    connection = folder / "data/connection.json"
    if connection.is_file():
        info = json.loads(connection.read_text(encoding="utf-8"))
        if info["url"].startswith("http://127.0.0.1:"):
            try:
                httpx.post(
                    info["url"] + "/api/shutdown",
                    headers={"Authorization": "Bearer " + info["token"]},
                    trust_env=False,
                    timeout=5,
                )
            except httpx.HTTPError:
                pass
    for key in keys:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            pass
