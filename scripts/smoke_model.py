"""Real Russian CPU model benchmark; never substitutes recorded/system speech."""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import bundles
from backend.app.config import data_dir
from backend.app.engines.alternative import tiny_runtime
from backend.app.engines.russian import F5Russian, KokoroRussian

parser = argparse.ArgumentParser()
parser.add_argument("--engine", choices=bundles.CATALOG, default="kokoro-ru")
parser.add_argument("--reference", type=Path)
parser.add_argument("--reference-text", default="")
parser.add_argument("--voice", default="kokoro-ru-masha")
parser.add_argument("--text", default="Доброе утро! Это проверка локального синтеза русской речи.")
parser.add_argument("--report", type=Path)
parser.add_argument("--speech-rate", type=float, default=1)
args = parser.parse_args()
bundles.validate(args.engine)
started = time.perf_counter()
folder = bundles.root(args.engine)
runtime: Any
if args.engine == "kokoro-ru":
    runtime = KokoroRussian(folder, 2)
elif args.engine == "f5-ru":
    if not args.reference or not args.reference_text:
        parser.error("F5 needs --reference and --reference-text")
    runtime = F5Russian(folder, 2)
else:
    runtime, stress = tiny_runtime(folder, 2)
loaded = time.perf_counter()
request = {
    "voice": args.voice,
    "reference": str(args.reference),
    "reference_text": args.reference_text,
    "speech_rate": args.speech_rate,
}
wave = (
    runtime.synthesize(args.text, voice=args.voice[-1], stress=stress, speed=args.speech_rate).audio
    if args.engine == "tiny-voca-ru"
    else runtime.synthesize(args.text, request)
)
wave = np.asarray(wave, dtype=np.float32)
assert wave.size and np.isfinite(wave).all() and np.max(np.abs(wave)) > 0.001
path = data_dir("benchmarks") / (args.engine + ".wav")
sf.write(path, wave, 24000, subtype="PCM_16")
report = {
    "model": args.engine,
    "provider": "CPUExecutionProvider",
    "threads": 2,
    "load_seconds": loaded - started,
    "seconds": time.perf_counter() - loaded,
    "audio_seconds": len(wave) / 24000,
    "peak": float(np.max(np.abs(wave))),
}
report_path = args.report or data_dir("benchmarks") / (args.engine + ".json")
report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, indent=2))
