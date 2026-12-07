import importlib.util
import io
import json
import struct
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.schemas import NativeRequest

spec = importlib.util.spec_from_file_location("host", Path(__file__).parents[1] / "native-host/host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def test_framing_unicode():
    stream = io.BytesIO()
    message = {"text": "Русский голос", "version": 1}
    host.write_message(stream, message)
    raw = stream.getvalue()
    assert struct.unpack("<I", raw[:4])[0] == len(raw[4:])
    stream.seek(0)
    assert host.read_message(stream) == message


@pytest.mark.parametrize("raw", [b"\x00", struct.pack("<I", 2**30), struct.pack("<I", 10) + b"{}"])
def test_invalid_frame(raw):
    with pytest.raises(ValueError):
        host.read_message(io.BytesIO(raw))


def test_empty_stream():
    assert host.read_message(io.BytesIO()) is None


@pytest.mark.parametrize(
    "value",
    [
        {"command": "exec", "args": "cmd.exe"},
        {"command": "start_session", "shell": True},
        {"command": "shutdown", "version": 2},
    ],
)
def test_strict_commands(value):
    with pytest.raises(ValidationError):
        NativeRequest.model_validate(value)


def test_status_does_not_launch(monkeypatch, tmp_path):
    from backend.app import launcher

    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path))
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: pytest.fail("must not launch"))
    assert host.Host().handle(NativeRequest(command="get_status"))["state"] == "STOPPED"


def test_real_host_process_status(tmp_path):
    import os
    import subprocess
    import sys

    data = json.dumps({"id": "1", "version": 1, "command": "get_status"}).encode()
    result = subprocess.run(
        [sys.executable, str(Path(__file__).parents[1] / "native-host/host.py")],
        input=struct.pack("<I", len(data)) + data,
        capture_output=True,
        env={**os.environ, "LOCALVOICE_HOME": str(tmp_path)},
        timeout=10,
    )
    assert result.returncode == 0
    value = host.read_message(io.BytesIO(result.stdout))
    assert value["ok"] and value["result"]["state"] == "STOPPED"
    assert not (tmp_path / "connection.json").exists()
