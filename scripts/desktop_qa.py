"""Real native window -> WebView2 UI -> active worker -> WM_CLOSE -> all owned processes exit."""

import argparse
import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import httpx
import psutil

ROOT = Path(__file__).resolve().parents[1]


def wait_for(check, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError("Timed out waiting for isolated desktop QA")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frozen", action="store_true")
    parser.add_argument("--unresponsive", action="store_true")
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--playwright", type=Path, required=True)
    args = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    tag = "frozen" if args.frozen else "source"
    if args.unresponsive:
        tag += "-unresponsive"
    if args.gpu:
        tag += "-gpu"
    report_path = ROOT / "docs" / f"desktop-{tag}-qa.json"
    process_ids = set()
    with tempfile.TemporaryDirectory(prefix="lovox-native-qa-", ignore_cleanup_errors=True) as temporary:
        env = {
            **os.environ,
            "LOCALVOICE_HOME": temporary,
            "LOCALVOICE_MODELS": str(args.models.resolve()),
            "LOCALVOICE_DESKTOP_QA_PORT": str(port),
            "LOCALVOICE_PLAYWRIGHT": str(args.playwright.resolve()),
            "LOCALVOICE_QA_GPU": "1" if args.gpu else "",
        }
        env.pop("LOCALVOICE_BROWSER_COMMAND", None)
        logfile = ROOT / ".runtime" / f"desktop-{tag}-qa.log"
        with logfile.open("wb") as log:
            child = subprocess.Popen(
                [
                    str(
                        Path(os.environ.get("LOCALVOICE_BUILD_ROOT", str(ROOT / "dist")))
                        / "portable/app/Lovox.exe"
                    )
                ]
                if args.frozen
                else [sys.executable, "-m", "backend.app.launcher"],
                cwd=ROOT,
                env=env,
                stdout=log,
                stderr=log,
            )
            info = None
            try:
                connection = Path(temporary) / "connection.json"
                wait_for(connection.is_file)
                info = json.loads(connection.read_text(encoding="utf-8"))
                process_ids.add(info["pid"])
                headers = {"Authorization": "Bearer " + info["token"]}
                with httpx.Client(trust_env=False, timeout=1) as client:

                    def cdp_ready():
                        if child.poll() is not None:
                            raise AssertionError(logfile.read_text(encoding="utf-8", errors="replace"))
                        try:
                            return client.get(f"http://127.0.0.1:{port}/json/version").status_code == 200
                        except httpx.HTTPError:
                            return False

                    wait_for(cdp_ready, 45)
                process_ids.update(p.pid for p in psutil.Process(child.pid).children(recursive=True))
                result = subprocess.run(
                    [
                        str(args.node.resolve()),
                        str(ROOT / "scripts/desktop_qa.cjs"),
                        str(port),
                        info["url"],
                        str(ROOT / "docs/screenshots" / f"desktop-{tag}.png"),
                        str(args.models.resolve() / "tiny-voca-ru"),
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=180 if args.gpu else 60,
                )
                assert result.returncode == 0, result.stderr
                with httpx.Client(
                    base_url=info["url"], headers=headers, trust_env=False, timeout=5
                ) as client:
                    wait_for(lambda: client.get("/api/status").json()["model_loaded"])
                if args.gpu:
                    with httpx.Client(
                        base_url=info["url"], headers=headers, trust_env=False, timeout=5
                    ) as client:
                        wait_for(
                            lambda: (
                                client.get("/api/diagnostics")
                                .json()["metrics"]
                                .get("compute", {})
                                .get("backend")
                                == "vulkan"
                            ),
                            120,
                        )
                else:
                    wait_for(
                        lambda: any(
                            any("worker.py" in argument for argument in process.cmdline())
                            for process in psutil.Process(info["pid"]).children(recursive=True)
                        ),
                        300,
                    )
                # Only capture descendants owned by this isolated launcher/backend.
                descendants = psutil.Process(child.pid).children(recursive=True)
                process_ids.update(p.pid for p in descendants)
                assert any(p.name().lower().startswith("msedgewebview2") for p in descendants)
                if args.unresponsive:
                    psutil.Process(info["pid"]).suspend()
                hwnds = []
                callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

                def find_window(hwnd, _):
                    pid = ctypes.c_ulong()
                    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    # Windows venv python.exe can delegate to the base interpreter process.
                    if pid.value in process_ids | {child.pid} and ctypes.windll.user32.IsWindowVisible(hwnd):
                        hwnds.append(hwnd)
                    return True

                ctypes.windll.user32.EnumWindows(callback_type(find_window), 0)
                assert hwnds, "No visible native application window"
                get_icon = ctypes.windll.user32.SendMessageW
                get_icon.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
                get_icon.restype = ctypes.c_void_p
                assert any(get_icon(hwnd, 0x007F, 1, 0) for hwnd in hwnds), "Native window has no icon"
                from window_icon_qa import assert_lovox_window

                for hwnd in hwnds:
                    assert_lovox_window(hwnd, ROOT / "assets/lovox.ico")
                for hwnd in hwnds:
                    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
                child.wait(timeout=40)
                wait_for(lambda: not any(psutil.pid_exists(pid) for pid in process_ids), 20)
                report = {
                    "native_window": True,
                    "window_icon_present": True,
                    "window_icon_pixels_match": True,
                    "taskbar_identity_matches": True,
                    "webview2": True,
                    "ui": json.loads(result.stdout),
                    "closed_with_active_worker": True,
                    "extra_session_did_not_keep_runtime_alive": True,
                    "all_owned_processes_exited": True,
                    "frozen": args.frozen,
                    "unresponsive_backend": args.unresponsive,
                    "gpu": args.gpu,
                }
                report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                print(json.dumps(report, indent=2))
            except Exception:
                traceback.print_exc()
                raise
            finally:
                if child.poll() is None:
                    for descendant in psutil.Process(child.pid).children(recursive=True):
                        try:
                            descendant.kill()
                        except psutil.NoSuchProcess:
                            pass
                    child.kill()
                    child.wait(timeout=5)
                if info:
                    try:
                        process = psutil.Process(info["pid"])
                        if abs(process.create_time() - info["created"]) < 0.01:
                            for descendant in process.children(recursive=True):
                                descendant.kill()
                            process.kill()
                    except psutil.NoSuchProcess:
                        pass


if __name__ == "__main__":
    main()
