import json
import os
import struct
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
distribution = Path(os.environ.get("LOCALVOICE_BUILD_ROOT", str(root / "dist")))
with tempfile.TemporaryDirectory(prefix="localvoice-frozen-check-") as temporary:
    raw = json.dumps({"id": "check", "version": 1, "command": "get_status"}).encode()
    result = subprocess.run(
        [str(distribution / "portable/app/LocalVoice.Host.exe")],
        input=struct.pack("<I", len(raw)) + raw,
        capture_output=True,
        timeout=15,
        env={**os.environ, "LOCALVOICE_HOME": temporary},
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    length = struct.unpack("<I", result.stdout[:4])[0]
    value = json.loads(result.stdout[4 : 4 + length])
    assert value["ok"] and value["result"]["state"] == "STOPPED"
    assert not (Path(temporary) / "connection.json").exists()
    subprocess.run(
        [str(distribution / "portable/app/LocalVoice.Backend.exe"), "--self-test"], check=True, timeout=30
    )
print("Frozen Host framing/status and Backend self-test passed")
