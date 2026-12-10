"""Run isolated extension UI/audio fixtures and actual Windows native-window integration."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
subprocess.run(
    [str(ROOT / ".tools/node-v22.16.0-win-x64/node.exe"), "scripts/extension_ui_qa.mjs"],
    check=True,
    timeout=120,
    cwd=ROOT,
)
subprocess.run([sys.executable, "scripts/extension_native_qa.py"], check=True, timeout=150, cwd=ROOT)
