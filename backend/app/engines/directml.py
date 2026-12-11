"""DirectML runtime isolation and DXGI adapter indices (Windows x64)."""

from __future__ import annotations

import ctypes as c
import json
import os
import sys
import uuid
from pathlib import Path

import numpy as np

from ..config import data_dir

_dll_handles: list = []


def load(folder: Path):
    sys.path.insert(0, str(folder))
    _dll_handles.append(os.add_dll_directory(str(folder / "onnxruntime/capi")))
    import onnxruntime as ort

    ort.disable_telemetry_events()
    if not Path(ort.__file__).resolve().is_relative_to(folder.resolve()):
        raise ValueError("Не удалось загрузить отдельный компонент DirectML")
    if "DmlExecutionProvider" not in ort.get_available_providers():
        raise ValueError("Компонент ONNX не поддерживает DirectML; восстановите его файлы")
    return ort


class AdapterDescription(c.Structure):
    _fields_ = [
        ("description", c.c_wchar * 128),
        ("vendor", c.c_uint),
        ("device", c.c_uint),
        ("subsystem", c.c_uint),
        ("revision", c.c_uint),
        ("dedicated", c.c_size_t),
        ("dedicated_system", c.c_size_t),
        ("shared", c.c_size_t),
        ("luid", c.c_int64),
        ("flags", c.c_uint),
    ]


def adapters() -> list[dict]:
    factory = c.c_void_p()
    iid = c.create_string_buffer(uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    create = c.WinDLL("dxgi.dll").CreateDXGIFactory1
    create.argtypes, create.restype = [c.c_void_p, c.POINTER(c.c_void_p)], c.c_long
    if create(iid, c.byref(factory)):
        raise ValueError("Не удалось получить устройства DirectX; обновите драйвер видеокарты")

    def method(handle, index, result, *args):
        table = c.cast(handle, c.POINTER(c.POINTER(c.c_void_p))).contents
        return c.WINFUNCTYPE(result, c.c_void_p, *args)(table[index])

    rows = []
    try:
        for index in range(32):
            adapter = c.c_void_p()
            status = method(factory, 12, c.c_long, c.c_uint, c.POINTER(c.c_void_p))(
                factory, index, c.byref(adapter)
            )
            if status & 0xFFFFFFFF == 0x887A0002:
                break
            if status:
                raise ValueError("Не удалось прочитать список видеокарт DirectX")
            try:
                info = AdapterDescription()
                if method(adapter, 10, c.c_long, c.POINTER(AdapterDescription))(adapter, c.byref(info)):
                    raise ValueError("Не удалось прочитать сведения о видеокарте")
                if not info.flags & 2:  # Skip the Microsoft software rasterizer.
                    rows.append(
                        {
                            "device": index,
                            "name": info.description,
                            "memory": info.dedicated,
                            "shared_memory": info.shared,
                        }
                    )
            finally:
                method(adapter, 2, c.c_ulong)(adapter)
    finally:
        method(factory, 2, c.c_ulong)(factory)
    return rows


def _wire(field: int, value: int | bytes) -> bytes:
    def varint(number):
        result = bytearray()
        while number > 127:
            result.append((number & 127) | 128)
            number >>= 7
        return bytes(result) + bytes([number])

    if isinstance(value, int):
        return varint(field << 3) + varint(value)
    return varint((field << 3) | 2) + varint(len(value)) + value


def verify_device(ort, device: int) -> None:
    """Run a real MatMul and require a profiled DirectML kernel, not just a listed provider."""
    w = _wire
    shape = w(1, w(1, 64)) * 2
    tensor_type = w(1, w(1, 1) + w(2, shape))
    node = w(1, b"X") + w(1, b"W") + w(2, b"Y") + w(4, b"MatMul")
    weights = w(1, 64) * 2 + w(2, 1) + w(8, b"W") + w(9, np.eye(64, dtype="<f4").tobytes())
    graph = w(1, node) + w(2, b"LovoxGpuProbe") + w(5, weights)
    graph += w(11, w(1, b"X") + w(2, tensor_type)) + w(12, w(1, b"Y") + w(2, tensor_type))
    model = w(1, 8) + w(2, b"Lovox") + w(7, graph) + w(8, w(2, 13))
    options = session_options(ort, 1)
    profile(options)
    session = ort.InferenceSession(
        model, options, providers=[("DmlExecutionProvider", {"device_id": device})]
    )
    session.disable_fallback()
    try:
        expected = np.arange(4096, dtype=np.float32).reshape(64, 64) / 4096
        result = session.run(None, {"X": expected})[0]
        if not np.allclose(result, expected, atol=1e-4):
            raise ValueError("Проверка вычислений GPU не прошла")
    finally:
        verify_session(session)


def profile(options) -> None:
    options.enable_profiling = True
    options.profile_file_prefix = str(data_dir("cache") / ("gpu-check-" + uuid.uuid4().hex))


def verify_session(session) -> None:
    path = Path(session.end_profiling())
    try:
        events = json.loads(path.read_text(encoding="utf-8"))
        if not any(item.get("args", {}).get("provider") == "DmlExecutionProvider" for item in events):
            raise ValueError(
                "DirectML не выполнил вычисления модели на GPU; CPU автоматически не используется"
            )
    finally:
        path.unlink(missing_ok=True)


def session_options(ort, threads: int):
    options = ort.SessionOptions()
    options.enable_mem_pattern = False
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return options


def devices(folder: Path) -> list[dict]:
    ort = load(folder)
    rows = []
    for row in adapters():
        try:
            verify_device(ort, row["device"])
            rows.append(row)
        except Exception as exc:
            row["error"] = str(exc)
            rows.append(row)
    return rows
