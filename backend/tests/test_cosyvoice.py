import io
import zipfile

import pytest

from backend.app import bundles
from backend.app.engines.alternative import cosy_pieces
from backend.app.engines.cosyvoice import runtime_folder


def test_cosyvoice_coalesces_short_sentences_without_losing_words():
    text = "Привет! Это проверка. Сегодня прекрасная погода."
    assert cosy_pieces(text) == [text]
    longer = text + " " + "Длинная фраза " * 60
    result = cosy_pieces(longer)
    assert " ".join(result).split() == longer.split()
    assert all(len(part) <= 200 for part in result)


def test_clone_engine_is_saved_and_snapshotted_without_affecting_fixed_voice(client, monkeypatch):
    monkeypatch.setattr(bundles, "installed", lambda key: True)
    storage = client.app.state.runtime.storage
    storage.put("voices", "mine", {"id": "mine", "name": "Мой голос", "reference_text": "Моя запись"})
    settings = client.get("/api/settings").json()
    assert settings["clone_engine"] == "cosyvoice3"
    result = client.post("/api/jobs", json={"text": "Привет", "voice": "mine", "start": False})
    assert result.status_code == 200
    job = result.json()
    assert job["engine"] == job["parameters"]["clone_engine"] == "cosyvoice3"
    settings["clone_engine"] = "f5-ru"
    assert client.put("/api/settings", json=settings).status_code == 422
    assert storage.settings().clone_engine == "cosyvoice3"
    assert client.app.state.runtime.jobs[job["id"]]["engine"] == "cosyvoice3"
    result = client.post("/api/jobs", json={"text": "Привет", "voice": "cosyvoice3-M", "start": False})
    assert result.json()["engine"] == "cosyvoice3"


def test_retired_kokoro_cannot_be_queued_and_history_is_preserved(client):
    storage = client.app.state.runtime.storage
    storage.put("history", "old", {"voice": "kokoro-ru-masha", "file": "keep.wav"})
    storage.put("settings", "main", {"default_voice": "kokoro-ru-masha"})
    assert client.get("/api/settings").json()["default_voice"] == "tiny-ru-F"
    assert client.post("/api/jobs", json={"text": "Привет", "voice": "kokoro-ru-masha"}).status_code == 400
    assert storage.get("history", "old") == {"voice": "kokoro-ru-masha", "file": "keep.wav"}


def test_retired_f5_settings_and_waiting_job_do_not_break_runtime(client):
    runtime = client.app.state.runtime
    runtime.storage.put("settings", "main", {"clone_engine": "f5-ru", "default_voice": "mine"})
    runtime.storage.put("voices", "mine", {"id": "mine", "name": "Мой голос", "reference_text": "Моя запись"})
    assert runtime.storage.settings().clone_engine == "cosyvoice3"
    assert runtime.storage.settings().default_voice == "mine"
    assert client.post("/api/model-bundles/f5-ru/download").status_code == 400
    from backend.app.schemas import Synthesis

    job = runtime.add(Synthesis(text="Привет", voice="mine", start=False))
    job.update(engine="f5-ru", run=True, parameters={"clone_engine": "f5-ru"})
    runtime.session()
    assert not runtime.tick()
    assert job["state"] == "error"
    assert runtime.process is None


def test_optional_runtime_rejects_archive_path_escape(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(
        bundles, "manifest", lambda key: {"files": [{"path": "runtime.zip", "sha256": "a" * 64}]}
    )
    with zipfile.ZipFile(tmp_path / "runtime.zip", "w") as archive:
        archive.writestr("../../escape.exe", b"bad")
    with pytest.raises(ValueError, match="путь"):
        runtime_folder(tmp_path)
    assert not (tmp_path / "home/escape.exe").exists()


def test_large_bundle_uses_bounded_ranges_and_checks_whole_digest(tmp_path, monkeypatch):
    import hashlib

    payload = b"a" * (16 * 1024 * 1024 + 13)
    entry = {
        "files": [
            {
                "path": "runtime.zip",
                "size": len(payload),
                "url": "https://example.test/runtime.zip",
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        ]
    }
    monkeypatch.setattr(bundles, "manifest", lambda key: entry)
    monkeypatch.setattr(bundles, "root", lambda key: tmp_path)
    requested = []

    class Response(io.BytesIO):
        status = 206

    def retrieve(request, **kwargs):
        start, end = map(int, request.get_header("Range").removeprefix("bytes=").split("-"))
        requested.append((start, end))
        response = Response(payload[start : end + 1])
        response.headers = {"Content-Range": f"bytes {start}-{end}/{len(payload)}"}
        return response

    monkeypatch.setattr(bundles.urllib.request, "urlopen", retrieve)
    bundles.download("cosyvoice3", lambda value: None)
    assert requested == [(0, 16 * 1024 * 1024 - 1), (16 * 1024 * 1024, len(payload) - 1)]
    assert (tmp_path / "runtime.zip").read_bytes() == payload
