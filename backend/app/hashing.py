"""Streaming SHA-256 for pinned downloads and local audio cache keys."""

import hashlib
from pathlib import Path


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
