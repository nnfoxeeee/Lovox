"""User-facing native WebView2 window. Closing it shuts down this application's runtime."""

from __future__ import annotations

import os
import tempfile
import threading

import httpx
import psutil

from .config import RESOURCE


def owned_helpers(backend: psutil.Process) -> list[psutil.Process]:
    result = []
    pending = backend.children()
    while pending:
        process = pending.pop()
        try:
            # Explicit maintenance handovers must survive the old window/backend.
            if (
                process.name().lower() in {"lovox.exe", "localvoice.updater.exe"}
                or "--move-data" in process.cmdline()
            ):
                continue
            result.append(process)
            pending.extend(process.children())
        except psutil.Error:
            pass
    return result


def shutdown_runtime(info: dict, grace_seconds: float = 8) -> None:
    owned: list[psutil.Process] = []
    backend = None
    try:
        candidate = psutil.Process(info["pid"])
        if abs(candidate.create_time() - info["created"]) < 0.01:
            backend = candidate
            owned = [backend, *owned_helpers(backend)]
    except psutil.Error:
        pass
    try:
        with httpx.Client(trust_env=False, timeout=5) as client:
            client.post(info["url"] + "/api/shutdown", headers={"Authorization": "Bearer " + info["token"]})
    except httpx.HTTPError:
        pass
    _, alive = psutil.wait_procs(owned, timeout=grace_seconds)
    if backend is not None and backend in alive:
        try:
            # Include helpers started between the first snapshot and the shutdown request.
            alive.extend(child for child in owned_helpers(backend) if child not in alive)
        except psutil.Error:
            pass
    for process in reversed(alive):
        try:
            # psutil also checks the captured PID identity before killing, protecting PID reuse.
            process.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=3)


def open_window(info: dict, session: str, handoff: str = "") -> None:
    try:
        run_window(info, session, handoff)
    finally:
        shutdown_runtime(info)


def run_window(info: dict, session: str, handoff: str) -> None:
    from .windows_identity import apply_window_identity, release_icons, set_process_identity

    set_process_identity()
    import webview
    from webview.platforms import winforms

    if winforms.renderer != "edgechromium":
        raise ValueError(
            "Для окна Lovox необходимы Microsoft Edge WebView2 Runtime и .NET Framework 4.6.2 или новее. "
            "Установите WebView2 с https://developer.microsoft.com/microsoft-edge/webview2/ и запустите Lovox снова."
        )
    address = info["url"] + "/#token=" + info["token"]
    if handoff:
        address += "&handoff=" + handoff
    # No Python JS API is exposed. All application requests retain bearer authentication.
    webview.settings["ALLOW_DOWNLOADS"] = True
    qa_port = os.environ.get("LOCALVOICE_DESKTOP_QA_PORT")
    if qa_port:
        # Explicit isolated QA only; normal launches expose no debugging endpoint.
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(qa_port)
    window = webview.create_window(
        "Lovox", address, width=1140, height=800, min_size=(640, 480), background_color="#101113"
    )
    if window is None:
        raise ValueError("Не удалось создать окно Lovox")
    stopped = threading.Event()
    icon_handles: list[int] = []

    def brand_window():
        icon_handles.extend(
            apply_window_identity(int(window.native.Handle.ToInt64()), RESOURCE / "assets/lovox.ico")
        )

    window.events.shown += brand_window
    headers = {"Authorization": "Bearer " + info["token"]}

    def monitor():
        with httpx.Client(trust_env=False, timeout=2) as client:
            while not stopped.wait(1):
                try:
                    result = client.post(info["url"] + f"/api/sessions/{session}/heartbeat", headers=headers)
                    if result.status_code != 200:
                        break
                    status = client.get(info["url"] + "/api/status", headers=headers)
                    if status.json().get("stopping"):
                        break
                except (httpx.HTTPError, ValueError):
                    break
            if not stopped.is_set():
                window.destroy()

    try:
        # Explicit renderer: never fall back to the obsolete Internet Explorer control.
        # The active WebView profile must not lock the user's movable data/cache folders.
        with tempfile.TemporaryDirectory(prefix="Lovox-WebView-", ignore_cleanup_errors=True) as profile:
            webview.start(
                monitor,
                gui="edgechromium",
                debug=False,
                private_mode=True,
                storage_path=profile,
                icon=str(RESOURCE / "assets/lovox.ico"),
            )
    finally:
        stopped.set()
        release_icons(icon_handles)
