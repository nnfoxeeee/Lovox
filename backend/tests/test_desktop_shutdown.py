import subprocess
import sys
import time

import httpx
import psutil

from backend.app.desktop import shutdown_runtime


def test_shutdown_kills_owned_helpers_when_backend_is_unresponsive(tmp_path, monkeypatch):
    marker = tmp_path / "helper.pid"
    script = (
        "import subprocess,sys,time;from pathlib import Path;"
        "child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        "handover=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)','--move-data']);"
        "Path(sys.argv[1]).write_text(str(child.pid),encoding='utf-8');time.sleep(60)"
    )
    child = subprocess.Popen([sys.executable, "-c", script, str(marker)])
    helpers = []
    try:
        deadline = time.monotonic() + 10
        while not marker.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.is_file()
        process = psutil.Process(child.pid)
        helpers = process.children(recursive=True)
        assert helpers
        maintenance = [helper for helper in helpers if "--move-data" in helper.cmdline()]
        assert maintenance

        def disconnected(*args, **kwargs):
            raise httpx.ConnectError("Isolated unresponsive QA backend")

        monkeypatch.setattr(httpx.Client, "post", disconnected)
        info = {
            "pid": child.pid,
            "created": process.create_time(),
            "url": "http://127.0.0.1:1",
            "token": "qa",
        }
        # A stale PID identity must never kill a different process.
        shutdown_runtime({**info, "created": info["created"] - 10}, grace_seconds=0.1)
        assert process.is_running()
        shutdown_runtime(info, grace_seconds=0.1)
        child.wait(timeout=5)
        assert not any(helper.is_running() for helper in helpers if helper not in maintenance)
        assert all(helper.is_running() for helper in maintenance)
    finally:
        for helper in helpers:
            try:
                helper.kill()
            except psutil.NoSuchProcess:
                pass
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
