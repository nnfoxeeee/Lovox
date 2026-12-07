"""Frozen two-version/rollback acceptance in an isolated copy; no real installation is modified.

The supplied WAV is used only to verify storage preservation, never as synthesized output.
Ephemeral fixture signing keys replace the trust root only inside the isolated QA copy.
"""

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

import httpx
import psutil
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.chats import Chats, generation_dir
from backend.app.config import data_dir
from backend.app.storage import Storage

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--audio", type=Path, required=True, help="Existing authorized WAV; storage-preservation fixture only"
)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
qa = root / ".runtime" / ("frozen-update-qa-" + uuid.uuid4().hex[:8])
qa.mkdir(parents=True)
installed = qa / "installed"
shutil.copytree(root / "dist/portable", installed)
os.environ["LOCALVOICE_HOME"] = str(installed)
store = Storage()
chats = Chats(store)
chat = chats.create("Приёмка обновления")
msg = chats.add_message(chat["id"], "Сохранённая настоящая речь", "Ava")
key = uuid.uuid4().hex
folder = generation_dir(chat["id"], key)
folder.mkdir(parents=True)
source = args.audio
audio = source.read_bytes()
(folder / "full.wav").write_bytes(audio)
job = {
    "id": key,
    "chat_id": chat["id"],
    "message_id": msg["id"],
    "text": msg["text"],
    "voice": "Ava",
    "state": "completed",
    "chunks": [],
    "history": True,
    "duration": 4.72,
    "playback": "completed",
    "created": time.time(),
}
chats.sync_job(job)
store.put(
    "voices", "qa-profile", {"id": "qa-profile", "name": "Сохранённый голос", "builtin": False, "duration": 5}
)
voice = data_dir("voices") / "qa-profile"
voice.mkdir()
(voice / "prepared.wav").write_bytes(audio)
store.close()
private = Ed25519PrivateKey.generate()
public = base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
for component in ["app", "updater"]:
    brand_path = installed / component / "_internal/brand.json"
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    brand["update_public_key"] = public
    brand_path.write_text(json.dumps(brand), encoding="utf-8")
registration = b'{"path":"QA registration preserved without changing the Windows registry"}'
(installed / "app/native-host.json").write_bytes(registration)


def package(version, broken=False):
    target = qa / ("bad" if broken else "good")
    target.mkdir()
    files = {}
    archive = target / "package.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for component in ["app", "extension"]:
            for path in sorted((root / "dist/portable" / component).rglob("*")):
                if not path.is_file() or path.name == "native-host.json":
                    continue
                name = path.relative_to(root / "dist/portable").as_posix()
                body = path.read_bytes()
                if name == "app/_internal/brand.json":
                    value = json.loads(body)
                    value["update_public_key"] = public
                    body = json.dumps(value).encode()
                if name == "app/_internal/VERSION":
                    body = (version + "\n").encode()
                if name == "extension/manifest.json":
                    value = json.loads(body)
                    value["version"] = version
                    body = json.dumps(value).encode()
                if broken and name == "app/LocalVoice.Backend.exe":
                    body = b"deliberately invalid QA executable"
                files[name] = hashlib.sha256(body).hexdigest()
                z.writestr(name, body)
    with archive.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    manifest = {
        "version": version,
        "architecture": "x64",
        "min_updater": "0.2.0",
        "archive_size": archive.stat().st_size,
        "archive_sha256": digest,
        "files": files,
    }
    raw = json.dumps(manifest, separators=(",", ":")).encode()
    (target / "manifest.json").write_bytes(raw)
    (target / "manifest.sig").write_bytes(base64.b64encode(private.sign(raw)))
    return target


def install_package(target):
    return subprocess.run(
        [
            str(installed / "updater/LocalVoice.Updater.exe"),
            "--root",
            str(installed),
            "--archive",
            str(target / "package.zip"),
            "--manifest",
            str(target / "manifest.json"),
            "--signature",
            str(target / "manifest.sig"),
        ],
        capture_output=True,
        timeout=100,
        env=os.environ,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def preserved():
    assert (folder / "full.wav").read_bytes() == audio
    assert (voice / "prepared.wav").read_bytes() == audio
    assert (installed / "app/native-host.json").read_bytes() == registration
    store = Storage()
    rows = Chats(store).messages(chat["id"])["items"]
    assert rows[0]["text"] == msg["text"]
    assert store.get("voices", "qa-profile")
    store.close()


good = package("0.2.1")
result = install_package(good)
assert result.returncode == 0, result.stderr.decode(errors="replace")
preserved()
assert (installed / "app/_internal/VERSION").read_text(encoding="utf-8").strip() == "0.2.1"
assert not (installed / "connection.json").exists(), "Health check started a persistent backend"
bad = package("0.2.2", True)
result = install_package(bad)
assert result.returncode != 0, "Broken candidate was accepted"
preserved()
assert (installed / "app/_internal/VERSION").read_text(encoding="utf-8").strip() == "0.2.1"
assert (
    json.loads((installed / "updates/transaction.json").read_text(encoding="utf-8"))["phase"] == "rolled_back"
)
result = install_package(good)
assert result.returncode != 0, "Same-version package was accepted after rollback"
child = subprocess.Popen(
    [str(installed / "app/Lovox.exe"), "--no-browser"],
    env=os.environ,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    creationflags=subprocess.CREATE_NO_WINDOW,
)
try:
    info = None
    for _ in range(120):
        try:
            info = json.loads((installed / "connection.json").read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            time.sleep(0.1)
    assert info, "Updated launcher did not start"
    with httpx.Client(
        base_url=info["url"],
        headers={"Authorization": "Bearer " + info["token"]},
        trust_env=False,
        timeout=10,
    ) as client:
        status = client.get("/api/status").json()
        assert status["version"] == "0.2.1" and not status["model_loaded"]
        assert client.get("/api/v1/audio/" + key).content == audio
        assert not client.get("/api/status").json()["model_loaded"]
        client.post("/api/shutdown")
    child.wait(timeout=10)
    for _ in range(100):
        if not psutil.pid_exists(info["pid"]):
            break
        time.sleep(0.1)
    assert not psutil.pid_exists(info["pid"])
finally:
    if child.poll() is None:
        child.kill()
print(
    json.dumps(
        {
            "frozen_two_versions": True,
            "signature_and_hashes": True,
            "chats_audio_voices_preserved": True,
            "failed_healthcheck_rollback": True,
            "same_version_rejected": True,
            "updated_launcher_and_api": True,
            "saved_replay_without_model": True,
            "healthcheck_no_resident_backend": True,
        }
    )
)
