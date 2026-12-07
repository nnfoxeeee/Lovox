"""Explicit removal of retired model weights only; preserve voices, history and vendor source."""

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import data_dir, home

parser = argparse.ArgumentParser()
parser.add_argument(
    "--execute", action="store_true", help="Remove only the three named retired model directories"
)
args = parser.parse_args()
if args.execute and (home() / "connection.json").exists():
    raise SystemExit("Close Lovox before removing model files")
root = data_dir("models").resolve()
for name in ("MOSS-TTS-Nano-100M-ONNX", "MOSS-Audio-Tokenizer-Nano-ONNX", "qwen3-tts-0.6b"):
    path = root / name
    if path.is_symlink() or path.resolve().parent != root:
        raise SystemExit("Refusing a model directory outside the selected models root")
    if path.is_dir():
        size = sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())
        print(json.dumps({"model": name, "bytes": size, "remove": args.execute}))
        if args.execute:
            shutil.rmtree(path)
print("Personal voices, chat database and saved audio were not changed")
