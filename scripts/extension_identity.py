import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

p = Path("extension/manifest.json")
m = json.loads(p.read_text(encoding="utf-8"))
if "key" not in m:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    m["key"] = base64.b64encode(
        key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    ).decode()
    p.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
raw = hashlib.sha256(base64.b64decode(m["key"])).digest()[:16]
id = "".join(chr(ord("a") + int(c, 16)) for c in raw.hex())
p = Path("brand.json")
b = json.loads(p.read_text(encoding="utf-8"))
b["extension_id"] = id
p.write_text(json.dumps(b, indent=2))
print("Stable extension ID:", id)
