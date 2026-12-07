import errno
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend.app import location
from backend.app.chats import Chats
from backend.app.config import home
from backend.app.launcher import ensure_backend
from backend.app.storage import Storage


@pytest.fixture
def layout(tmp_path, monkeypatch):
    source, target, program = tmp_path / "source", tmp_path / "Русские данные", tmp_path / "program"
    source.mkdir()
    program.mkdir()
    (program / "Lovox.exe").write_bytes(b"program stays here")
    monkeypatch.delenv("LOCALVOICE_HOME", raising=False)
    monkeypatch.setenv("LOCALVOICE_CONFIG", str(tmp_path / "launcher.json"))
    location.write_configuration({"data_home": str(source)})
    store = Storage()
    chats = Chats(store)
    chat = chats.create("Личная история")
    chats.add_message(chat["id"], "Сохранить эту запись", "Ava")
    store.put("voices", "personal", {"id": "personal", "name": "Мой голос"})
    store.close()
    (source / "voices").mkdir()
    (source / "voices/sample.wav").write_bytes(b"voice fixture")
    (source / "models").mkdir()
    (source / "models/keep.bin").write_bytes(b"model fixture")
    yield source, target, program, chat["id"]


def assert_preserved(target, program, chat_id):
    assert home().resolve() == target.resolve()
    assert (target / "voices/sample.wav").read_bytes() == b"voice fixture"
    assert (target / "models/keep.bin").read_bytes() == b"model fixture"
    assert (program / "Lovox.exe").read_bytes() == b"program stays here"
    store = Storage()
    assert Chats(store).messages(chat_id)["items"][0]["text"] == "Сохранить эту запись"
    assert store.get("voices", "personal")["name"] == "Мой голос"
    store.close()


def test_atomic_relocation_preserves_database_and_programs(layout):
    source, target, program, chat_id = layout
    location.stage_move(source, target, program)
    assert home().resolve() == source.resolve()
    assert location.pending_move()
    with pytest.raises(ValueError, match="перенос"):
        ensure_backend()
    assert location.complete_move() == target.resolve()
    assert not location.pending_move()
    assert_preserved(target, program, chat_id)
    assert not (source / "data").exists() and not (source / "voices").exists()


@pytest.mark.parametrize("bad", ["relative", "inside-source", "ancestor", "inside-program", "nonempty"])
def test_destination_validation_never_overwrites(layout, bad):
    source, target, program, _ = layout
    paths = {
        "relative": Path("relative"),
        "inside-source": source / "nested",
        "ancestor": source.parent,
        "inside-program": program / "nested",
        "nonempty": target,
    }
    if bad == "nonempty":
        target.mkdir()
        (target / "existing.txt").write_text("leave this", encoding="utf-8")
    with pytest.raises(ValueError):
        location.stage_move(source, paths[bad], program)
    assert not location.pending_move()
    assert (source / "voices/sample.wav").is_file()
    if bad == "nonempty":
        assert (target / "existing.txt").read_text(encoding="utf-8") == "leave this"


def force_cross_volume(monkeypatch, source):
    replace = os.replace

    def cross_volume(origin, destination):
        if Path(origin).parent == source and Path(origin).is_dir():
            raise OSError(errno.EXDEV, "different drives")
        return replace(origin, destination)

    monkeypatch.setattr(os, "replace", cross_volume)


def test_cross_volume_hash_verification_and_resume(layout, monkeypatch):
    source, target, program, chat_id = layout
    location.stage_move(source, target, program)
    force_cross_volume(monkeypatch, source)
    copy = shutil.copytree

    def corrupt(origin, destination, *args, **kwargs):
        result = copy(origin, destination, *args, **kwargs)
        if Path(origin).name == "voices":
            (Path(destination) / "sample.wav").write_bytes(b"damaged copy")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "copytree", corrupt)
        with pytest.raises(ValueError, match="Проверка"):
            location.complete_move()
    assert (source / "voices/sample.wav").read_bytes() == b"voice fixture"
    assert location.pending_move()
    location.complete_move()
    assert_preserved(target, program, chat_id)
    assert not (source / "voices").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file handles")
def test_locked_source_is_recoverable_after_verified_copy(layout, monkeypatch):
    source, target, program, chat_id = layout
    location.stage_move(source, target, program)
    force_cross_volume(monkeypatch, source)
    with (source / "voices/sample.wav").open("rb"):
        with pytest.raises(PermissionError):
            location.complete_move()
        plan = location.configuration()["migration"]
        assert plan["folders"]["voices"] == "copied"
        assert (target / "voices/sample.wav").read_bytes() == b"voice fixture"
    location.complete_move()
    assert_preserved(target, program, chat_id)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions")
def test_junction_is_not_followed_or_deleted(layout, tmp_path):
    source, target, program, _ = layout
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "keep.txt"
    marker.write_text("outside", encoding="utf-8")
    junction = source / "voices/link"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)], check=True, capture_output=True
    )
    try:
        with pytest.raises(ValueError, match="junction"):
            location.stage_move(source, target, program)
        assert marker.read_text(encoding="utf-8") == "outside"
    finally:
        junction.rmdir()


def test_explicit_environment_override_is_preserved(layout, monkeypatch):
    source, target, program, _ = layout
    monkeypatch.setenv("LOCALVOICE_HOME", str(source))
    with pytest.raises(ValueError, match="LOCALVOICE_HOME"):
        location.stage_move(source, target, program)
    assert not location.pending_move()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows folder dialog ABI")
def test_native_dialog_cancellation_and_com_cleanup(monkeypatch):
    import ctypes
    from types import SimpleNamespace

    calls = []

    def browse(info):
        calls.append("browse")
        return 0

    def get_path(*args):
        return False

    def free(*args):
        calls.append("free")

    windll = SimpleNamespace(
        shell32=SimpleNamespace(SHBrowseForFolderW=browse, SHGetPathFromIDListW=get_path),
        ole32=SimpleNamespace(
            CoInitializeEx=lambda *args: 0, CoUninitialize=lambda: calls.append("uninit"), CoTaskMemFree=free
        ),
    )
    monkeypatch.setattr(ctypes, "windll", windll)
    assert location.choose_directory() is None
    assert calls == ["browse", "uninit"]


def test_authenticated_api_stages_before_shutdown_and_reopens_data(layout, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app import chat_api
    from backend.app.main import create_app

    source, target, program, chat_id = layout
    spawned = []
    monkeypatch.setattr(chat_api.subprocess, "Popen", lambda command, **kwargs: spawned.append(command))
    app = create_app("location-token")
    with TestClient(
        app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer location-token"}
    ) as client:
        status = client.get("/api/v1/storage/status").json()
        assert status["data_path"] == str(source) and not status["source_override"]
        assert (
            client.post(
                "/api/v1/storage/move", json={"path": str(target)}, headers={"Authorization": ""}
            ).status_code
            == 401
        )
        assert client.post("/api/v1/storage/move", json={"path": str(target)}).json()["restart"]
        assert app.state.runtime.stopping
        assert "--move-data" in spawned[0] and str(target) in spawned[0]
        assert (source / "data").is_dir() and target.is_dir() and not list(target.iterdir())
    location.complete_move()
    assert_preserved(target, program, chat_id)


def test_failed_helper_launch_keeps_current_data_usable(layout, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app import chat_api
    from backend.app.main import create_app

    source, target, _, _ = layout

    def fail(*args, **kwargs):
        raise OSError("helper could not launch")

    monkeypatch.setattr(chat_api.subprocess, "Popen", fail)
    app = create_app("location-token")
    with TestClient(
        app,
        base_url="http://127.0.0.1",
        headers={"Authorization": "Bearer location-token"},
        raise_server_exceptions=False,
    ) as client:
        assert client.post("/api/v1/storage/move", json={"path": str(target)}).status_code == 500
        assert not location.pending_move() and not app.state.runtime.stopping
        assert home().resolve() == source.resolve()
        assert client.get("/api/v1/chats").status_code == 200
