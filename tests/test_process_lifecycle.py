"""Actual subprocess/loopback tests, no model or browser mocks."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psutil


def wait_info(folder: Path, child):
    for _ in range(150):
        try:
            info = json.loads((folder / "connection.json").read_text(encoding="utf-8"))
            headers = {"Authorization": "Bearer " + info["token"]}
            if (
                httpx.get(
                    info["url"] + "/api/status", headers=headers, trust_env=False, timeout=0.3
                ).status_code
                == 200
            ):
                return info, headers
        except (OSError, ValueError, httpx.HTTPError):
            pass
        assert child.poll() is None
        time.sleep(0.1)
    raise AssertionError("backend startup timeout")


def test_actual_backend_releases_port_and_all_children(tmp_path):
    child = subprocess.Popen(
        [sys.executable, "-m", "backend.app.main"],
        env={**os.environ, "LOCALVOICE_HOME": str(tmp_path)},
        stdout=subprocess.DEVNULL,
    )
    worker_pid = None
    try:
        info, headers = wait_info(tmp_path, child)
        with httpx.Client(base_url=info["url"], headers=headers, trust_env=False) as client:
            session = client.post("/api/sessions").json()["id"]
            # Missing optional models fail before launching any inference child.
            result = client.post("/api/jobs", json={"text": "Проверка отсутствующей модели."})
            assert result.status_code == 400
            assert not client.get("/api/status").json()["model_loaded"]
            assert not psutil.Process(info["pid"]).children()
            client.delete("/api/sessions/" + session)
        child.wait(timeout=10)
        assert child.returncode == 0
        assert not worker_pid or not psutil.pid_exists(worker_pid)
        port = int(info["url"].rsplit(":", 1)[1])
        with socket.socket() as check:
            assert check.connect_ex(("127.0.0.1", port)) != 0
        assert not (tmp_path / "connection.json").exists()
    finally:
        if child.poll() is None:
            for process in psutil.Process(child.pid).children(recursive=True):
                process.kill()
            child.terminate()
            child.wait(timeout=5)
