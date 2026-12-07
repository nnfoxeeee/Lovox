"""Compare a live window's rendered icons and taskbar properties with the Lovox asset."""

import ctypes as c
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.windows_identity import APP_ID, window_properties


class BitmapHeader(c.Structure):
    _fields_ = [
        ("size", c.c_uint32),
        ("width", c.c_int32),
        ("height", c.c_int32),
        ("planes", c.c_uint16),
        ("bits", c.c_uint16),
        ("compression", c.c_uint32),
        ("image_size", c.c_uint32),
        ("xppm", c.c_int32),
        ("yppm", c.c_int32),
        ("used", c.c_uint32),
        ("important", c.c_uint32),
    ]


def icon_pixels(handle: int, size: int) -> bytes:
    gdi, user = c.windll.gdi32, c.windll.user32
    gdi.CreateCompatibleDC.argtypes = [c.c_void_p]
    gdi.CreateCompatibleDC.restype = c.c_void_p
    gdi.CreateDIBSection.argtypes = [
        c.c_void_p,
        c.POINTER(BitmapHeader),
        c.c_uint,
        c.POINTER(c.c_void_p),
        c.c_void_p,
        c.c_uint,
    ]
    gdi.CreateDIBSection.restype = c.c_void_p
    gdi.SelectObject.argtypes = [c.c_void_p, c.c_void_p]
    gdi.SelectObject.restype = c.c_void_p
    gdi.DeleteObject.argtypes = [c.c_void_p]
    gdi.DeleteDC.argtypes = [c.c_void_p]
    user.DrawIconEx.argtypes = [
        c.c_void_p,
        c.c_int,
        c.c_int,
        c.c_void_p,
        c.c_int,
        c.c_int,
        c.c_uint,
        c.c_void_p,
        c.c_uint,
    ]
    dc = gdi.CreateCompatibleDC(None)
    data = c.c_void_p()
    header = BitmapHeader(size=c.sizeof(BitmapHeader), width=size, height=-size, planes=1, bits=32)
    bitmap = gdi.CreateDIBSection(dc, c.byref(header), 0, c.byref(data), None, 0)
    assert dc and bitmap and data.value
    previous = gdi.SelectObject(dc, bitmap)
    try:
        c.memset(data, 0, size * size * 4)
        assert user.DrawIconEx(dc, 0, 0, handle, size, size, 0, None, 3)
        return c.string_at(data, size * size * 4)
    finally:
        gdi.SelectObject(dc, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)


def assert_lovox_window(hwnd: int, icon: Path) -> None:
    props = window_properties(hwnd)
    assert props["app_id"] == APP_ID, props
    assert props["display_name"] == "Lovox", props
    assert props["icon_resource"].lower().endswith("lovox.ico,0"), props
    assert props["relaunch_command"] and "--handoff" not in props["relaunch_command"], props
    load = c.windll.user32.LoadImageW
    load.argtypes = [c.c_void_p, c.c_wchar_p, c.c_uint, c.c_int, c.c_int, c.c_uint]
    load.restype = c.c_void_p
    get = c.windll.user32.SendMessageW
    get.argtypes = [c.c_void_p, c.c_uint, c.c_size_t, c.c_ssize_t]
    get.restype = c.c_void_p
    destroy = c.windll.user32.DestroyIcon
    destroy.argtypes = [c.c_void_p]
    for kind, size in ((0, 16), (1, 32)):
        expected = load(None, str(icon.resolve()), 1, size, size, 0x10)
        try:
            actual = get(hwnd, 0x007F, kind, 0)
            assert actual and expected
            assert icon_pixels(actual, size) == icon_pixels(expected, size), (
                f"{size}px window icon differs from Lovox"
            )
        finally:
            if expected:
                destroy(expected)
