"""Package the existing synthetic F/M prompts with their notices; no user recordings.

Usage: python scripts/build_cosy_prompts.py --runtime PATH_TO_VERIFIED_019_RUNTIME_ZIP --output FILE.zip
"""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path


def build(runtime: Path, output: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "models.lock.json").read_text(encoding="utf-8"))
    expected = next(f for f in manifest["cosyvoice3"]["files"] if f["path"] == "runtime.zip")
    with runtime.open("rb") as stream:
        if (
            runtime.stat().st_size != expected["size"]
            or hashlib.file_digest(stream, "sha256").hexdigest() != expected["sha256"]
        ):
            raise ValueError("The source CosyVoice CPU component does not match the pinned checksum")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(runtime) as source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name in [
            "prompts/F.wav",
            "prompts/M.wav",
            "prompts/text.txt",
            "prompts/NOTICE.txt",
            "licenses/tiny-voca-ru/LICENSE",
            "licenses/tiny-voca-ru/NOTICE",
        ]:
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 11, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(info, source.read(name))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build(args.runtime, args.output)
