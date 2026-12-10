import time

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.schemas import Settings
from backend.app.storage import Storage
from backend.app.text import normalize


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path))
    app = create_app("test-token", Storage(tmp_path / "test.db"))
    with TestClient(
        app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer test-token"}
    ) as value:
        yield value


def test_authentication_and_origin(client):
    assert client.get("/api/status", headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/status", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/status", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/status").status_code == 200


def test_sessions_and_lazy_model(client):
    runtime = client.app.state.runtime
    key = client.post("/api/sessions").json()["id"]
    assert client.post(f"/api/sessions/{key}/heartbeat").status_code == 200
    assert runtime.process is None
    assert client.delete(f"/api/sessions/{key}").status_code == 200
    assert client.post(f"/api/sessions/{key}/heartbeat").status_code == 410
    runtime.idle_since = time.monotonic() - 4
    assert runtime.tick()


def test_settings_are_validated(client):
    assert client.put("/api/settings", json={"threads": 0}).status_code == 422
    settings = client.get("/api/settings").json()
    settings["threads"] = 3
    assert client.put("/api/settings", json=settings).status_code == 200
    assert client.get("/api/settings").json()["threads"] == 3


def test_playback_mode_persists_without_interrupting_generation(client, monkeypatch):
    runtime = client.app.state.runtime
    old = client.post("/api/jobs", json={"text": "First", "start": False}).json()
    runtime.active = old["id"]
    stop_worker = runtime.stop_worker
    monkeypatch.setattr(runtime, "stop_worker", lambda: pytest.fail("must keep synthesis running"))
    before = client.get("/api/settings").json()
    assert before["playback_mode"] == "streaming"
    assert client.put("/api/settings/playback-mode", json={"mode": "after_generation"}).status_code == 200
    after = client.get("/api/settings").json()
    assert after == {**before, "playback_mode": "after_generation"}
    assert runtime.storage.settings().playback_mode == "after_generation"
    assert client.get(f"/api/jobs/{old['id']}").json()["parameters"]["playback_mode"] == "streaming"
    new = client.post("/api/jobs", json={"text": "Next", "start": False}).json()
    assert new["parameters"]["playback_mode"] == "after_generation"
    assert client.put("/api/settings/playback-mode", json={"mode": "invalid"}).status_code == 422
    assert (
        client.put(
            "/api/settings/playback-mode", json={"mode": "streaming"}, headers={"Authorization": ""}
        ).status_code
        == 401
    )
    runtime.active = None
    monkeypatch.setattr(runtime, "stop_worker", stop_worker)


def test_speech_rate_snapshots_and_does_not_interrupt_active_audio(client, monkeypatch):
    runtime = client.app.state.runtime
    old = client.post("/api/jobs", json={"text": "First", "start": False}).json()
    original = client.get("/api/settings").json()
    runtime.active = old["id"]
    stop_worker = runtime.stop_worker
    monkeypatch.setattr(runtime, "stop_worker", lambda: pytest.fail("must keep active synthesis"))
    assert client.put("/api/settings/speech-rate", json={"rate": 1.5}).status_code == 200
    assert client.get("/api/settings").json() == {**original, "speech_rate": 1.5}
    assert runtime.storage.settings().speech_rate == 1.5
    new = client.post("/api/jobs", json={"text": "Next", "start": False}).json()
    assert new["parameters"]["speech_rate"] == 1.5
    assert client.get(f"/api/jobs/{old['id']}").json()["parameters"]["speech_rate"] == 1
    for rate in (0, 0.49, 2.01, "bad"):
        assert client.put("/api/settings/speech-rate", json={"rate": rate}).status_code == 422
    assert (
        client.put("/api/settings/speech-rate", json={"rate": 2}, headers={"Authorization": ""}).status_code
        == 401
    )
    runtime.active = None
    monkeypatch.setattr(runtime, "stop_worker", stop_worker)


def test_queue_order_cancel_and_reload(client):
    a = client.post("/api/jobs", json={"text": "Первый текст.", "start": False}).json()
    b = client.post("/api/jobs", json={"text": "Второй текст.", "start": False}).json()
    assert client.app.state.runtime.process is None
    assert client.put("/api/queue/order", json=[b["id"], a["id"]]).status_code == 200
    assert client.get("/api/jobs").json()[0]["id"] == b["id"]
    assert client.put("/api/queue/order", json=[b["id"], b["id"]]).status_code == 400
    client.post(f"/api/jobs/{a['id']}/cancel")
    assert client.get(f"/api/jobs/{a['id']}").json()["state"] == "cancelled"


def test_history_disabled_does_not_persist_text(client):
    settings = client.get("/api/settings").json()
    settings["history"] = False
    client.put("/api/settings", json=settings)
    job = client.post("/api/jobs", json={"text": "Секретный текст", "start": False}).json()
    assert client.app.state.runtime.storage.get("queue", job["id"]) is None


def test_handoff_one_time(client):
    key = client.post("/api/handoff", json={"text": "Переданный текст"}).json()["id"]
    assert client.get("/api/handoff/" + key).json()["text"] == "Переданный текст"
    assert client.get("/api/handoff/" + key).status_code == 404


def test_missing_model_reports_error(client):
    assert client.get("/api/models").json()["installed"] is False
    assert client.post("/api/models/verify").status_code == 400


def test_retired_builtin_manifest_cannot_reintroduce_foreign_voices(client, monkeypatch):
    import json

    from backend.app.config import data_dir

    folder = data_dir("models") / "MOSS-TTS-Nano-100M-ONNX"
    folder.mkdir()
    (folder / "browser_poc_manifest.json").write_text(
        json.dumps({"builtin_voices": [{"voice": "你好 · Голос"}]}, ensure_ascii=False), encoding="utf-8"
    )
    assert client.get("/api/voices").json() == []
    from backend.app import bundles

    monkeypatch.setattr(bundles, "installed", lambda key: key == "cosyvoice3")
    assert [v["name"] for v in client.get("/api/voices").json()] == [
        "CosyVoice · женский",
        "CosyVoice · мужской",
    ]
    assert (
        client.post("/api/jobs", json={"text": "Привет", "voice": "Ava", "start": False}).status_code == 400
    )
    assert client.post("/api/model-bundles/qwen3-tts-0.6b/download").status_code == 400


def test_multiple_session_expiry(client):
    runtime = client.app.state.runtime
    a, b = runtime.session(), runtime.session()
    runtime.release(a)
    runtime.idle_since = time.monotonic() - 10
    assert not runtime.tick()
    runtime.sessions[b] = time.monotonic() - 1
    runtime.tick()
    runtime.idle_since = time.monotonic() - 4
    assert runtime.tick()


def test_voice_consent_and_invalid_audio(client):
    assert (
        client.post(
            "/api/voices",
            data={"name": "Тест", "consent": "false"},
            files={"file": ("bad.wav", b"bad audio", "audio/wav")},
        ).status_code
        == 400
    )


def test_unknown_paths(client):
    assert client.get("/api/audio/invalid/full.wav").status_code == 400
    assert client.get("/api/jobs/does-not-exist").status_code == 404


def test_normalization():
    text = normalize("Привет! 25% https://example.com `code`", Settings())
    assert "двадцать пять" in text and "процентов" in text
    assert "example" not in text and "code" not in text
    assert normalize("API", Settings(dictionary={"API": "эй пи ай"})) == "эй пи ай"
