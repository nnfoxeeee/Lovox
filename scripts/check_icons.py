"""Check actual PE icon resources against the checked-in multi-size ICO."""

import argparse
import struct
from pathlib import Path

import pefile

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--distribution", type=Path, default=ROOT / "dist")
args = parser.parse_args()
ico = (ROOT / "assets/lovox.ico").read_bytes()
count = struct.unpack_from("<H", ico, 4)[0]
expected = set()
for index in range(count):
    size, offset = struct.unpack_from("<II", ico, 6 + 16 * index + 8)
    expected.add(ico[offset : offset + size])
paths = [
    args.distribution / "portable/app" / name
    for name in ("Lovox.exe", "LocalVoice.Host.exe", "LocalVoice.Backend.exe", "LocalVoice.Register.exe")
]
paths.append(args.distribution / "portable/updater/LocalVoice.Updater.exe")
for path in paths:
    with pefile.PE(str(path)) as executable:
        frames = set()
        groups = []
        for resource in executable.DIRECTORY_ENTRY_RESOURCE.entries:
            if resource.id not in (3, 14):
                continue
            for entry in resource.directory.entries:
                for language in entry.directory.entries:
                    data = language.data.struct
                    raw = executable.get_data(data.OffsetToData, data.Size)
                    if resource.id == 3:
                        frames.add(raw)
                    else:
                        groups.append(raw)
        assert expected <= frames, f"Missing or incorrect icon frames: {path}"
        assert any(struct.unpack_from("<H", raw, 4)[0] == count for raw in groups), path
    assert (args.distribution / "portable/app/_internal/assets/lovox.ico").read_bytes() == ico
    print(f"Verified {count} Lovox icon sizes: {path.name}")
