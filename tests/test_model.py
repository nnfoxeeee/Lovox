"""Opt-in real inference acceptance test; missing assets are an explicit skip."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(
    os.environ.get("LOCALVOICE_TEST_MODEL") != "1", reason="Real model weights must be installed explicitly"
)
def test_real_russian_and_voice_clone():
    reference = os.environ.get("LOCALVOICE_TEST_REFERENCE")
    assert reference and Path(reference).is_file(), (
        "Set LOCALVOICE_TEST_REFERENCE to an authorized voice sample"
    )
    transcript = os.environ.get("LOCALVOICE_TEST_REFERENCE_TEXT")
    assert transcript, "Set LOCALVOICE_TEST_REFERENCE_TEXT to the exact recording transcript"
    subprocess.run(
        [sys.executable, "scripts/smoke_model.py", "--engine", "cosyvoice3"], check=True, timeout=1200
    )
    subprocess.run(
        [
            sys.executable,
            "scripts/smoke_model.py",
            "--engine",
            "cosyvoice3",
            "--reference",
            reference,
            "--reference-text",
            transcript,
        ],
        check=True,
        timeout=1200,
    )
