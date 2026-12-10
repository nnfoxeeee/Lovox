from backend.app import bundles
from backend.app.storage import Storage


def test_old_settings_migrate_without_changing_user_voice_or_history(tmp_path):
    store = Storage(tmp_path / "settings.db")
    store.put("voices", "mine", {"id": "mine", "name": "Мой голос", "reference_text": "Моя запись"})
    store.put("history", "old", {"voice": "Ava", "file": "keep.wav"})
    store.put("settings", "main", {"clone_engine": "moss", "language": "en", "default_voice": "mine"})
    assert store.settings().clone_engine == "cosyvoice3"
    assert store.settings().language == "ru"
    assert store.settings().default_voice == "mine"
    assert store.get("history", "old") == {"voice": "Ava", "file": "keep.wav"}
    store.put("settings", "main", {"clone_engine": "qwen3-tts-0.6b", "default_voice": "Saki"})
    assert store.settings().default_voice == "tiny-ru-F"
    store.close()


def test_cosyvoice_voices_route_to_real_bundle(client, monkeypatch):
    monkeypatch.setattr(bundles, "installed", lambda key: True)
    for voice in ("cosyvoice3-F", "cosyvoice3-M"):
        response = client.post("/api/jobs", json={"text": "Новый текст", "voice": voice, "start": False})
        assert response.status_code == 200
        job = response.json()
        assert job["engine"] == job["model"] == "cosyvoice3"
        assert "FunAudioLLM/Fun-CosyVoice3-0.5B-2512" in job["model_revisions"]
