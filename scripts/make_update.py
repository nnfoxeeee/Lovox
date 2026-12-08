"""Sign exact manifest bytes using a release-environment key, never a repository key."""

import base64
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import BRAND, VERSION

if os.environ.get("LOCALVOICE_RELEASE_KEY"):
    secret = base64.b64decode(os.environ["LOCALVOICE_RELEASE_KEY"], validate=True)
else:
    from signing_key import key_path, protect

    secret = protect(key_path().read_bytes(), decrypt=True)
private = Ed25519PrivateKey.from_private_bytes(secret)
public = base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
if public != BRAND.get("update_public_key"):
    raise SystemExit("Release key does not match the embedded trusted public key")
distribution = Path(os.environ.get("LOCALVOICE_BUILD_ROOT", "dist"))
source = distribution / "portable"
archive = distribution / "LocalVoice-Update-x64.zip"
files = {}
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as package:
    for component in ["app", "extension", "updater"]:
        for path in sorted((source / component).rglob("*")):
            if path.is_file() and path.name != "native-host.json":
                name = path.relative_to(source).as_posix()
                with path.open("rb") as stream:
                    files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
                package.write(path, name)
with archive.open("rb") as stream:
    checksum = hashlib.file_digest(stream, "sha256").hexdigest()
manifest = {
    "version": VERSION,
    "architecture": "x64",
    "min_updater": "0.1.3",
    "archive_sha256": checksum,
    "archive_size": archive.stat().st_size,
    "files": files,
}
raw = json.dumps(manifest, separators=(",", ":"), ensure_ascii=False).encode()
(distribution / "update-manifest.json").write_bytes(raw)
(distribution / "update-manifest.sig").write_bytes(base64.b64encode(private.sign(raw)))
(distribution / "SHA256SUMS.txt").write_text(checksum + "  " + archive.name + "\n", encoding="utf-8")
print("Signed update package created")
