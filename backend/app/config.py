from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .location import selected_home

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
RESOURCE = Path(getattr(sys, "_MEIPASS", ROOT))
BRAND = json.loads((RESOURCE / "brand.json").read_text(encoding="utf-8-sig"))
VERSION = (RESOURCE / "VERSION").read_text(encoding="utf-8").strip()


def home() -> Path:
    root = selected_home()
    root.mkdir(parents=True, exist_ok=True)
    return root


def data_dir(name: str) -> Path:
    if name == "models" and os.environ.get("LOCALVOICE_MODELS"):
        path = Path(os.environ["LOCALVOICE_MODELS"]).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path
    path = home() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_json(path: Path, value: object) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)
