from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import BRAND, VERSION, atomic_json, data_dir
from backend.app.processes import file_lock
from updater.process_wait import wait_for_application
from updater.transaction import install, recover, unpack_verified, verify_manifest
from updater.windows_uac import elevate_and_wait


def restart_application(root: Path) -> None:
    subprocess.Popen(
        [str(root / "app" / "Lovox.exe")],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        cwd=root,
    )


def requires_elevation(root: Path) -> bool:
    probe = root / (".update-access-" + uuid.uuid4().hex)
    try:
        with probe.open("xb"):
            pass
        probe.unlink()
        return False
    except PermissionError:
        return True


def restart_intact_application(root: Path, requested: bool) -> None:
    journal_path = root / "updates/transaction.json"
    journal = json.loads(journal_path.read_text(encoding="utf-8")) if journal_path.is_file() else {}
    if requested and (root / "app/Lovox.exe").is_file() and journal.get("phase") in {None, "rolled_back"}:
        restart_application(root)


def main():
    parser = argparse.ArgumentParser(description="Установка локального подписанного пакета LocalVoice")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--signature", type=Path)
    parser.add_argument("--recover", action="store_true")
    parser.add_argument("--wait-pids", default="")
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--launch-result", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--log-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.elevated and args.log_file:
        sys.stdout = sys.stderr = args.log_file.open("a", encoding="utf-8", buffering=1)
    if not BRAND.get("update_public_key"):
        raise SystemExit("В этой сборке не задан доверенный публичный ключ обновлений")
    root = args.root.resolve()
    for key in ("archive", "manifest", "signature", "launch_result", "log_file"):
        value = getattr(args, key)
        if value is not None:
            setattr(args, key, value.resolve())
    arguments = ["--root", str(root)]
    for key in ("archive", "manifest", "signature", "launch_result", "log_file"):
        value = getattr(args, key)
        if value is not None:
            arguments.extend(["--" + key.replace("_", "-"), str(value)])
    if args.wait_pids:
        arguments.extend(["--wait-pids", args.wait_pids])
    for key in ("recover", "restart", "elevated"):
        if getattr(args, key):
            arguments.append("--" + key)
    sys.argv[1:] = arguments
    executable_dir = Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False) and executable_dir in {
        root / "updater",
        root / "backups/previous/updater",
    }:
        # A separate copy can replace the installed updater as part of the signed transaction.
        runtime = data_dir("updates") / ("updater-runtime-" + uuid.uuid4().hex)
        runtime.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(executable_dir, runtime)
        with (data_dir("logs") / "updater.log").open("ab") as log:
            subprocess.Popen(
                [str(runtime / "LocalVoice.Updater.exe"), *sys.argv[1:]],
                cwd=runtime,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return
    if getattr(sys, "frozen", False):
        # Windows keeps the current directory open. The supervisor must not lock app/
        # while the elevated child tries to rename it, even when an older backend
        # launched us without an explicit cwd.
        os.chdir(executable_dir)
    if (
        getattr(sys, "frozen", False)
        and sys.platform == "win32"
        and not args.elevated
        and requires_elevation(root)
    ):
        consented = False
        started = time.time()
        child_args = sys.argv[1:].copy()
        if "--restart" in child_args:
            child_args.remove("--restart")
        if "--launch-result" in child_args:
            index = child_args.index("--launch-result")
            del child_args[index : index + 2]

        def accepted() -> None:
            nonlocal consented
            consented = True
            if args.launch_result:
                atomic_json(args.launch_result, {"state": "accepted"})

        try:
            elevate_and_wait(
                Path(sys.executable),
                [*child_args, "--elevated", "--log-file", str(data_dir("logs") / "updater-install.log")],
                accepted,
            )
        except Exception as exc:
            if args.launch_result and not args.launch_result.exists():
                atomic_json(args.launch_result, {"state": "error", "error": str(exc)})
            result_path = root / "updates/result.json"
            detail = None
            if result_path.is_file():
                result = json.loads(result_path.read_text(encoding="utf-8"))
                if result.get("state") == "error" and result.get("time", 0) >= started:
                    detail = result.get("error")
            restart_intact_application(root, consented and args.restart)
            if detail:
                raise RuntimeError(detail.removeprefix("Обновление не установлено: ")) from exc
            raise
        if args.restart:
            restart_application(root)  # Runs in the original, unelevated supervisor.
        return
    if args.launch_result:
        atomic_json(args.launch_result, {"state": "accepted", "elevated": args.elevated})
    try:
        apply_package(root, args)
    except Exception:
        restart_intact_application(root, args.restart)
        raise
    if args.restart:
        restart_application(root)


def apply_package(root: Path, args: argparse.Namespace) -> None:
    installed_version = root / "app" / "_internal" / "VERSION"
    current = (
        installed_version.read_text(encoding="utf-8").strip() if installed_version.is_file() else VERSION
    )
    if args.wait_pids:
        wait_for_application(root, [int(key) for key in args.wait_pids.split(",")])
    with file_lock(root / "updates.lock", blocking=False):
        if args.recover:
            recover(root)
        else:
            if not all([args.archive, args.manifest, args.signature]):
                raise ValueError("Нужны --archive, --manifest и --signature")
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
                atomic_json(
                    root / "updates/result.json",
                    {"state": "complete", "version": manifest["version"], "time": time.time()},
                )
                print(json.dumps({"phase": "complete", "version": manifest["version"]}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if "--root" in sys.argv:
            root = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
            try:
                (root / "updates").mkdir(parents=True, exist_ok=True)
                atomic_json(
                    root / "updates/result.json",
                    {
                        "state": "error",
                        "error": "Обновление не установлено: " + str(exc),
                        "time": time.time(),
                    },
                )
            except OSError:
                pass  # Keep the original error in stderr if the installation is not writable.
        raise
