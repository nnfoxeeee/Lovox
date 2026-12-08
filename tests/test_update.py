import base64
import hashlib
import json
import zipfile

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from updater import transaction
from updater.transaction import install, recover, safe_name, unpack_verified, verify_manifest


def package(tmp_path, entries=None):
    entries = entries or {"app/VERSION": b"0.2.0", "extension/manifest.json": b'{"version":"0.2.0"}'}
    archive = tmp_path / "update.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name, body in entries.items():
            z.writestr(name, body)
    manifest = {
        "version": "0.2.0",
        "architecture": "x64",
        "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "archive_size": archive.stat().st_size,
        "min_updater": "0.1.0",
        "files": {name: hashlib.sha256(body).hexdigest() for name, body in entries.items()},
    }
    key = Ed25519PrivateKey.generate()
    raw = json.dumps(manifest).encode()
    public = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    return archive, manifest, raw, key.sign(raw), public


def test_signature_and_downgrade(tmp_path):
    _, manifest, raw, signature, public = package(tmp_path)
    assert verify_manifest(raw, signature, public, "0.1.0") == manifest
    with pytest.raises(InvalidSignature):
        verify_manifest(raw + b" ", signature, public, "0.1.0")
    with pytest.raises(ValueError):
        verify_manifest(raw, signature, public, "0.2.0")


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "app/../../escape",
        "/app/file",
        "app/C:/evil",
        "app\\evil",
        "data/voices",
        "app/NUL.txt",
        "app/file.",
    ],
)
def test_paths(name):
    with pytest.raises(ValueError):
        safe_name(name)


def test_real_signed_two_version_update_and_data_preservation(tmp_path):
    archive, manifest, raw, signature, public = package(tmp_path)
    manifest = verify_manifest(raw, signature, public, "0.1.0")
    root = tmp_path / "installed"
    (root / "app").mkdir(parents=True)
    (root / "app/VERSION").write_text("0.1.0")
    registration = b'{"path":"machine-specific-host-path"}'
    (root / "app/native-host.json").write_bytes(registration)
    (root / "data/voices").mkdir(parents=True)
    (root / "data/voices/keep.wav").write_bytes(b"user-owned-voice")
    stage = tmp_path / "stage"
    unpack_verified(archive, manifest, stage)
    install(
        root,
        stage,
        manifest,
        health_check=lambda: (root / "app/VERSION").read_text() == "0.2.0" or pytest.fail(),
    )
    assert (root / "app/VERSION").read_text() == "0.2.0"
    assert (root / "backups/previous/app/VERSION").read_text() == "0.1.0"
    assert (root / "data/voices/keep.wav").read_bytes() == b"user-owned-voice"
    assert (root / "app/native-host.json").read_bytes() == registration


def test_failed_health_check_rolls_back(tmp_path):
    archive, manifest, *_ = package(
        tmp_path,
        {
            "app/VERSION": b"0.2.0",
            "extension/manifest.json": b'{"version":"0.2.0"}',
            "updater/VERSION": b"0.2.0",
        },
    )
    root = tmp_path / "installed"
    (root / "app").mkdir(parents=True)
    (root / "app/VERSION").write_text("0.1.0")
    (root / "updater").mkdir()
    (root / "updater/VERSION").write_text("0.1.0", encoding="utf-8")
    stage = tmp_path / "stage"
    unpack_verified(archive, manifest, stage)

    def fail():
        raise RuntimeError("health check failed")

    with pytest.raises(RuntimeError):
        install(root, stage, manifest, health_check=fail)
    assert (root / "app/VERSION").read_text() == "0.1.0"
    assert (root / "updater/VERSION").read_text(encoding="utf-8") == "0.1.0"
    assert not (root / "extension").exists()
    assert not recover(root)


def test_reject_corruption_and_zip_slip(tmp_path):
    archive, manifest, *_ = package(tmp_path, {"app/../../escape": b"evil"})
    with pytest.raises(ValueError):
        unpack_verified(archive, manifest, tmp_path / "stage")
    archive.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        unpack_verified(archive, manifest, tmp_path / "stage2")


def test_program_permissions_restored_before_health_check(tmp_path, monkeypatch):
    archive, manifest, *_ = package(tmp_path)
    root = tmp_path / "installed"
    root.mkdir()
    stage = tmp_path / "stage"
    unpack_verified(archive, manifest, stage)
    events = []

    def permissions(installation, components):
        assert installation == root
        assert set(components) == {"app", "extension"}
        assert (root / "app/VERSION").read_text(encoding="utf-8") == "0.2.0"
        events.append("permissions")

    monkeypatch.setattr(transaction, "inherit_installation_permissions", permissions)
    install(root, stage, manifest, health_check=lambda: events.append("health"))
    assert events == ["permissions", "health"]


def test_failed_permission_restore_rolls_back(tmp_path, monkeypatch):
    archive, manifest, *_ = package(tmp_path)
    root = tmp_path / "installed"
    (root / "app").mkdir(parents=True)
    (root / "app/VERSION").write_text("0.1.0", encoding="utf-8")
    stage = tmp_path / "stage"
    unpack_verified(archive, manifest, stage)

    def fail(*args):
        raise PermissionError("ACL reset failed")

    monkeypatch.setattr(transaction, "inherit_installation_permissions", fail)
    with pytest.raises(PermissionError, match="ACL reset failed"):
        install(root, stage, manifest, health_check=lambda: pytest.fail("must roll back before health"))
    assert (root / "app/VERSION").read_text(encoding="utf-8") == "0.1.0"
    assert not (root / "extension").exists()
