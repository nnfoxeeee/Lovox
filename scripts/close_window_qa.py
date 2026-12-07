"""Send WM_CLOSE only to our frozen native window with the exact isolated QA data home."""

import argparse
import ctypes
import os
from pathlib import Path

import psutil

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--data-home", type=Path, required=True)
args = parser.parse_args()
qa_home = args.data_home.resolve()
assert qa_home.is_relative_to((root / ".runtime").resolve()), "Only workspace QA data homes are allowed"
executable = (root / "dist/portable/app/Lovox.exe").resolve()
pids = set()
for process in psutil.process_iter(["exe"]):
    try:
        if process.info["exe"] and Path(process.info["exe"]).resolve() == executable:
            value = process.environ().get("LOCALVOICE_HOME")
            if value and Path(value).resolve() == qa_home:
                pids.add(process.pid)
    except (OSError, psutil.Error):
        pass
assert pids, "No matching isolated native Lovox process"
callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
closed = []


def close(hwnd, _):
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value in pids and ctypes.windll.user32.IsWindowVisible(hwnd):
        title = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(hwnd), title, 256)
        if title.value == "Lovox":
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
            closed.append(pid.value)
    return True


assert os.name == "nt"
ctypes.windll.user32.EnumWindows(callback_type(close), 0)
assert closed, "No visible isolated native Lovox window"
print("WM_CLOSE sent to isolated QA window")
