"""Prepare the independent, unmodified eSpeak CLI and its complete corresponding source."""

import hashlib
import json
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
cache = ROOT / ".runtime/espeak-1.52.0"
cache.mkdir(parents=True, exist_ok=True)
destination = ROOT / "components/espeak"
destination.mkdir(parents=True, exist_ok=True)
pins = {
    "espeak-ng.msi": (
        "https://github.com/espeak-ng/espeak-ng/releases/download/1.52.0/espeak-ng.msi",
        "7f673c709ea5dd579d3b5ebb98688cc575328a6ab7438d2bc405b88cedaeafb9",
    ),
    "source-1.52.0.tar.gz": (
        "https://codeload.github.com/espeak-ng/espeak-ng/tar.gz/refs/tags/1.52.0",
        "bb4338102ff3b49a81423da8a1a158b420124b055b60fa76cfb4b18677130a23",
    ),
}
for name, (url, expected) in pins.items():
    path = cache / name
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        temporary = path.with_suffix(path.suffix + ".part")
        with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as stream:
            shutil.copyfileobj(response, stream)
        if hashlib.sha256(temporary.read_bytes()).hexdigest() != expected:
            temporary.unlink()
            raise ValueError("Phonemizer source/archive checksum mismatch")
        temporary.replace(path)
binaries = {
    "espeak-ng.exe": "3080ec3822c1b266ef557c710bc79a97d20a7ab133a34bac308b81ab0afc733e",
    "libespeak-ng.dll": "e737572df0a35a32b7bd444537c661c1c916b13b0b91351030c7f1d531307beb",
}
extracted = cache / "extracted/eSpeak NG"
if not all((extracted / name).is_file() for name in binaries):
    # Administrative extraction only: never install/register eSpeak on the build machine.
    subprocess.run(
        ["msiexec.exe", "/a", str(cache / "espeak-ng.msi"), "/qn", "TARGETDIR=" + str(cache / "extracted")],
        check=True,
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
for name, expected in binaries.items():
    path = extracted / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("Unexpected phonemizer executable")
    shutil.copyfile(path, destination / name)
shutil.copyfile(cache / "source-1.52.0.tar.gz", destination / "source-1.52.0.tar.gz")
with tarfile.open(cache / "source-1.52.0.tar.gz") as archive:
    member = next(m for m in archive.getmembers() if m.name.endswith("/COPYING"))
    stream = archive.extractfile(member)
    assert stream is not None
    (destination / "COPYING").write_bytes(stream.read())
(destination / "UPSTREAM.json").write_text(
    json.dumps(
        {
            "version": "1.52.0",
            "license": "GPL-3.0-or-later",
            "changes": "Unmodified upstream executables; used only as a separate IPA CLI, never as audio.",
            "downloads": pins,
            "binaries": binaries,
        },
        indent=2,
    )
    + "\n",
    encoding="utf-8",
)
print("Independent eSpeak phonemizer, GPL license and complete corresponding source prepared")
