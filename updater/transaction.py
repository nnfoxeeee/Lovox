from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import time
import zipfile
from functools import partial
from pathlib import Path, PurePosixPath

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from backend.app.config import atomic_json

MAX_ARCHIVE = 2 * 1024**3
MAX_EXPANDED = 4 * 1024**3
COMPONENTS = {"app", "extension", "updater"}


def retry_filesystem(operation):
    deadline = time.monotonic() + 10
    while True:
        try:
            return operation()
        except OSError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33, 145} or time.monotonic() >= deadline:
                raise
            time.sleep(0.2)


def remove_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)


def inherit_installation_permissions(root: Path, components: list[str]) -> None:
    if os.name != "nt":
        return
    tool = Path(os.environ["SystemRoot"]) / "System32/icacls.exe"
    for component in components:
        if component not in COMPONENTS:
            raise ValueError("Недопустимый компонент для восстановления прав")
        # tempfile creates a private directory for the elevated account. Moving its
        # children preserves that DACL, which can exclude the ordinary app user.
        # Reset only installed program components to inherit their installation's ACL.
        subprocess.run(
            [str(tool), str(root / component), "/reset", "/T", "/Q"],
            check=True,
            timeout=120,
            capture_output=True,
            cwd=root,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def version(value: str) -> tuple[int, int, int]:
    import re

    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise ValueError("Ожидается стабильная версия MAJOR.MINOR.PATCH")
    major, minor, patch = map(int, value.split("."))
    return major, minor, patch


def verify_manifest(
    raw: bytes, signature: bytes, public_key: str, current: str, updater_version: str | None = None
) -> dict:
    key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
    key.verify(signature, raw)
    manifest = json.loads(raw)
    required = {"version", "architecture", "archive_sha256", "archive_size", "files", "min_updater"}
    if set(manifest) != required or manifest["architecture"] != "x64":
        raise ValueError("Несовместимый манифест")
    if version(manifest["version"]) <= version(current) or version(manifest["min_updater"]) > version(
        updater_version or current
    ):
        raise ValueError("Неподдерживаемая версия обновления")
    if not 0 < manifest["archive_size"] <= MAX_ARCHIVE:
        raise ValueError("Недопустимый размер обновления")
    return manifest


def safe_name(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or ":" in name
        or not path.parts
        or path.parts[0] not in COMPONENTS
        or any(part.endswith((".", " ")) for part in path.parts)
    ):
        raise ValueError("Недопустимый путь в обновлении")
    reserved = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if any(part.split(".")[0].upper() in reserved for part in path.parts):
        raise ValueError("Зарезервированный путь Windows")
    return path


def hash_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack_verified(archive: Path, manifest: dict, stage: Path) -> None:
    if archive.stat().st_size != manifest["archive_size"] or hash_file(archive) != manifest["archive_sha256"]:
        raise ValueError("Контрольная сумма пакета не совпадает")
    if stage.exists() and any(stage.iterdir()):
        raise ValueError("Папка подготовки должна быть пустой")
    stage.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as package:
        members = [i for i in package.infolist() if not i.is_dir()]
        if sum(i.file_size for i in members) > MAX_EXPANDED:
            raise ValueError("Распакованный пакет слишком большой")
        names = [i.filename for i in members]
        if len(set(n.lower() for n in names)) != len(names) or set(names) != set(manifest["files"]):
            raise ValueError("Состав пакета не совпадает с манифестом")
        for item in members:
            relative = safe_name(item.filename)
            if (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Символические ссылки запрещены")
            target = stage.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.open(item) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            if hash_file(target) != manifest["files"][item.filename]:
                raise ValueError("Контрольная сумма файла не совпадает")


def recover(root: Path) -> bool:
    journal = root / "updates" / "transaction.json"
    if not journal.exists():
        return False
    state = json.loads(journal.read_text(encoding="utf-8"))
    if state["phase"] in {"complete", "rolled_back"}:
        return False
    backup = root / "backups" / "previous"
    for component in state["components"]:
        if component not in COMPONENTS:
            raise ValueError("Повреждён журнал транзакции")
        previous = backup / component
        current = root / component
        if previous.exists():
            if current.exists():
                retry_filesystem(partial(remove_tree, current))
            retry_filesystem(partial(os.replace, previous, current))
        elif component in state.get("new_components", []) and current.exists():
            retry_filesystem(partial(remove_tree, current))
    state["phase"] = "rolled_back"
    atomic_json(journal, state)
    return True


def install(root: Path, stage: Path, manifest: dict, health_check=None) -> None:
    root = root.resolve()
    components = [c for c in sorted(COMPONENTS) if (stage / c).is_dir()]
    if not components:
        raise ValueError("В пакете нет программных компонентов")
    backup = root / "backups" / "previous"
    journal = root / "updates" / "transaction.json"
    journal.parent.mkdir(parents=True, exist_ok=True)
    recover(root)
    if backup.exists():
        retry_filesystem(partial(remove_tree, backup))
    backup.mkdir(parents=True)
    state = {
        "phase": "prepared",
        "version": manifest["version"],
        "components": components,
        "new_components": [c for c in components if not (root / c).exists()],
    }
    atomic_json(journal, state)
    try:
        for component in components:
            current = root / component
            if current.exists():
                retry_filesystem(partial(os.replace, current, backup / component))
            retry_filesystem(partial(os.replace, stage / component, current))
        # This machine-specific registration is intentionally excluded from public archives.
        registration = backup / "app" / "native-host.json"
        if "app" in components and registration.is_file():
            shutil.copyfile(registration, root / "app" / "native-host.json")
        inherit_installation_permissions(root, components)
        state["phase"] = "health_check"
        atomic_json(journal, state)
        installed_version = root / "app/_internal/VERSION"
        if (
            installed_version.is_file()
            and installed_version.read_text(encoding="utf-8").strip() != manifest["version"]
        ):
            raise ValueError("Установленная версия не совпадает с подписанным обновлением")
        if health_check:
            health_check()
        else:
            executable = root / "app" / "LocalVoice.Backend.exe"
            subprocess.run(
                [str(executable), "--self-test"],
                cwd=root,
                check=True,
                timeout=30,
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        state["phase"] = "complete"
        atomic_json(journal, state)
    except Exception:
        recover(root)
        raise
