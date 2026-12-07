"""Owner-only release key, protected by Windows DPAPI and never placed in the repository."""

import base64
import ctypes
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(value: bytes, decrypt: bool = False) -> bytes:
    buffer = ctypes.create_string_buffer(value)
    source = Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    if decrypt:
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)
        )
    else:
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(source), "Lovox release signing", None, None, None, 1, ctypes.byref(target)
        )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


def key_path() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "LovoxReleaseSigning" / "release.dpapi"


if __name__ == "__main__":
    path = key_path()
    if path.exists():
        key = Ed25519PrivateKey.from_private_bytes(protect(path.read_bytes(), decrypt=True))
    else:
        key = Ed25519PrivateKey.generate()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(protect(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())))
    brand_path = Path("brand.json")
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    public = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    if brand.get("update_public_key") and brand["update_public_key"] != public:
        raise SystemExit("Refusing to replace an existing trust root")
    brand["update_public_key"] = public
    brand_path.write_text(json.dumps(brand, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Release key is protected for this Windows account at", path)
