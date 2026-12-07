"""Explicit Win32 window/taskbar identity, independent of the Python host icon."""

import ctypes as c
import subprocess
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

APP_ID = "nnfoxeeee.Lovox"
PROPERTY_NAMES = {2: "relaunch_command", 3: "icon_resource", 4: "display_name", 5: "app_id"}


class GUID(c.Structure):
    _fields_ = [("data", c.c_ubyte * 16)]

    @classmethod
    def parse(cls, value):
        return cls((c.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le))


class PropertyKey(c.Structure):
    _fields_ = [("fmtid", GUID), ("pid", c.c_ulong)]


class VariantValue(c.Union):
    _fields_ = [("pointer", c.c_void_p), ("storage", c.c_ubyte * 16)]


class PropVariant(c.Structure):
    _fields_ = [("vt", c.c_ushort), ("reserved", c.c_ushort * 3), ("value", VariantValue)]


def checked(result):
    if result < 0:
        raise OSError(f"Windows application identity failed: 0x{result & 0xFFFFFFFF:08X}")


def set_process_identity():
    method = c.windll.shell32.SetCurrentProcessExplicitAppUserModelID
    method.argtypes = [c.c_wchar_p]
    method.restype = c.c_long
    checked(method(APP_ID))


@contextmanager
def property_store(hwnd: int):
    ole = c.windll.ole32
    initialized = ole.CoInitializeEx(None, 2) in (0, 1)
    interface = c.c_void_p()
    method = c.windll.shell32.SHGetPropertyStoreForWindow
    method.argtypes = [c.c_void_p, c.POINTER(GUID), c.POINTER(c.c_void_p)]
    method.restype = c.c_long
    try:
        checked(method(hwnd, c.byref(GUID.parse("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")), c.byref(interface)))
        table = c.cast(interface, c.POINTER(c.POINTER(c.c_void_p))).contents
        yield interface, table
    finally:
        if interface:
            c.WINFUNCTYPE(c.c_ulong, c.c_void_p)(table[2])(interface)
        if initialized:
            ole.CoUninitialize()


def property_key(pid):
    return PropertyKey(GUID.parse("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), pid)


def window_properties(hwnd: int) -> dict:
    result = {}
    with property_store(hwnd) as (interface, table):
        read = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(PropertyKey), c.POINTER(PropVariant))(table[5])
        for pid, name in PROPERTY_NAMES.items():
            value = PropVariant()
            checked(read(interface, c.byref(property_key(pid)), c.byref(value)))
            try:
                result[name] = c.wstring_at(value.value.pointer) if value.vt == 31 else ""
            finally:
                c.windll.ole32.PropVariantClear(c.byref(value))
    return result


def apply_window_identity(hwnd: int, icon: Path) -> list[int]:
    icon = icon.resolve()
    command = (
        [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "backend.app.launcher"]
    )
    values = {2: subprocess.list2cmdline(command), 4: "Lovox", 3: str(icon) + ",0", 5: APP_ID}
    with property_store(hwnd) as (interface, table):
        write = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(PropertyKey), c.POINTER(PropVariant))(table[6])
        for pid, text in values.items():
            buffer = c.create_unicode_buffer(text)
            value = PropVariant(vt=31, value=VariantValue(pointer=c.cast(buffer, c.c_void_p)))
            checked(write(interface, c.byref(property_key(pid)), c.byref(value)))
        checked(c.WINFUNCTYPE(c.c_long, c.c_void_p)(table[7])(interface))
    load = c.windll.user32.LoadImageW
    load.argtypes = [c.c_void_p, c.c_wchar_p, c.c_uint, c.c_int, c.c_int, c.c_uint]
    load.restype = c.c_void_p
    send = c.windll.user32.SendMessageW
    send.argtypes = [c.c_void_p, c.c_uint, c.c_size_t, c.c_ssize_t]
    send.restype = c.c_void_p
    handles = []
    for kind, size in ((0, 16), (1, 32)):
        handle = load(None, str(icon), 1, size, size, 0x10)
        if not handle:
            raise OSError("Не удалось загрузить значок Lovox")
        handles.append(handle)
        send(hwnd, 0x0080, kind, handle)  # WM_SETICON small/big
    return handles


def release_icons(handles: list[int]):
    destroy = c.windll.user32.DestroyIcon
    destroy.argtypes = [c.c_void_p]
    for handle in handles:
        destroy(handle)
