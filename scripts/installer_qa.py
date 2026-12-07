"""Install and uninstall in an isolated workspace; preserve prior native-host registrations."""

import argparse
import json
import os
import subprocess
import sys
import uuid
import winreg
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import BRAND, ROOT

parser = argparse.ArgumentParser()
parser.add_argument("--guide-browser", action="store_true")
parser.add_argument(
    "--isolated", action="store_true", help="Use QA AppId and leave native-host registrations untouched"
)
args = parser.parse_args()
destination = ROOT / (".runtime/installer-qa Тест " + uuid.uuid4().hex[:8])
app_id = (
    "{E424937B-B180-412C-9629-23F4007D4A56}" if args.isolated else "{B1E08EA9-55C7-41A1-B550-5879DAD179E4}"
)
uninstall_key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{app_id}_is1"
try:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, uninstall_key):
        raise SystemExit("A LocalVoice installation already exists; skip isolated install QA")
except FileNotFoundError:
    pass
browsers = [
    "Google\\Chrome",
    "Microsoft\\Edge",
    "Chromium",
    "BraveSoftware\\Brave-Browser",
    "Yandex\\YandexBrowser",
]
previous = {}
for browser in [] if args.isolated else browsers:
    path = f"Software\\{browser}\\NativeMessagingHosts\\{BRAND['native_host']}"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            previous[path] = winreg.QueryValueEx(key, "")
    except FileNotFoundError:
        previous[path] = None
try:
    result = subprocess.run(
        [
            str(
                Path(os.environ.get("LOCALVOICE_BUILD_ROOT", str(ROOT / "dist")))
                / ("LocalVoice-Setup-QA-x64.exe" if args.isolated else "LocalVoice-Setup-x64.exe")
            ),
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            f"/DIR={destination}",
            f"/LOG={ROOT / '.runtime/installer-qa.log'}",
        ],
        timeout=120,
    )
    assert result.returncode == 0
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, uninstall_key) as key:
        display_icon = winreg.QueryValueEx(key, "DisplayIcon")[0]
        assert str(destination / "app/Lovox.exe").lower() in display_icon.lower()
    assert (destination / "app/_internal/assets/lovox.ico").read_bytes() == (
        ROOT / "assets/lovox.ico"
    ).read_bytes()
    if not args.isolated:
        manifest = json.loads((destination / "app/native-host.json").read_text(encoding="utf-8"))
        assert Path(manifest["path"]).is_file()
        assert manifest["allowed_origins"] == [f"chrome-extension://{BRAND['extension_id']}/"]
    else:
        assert not (destination / "app/native-host.json").exists()
    extension = destination / "extension"
    extension_manifest = json.loads((extension / "manifest.json").read_text(encoding="utf-8"))
    assert extension_manifest["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    for name in ["background.js", "popup.html", "popup.js", "offscreen.html", "offscreen.js", "content.js"]:
        assert (extension / name).is_file(), name
    import zipfile

    with zipfile.ZipFile(destination / "LocalVoice-Extension.zip") as archive:
        assert json.loads(archive.read("manifest.json"))["version"] == extension_manifest["version"]
    for name in ["install-extension.html", "install-extension.css", "install-extension.js"]:
        assert (destination / name).is_file(), name
    group = "LocalVoice Installer QA" if args.isolated else "LocalVoice"
    shortcut = (
        Path(os.environ["APPDATA"])
        / "Microsoft/Windows/Start Menu/Programs"
        / group
        / "Подключить расширение LocalVoice.lnk"
    )
    assert shortcut.is_file(), "The instruction must be available from the Start Menu"
    assert (shortcut.parent / "Lovox.lnk").is_file(), "Standalone Lovox needs a Start Menu shortcut"
    import pefile

    with pefile.PE(str(destination / "app/Lovox.exe")) as executable:
        assert executable.OPTIONAL_HEADER.Subsystem == 2, "Launcher must not open a console window"
        assert any(entry.id == 14 for entry in executable.DIRECTORY_ENTRY_RESOURCE.entries)
    if args.guide_browser:
        subprocess.run(
            [
                str(ROOT / ".tools/node-v22.16.0-win-x64/node.exe"),
                "scripts/guide_qa.mjs",
                str(destination / "install-extension.html"),
            ],
            check=True,
            timeout=60,
        )
    subprocess.run([str(destination / "app/LocalVoice.Backend.exe"), "--self-test"], check=True, timeout=30)
    for folder in ["models", "data", "voices"]:
        (destination / folder).mkdir()
        (destination / folder / "keep.txt").write_text("user data must survive", encoding="utf-8")
    subprocess.run(
        [str(destination / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
        check=True,
        timeout=120,
    )
    for folder in ["models", "data", "voices"]:
        assert (destination / folder / "keep.txt").read_text(encoding="utf-8") == "user data must survive"
    checks = "bundled extension/archive/guide, EXE self-test, uninstall and user-data preservation"
    if not args.isolated:
        checks += ", native-host registration"
    print("Installer checks passed: " + checks)
finally:
    uninstaller = destination / "unins000.exe"
    if uninstaller.is_file():
        subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=120)
    for path, value in previous.items():
        if value is None:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            except FileNotFoundError:
                pass
        else:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
                winreg.SetValueEx(key, "", 0, value[1], value[0])
