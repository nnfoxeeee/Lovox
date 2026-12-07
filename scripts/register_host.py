"""Per-user registration only. No autorun or browser policy changes."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import BRAND, ROOT

parser = argparse.ArgumentParser()
parser.add_argument("--remove", action="store_true")
parser.add_argument("--root", type=Path, default=ROOT)
args = parser.parse_args()
if sys.platform != "win32":
    raise SystemExit("Регистрация предназначена для Windows")
import winreg  # noqa: E402

root = args.root.resolve()
manifest = root / "native-host.json"
browsers = [
    "Google\\Chrome",
    "Microsoft\\Edge",
    "Chromium",
    "BraveSoftware\\Brave-Browser",
    "Yandex\\YandexBrowser",
]
for browser in browsers:
    key = f"Software\\{browser}\\NativeMessagingHosts\\{BRAND['native_host']}"
    if args.remove:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            pass
    else:
        executable = root / "LocalVoice.Host.exe"
        if not executable.is_file():
            raise SystemExit("Сначала соберите LocalVoice.Host.exe")
        manifest.write_text(
            json.dumps(
                {
                    "name": BRAND["native_host"],
                    "description": BRAND["name"],
                    "path": str(executable),
                    "type": "stdio",
                    "allowed_origins": ["chrome-extension://" + BRAND["extension_id"] + "/"],
                },
                indent=2,
            )
        )
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
            winreg.SetValueEx(handle, "", 0, winreg.REG_SZ, str(manifest))
print("Регистрация удалена" if args.remove else "Native Host зарегистрирован для текущего пользователя")
