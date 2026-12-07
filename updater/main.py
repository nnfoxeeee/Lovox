from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import BRAND, VERSION
from backend.app.processes import file_lock
from updater.transaction import install, recover, unpack_verified, verify_manifest


def main():
    parser = argparse.ArgumentParser(description="Установка локального подписанного пакета LocalVoice")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--signature", type=Path)
    parser.add_argument("--recover", action="store_true")
    parser.add_argument("--wait-pids", default="")
    parser.add_argument("--restart", action="store_true")
    args = parser.parse_args()
    if not BRAND.get("update_public_key"):
        raise SystemExit("В этой сборке не задан доверенный публичный ключ обновлений")
    root = args.root.resolve()
    installed_version = root / "app" / "_internal" / "VERSION"
    current = (
        installed_version.read_text(encoding="utf-8").strip() if installed_version.is_file() else VERSION
    )
    if args.wait_pids:
        processes = []
        for key in args.wait_pids.split(","):
            try:
                process = psutil.Process(int(key))
                if Path(process.exe()).resolve().is_relative_to(root / "app"):
                    processes.append(process)
            except psutil.NoSuchProcess:
                continue
        _, alive = psutil.wait_procs(processes, timeout=25)
        if alive:
            raise SystemExit("Закройте Lovox и активное расширение, затем повторите обновление")
    with file_lock(root / "updates.lock", blocking=False):
        if args.recover:
            recover(root)
        else:
            if not all([args.archive, args.manifest, args.signature]):
                parser.error("Нужны --archive, --manifest и --signature")
            manifest = verify_manifest(
                args.manifest.read_bytes(),
                base64.b64decode(args.signature.read_bytes()),
                BRAND["update_public_key"],
                current,
                updater_version=VERSION,
            )
            with tempfile.TemporaryDirectory(prefix="localvoice-update-", dir=root) as temporary:
                stage = Path(temporary)
                print(json.dumps({"phase": "verification"}), flush=True)
                unpack_verified(args.archive, manifest, stage)
                print(json.dumps({"phase": "installation"}), flush=True)
                install(root, stage, manifest)
                print(json.dumps({"phase": "complete", "version": manifest["version"]}), flush=True)
    if args.restart:
        subprocess.Popen(
            [str(root / "app" / "Lovox.exe")],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


if __name__ == "__main__":
    main()
