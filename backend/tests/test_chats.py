import io
import shutil
import sys
import uuid
import zipfile

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from backend.app.chats import Chats, chat_dir, generation_dir
from backend.app.lifecycle import Runtime
from backend.app.main import create_app
from backend.app.schemas import Synthesis
from backend.app.storage import Storage


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path))
    app = create_app("chat-token", Storage(tmp_path / "test.db"))
    with TestClient(
        app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer chat-token"}
    ) as value:
        yield value


def create(client, text="Текст для сохранения"):
    result = client.post("/api/v1/chats", json={"text": text, "generate": False})
    assert result.status_code == 200, result.text
    return result.json()


def ready(runtime, message):
    job = runtime.add(
        Synthesis(
            text=message["text"],
            voice="kokoro-ru-masha",
            start=False,
            chat_id=message["chat_id"],
            message_id=message["id"],
        )
    )
    folder = runtime.folder(job)
    folder.mkdir(parents=True, exist_ok=True)
    sf.write(folder / "full.wav", np.sin(np.arange(2400) * 0.1).astype("float32") * 0.2, 24000)
    (folder / "0.wav").write_bytes((folder / "full.wav").read_bytes())
    job.update(state="completed", duration=0.1, progress=1)
    runtime.save(job)
    return job, folder


def test_chat_messages_variants_pagination_search(client):
    assert client.get("/api/v1/chats").json() == []
    first = create(client)
    chat_id = first["chat"]["id"]
    assert first["chat"]["title"] == "Текст для сохранения"
    for n in range(35):
        client.post(f"/api/v1/chats/{chat_id}/messages", json={"text": f"Сообщение {n}", "generate": False})
    # Windows wall-clock resolution can give rapid messages identical timestamps.
    with client.app.state.runtime.storage.db:
        client.app.state.runtime.storage.db.execute(
            "UPDATE messages SET created=1000 WHERE chat_id=?", (chat_id,)
        )
    rows = client.get(f"/api/v1/chats/{chat_id}/messages?limit=30").json()
    assert rows["total"] == 36 and len(rows["items"]) == 30
    assert rows["items"][-1]["text"] == "Сообщение 34"
    assert len(client.get(f"/api/v1/chats/{chat_id}/messages?limit=30&offset=30").json()["items"]) == 6
    assert len(client.get("/api/v1/chats?search=Сообщение%2034").json()) == 1
    assert client.get("/api/v1/chats?search=%25").json() == []
    runtime = client.app.state.runtime
    a, _ = ready(runtime, first["message"])
    b, _ = ready(runtime, first["message"])
    message = client.patch(
        f"/api/v1/messages/{first['message']['id']}", json={"text": "Исправление", "generate": False}
    ).json()
    assert len(message["generations"]) == 2
    assert {g["text"] for g in message["generations"]} == {"Текст для сохранения"}
    assert runtime.process is None
    assert client.get(f"/api/v1/audio/{a['id']}").content[:4] == b"RIFF"
    assert client.get(f"/api/v1/audio/{b['id']}/waveform").json()["peaks"]
    assert runtime.process is None
    changed = client.patch(f"/api/v1/chats/{chat_id}", json={"title": "Название", "pinned": True}).json()
    assert changed["title"] == "Название" and changed["pinned"]


def test_full_delete_preserves_other_chat_voices_models(client, monkeypatch, tmp_path):
    runtime = client.app.state.runtime
    one, two = create(client), create(client, "Другой чат")
    job, folder = ready(runtime, one["message"])
    _, other = ready(runtime, two["message"])
    (chat_dir(one["chat"]["id"]) / "attachments").mkdir()
    runtime.storage.put("voices", "user", {"id": "user", "name": "Мой голос"})
    real_rmtree = shutil.rmtree
    monkeypatch.setattr(shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked")))
    result = client.delete(f"/api/v1/chats/{one['chat']['id']}").json()
    assert result["pending"] and folder.exists()
    assert client.get(f"/api/v1/chats/{one['chat']['id']}").status_code == 404
    assert client.get(f"/api/v1/audio/{job['id']}").status_code == 404
    monkeypatch.setattr(shutil, "rmtree", real_rmtree)
    assert runtime.chats.recover_deletions() == 0
    assert not chat_dir(one["chat"]["id"]).exists()
    assert other.exists() and runtime.storage.get("voices", "user")["name"] == "Мой голос"
    assert not runtime.storage.db.execute("SELECT 1 FROM generations WHERE id=?", (job["id"],)).fetchone()
    assert not list(tmp_path.glob("*.pre-chats"))


def test_generation_delete_locked_hidden_and_restart_recovery(client, monkeypatch):
    runtime = client.app.state.runtime
    first = create(client)
    a, folder_a = ready(runtime, first["message"])
    _, folder_b = ready(runtime, first["message"])
    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked")))
        assert client.delete(f"/api/v1/audio/{a['id']}").json()["pending"]
        assert len(runtime.chats.message(first["message"]["id"])["generations"]) == 1
    restored = Chats(runtime.storage)
    assert restored.recover_deletions() == 0
    assert not folder_a.exists() and folder_b.exists()
    assert client.delete(f"/api/v1/messages/{first['message']['id']}").json()["deleted"]
    assert not folder_b.exists()


def test_migration_restart_and_legacy_audio(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path))
    store = Storage(tmp_path / "legacy.db")
    key = uuid.uuid4().hex
    folder = tmp_path / "audio" / key
    folder.mkdir(parents=True)
    (folder / "full.wav").write_bytes(b"original audio")
    store.put(
        "history",
        key,
        {
            "id": key,
            "text": "Старая запись",
            "voice": "Ava",
            "state": "ready",
            "chunks": [],
            "created": 1234567890,
        },
    )
    chats = Chats(store)
    chat = chats.list()[0]
    assert chat["title"] == "Предыдущие озвучивания"
    assert chat["created"] == 1234567890
    assert chats.messages(chat["id"])["items"][0]["created"] == 1234567890
    target = generation_dir(chat["id"], key)
    assert (target / "full.wav").read_bytes() == b"original audio"
    assert not folder.exists()
    chats = Chats(store)
    assert len(chats.messages(chat["id"])["items"]) == 1
    assert not store.list("history")
    store.close()


def test_backend_restart_restores_stored_audio_without_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path))
    path = tmp_path / "restart.db"
    runtime = Runtime(Storage(path))
    chat = runtime.chats.create("Сохранённый чат")
    message = runtime.chats.add_message(chat["id"], "Речь", "Ava")
    job, folder = ready(runtime, message)
    original = (folder / "full.wav").read_bytes()
    runtime.close()
    runtime = Runtime(Storage(path))
    assert runtime.process is None
    assert runtime.chats.messages(chat["id"])["items"][0]["text"] == "Речь"
    assert (runtime.folder(runtime.job(job["id"])) / "full.wav").read_bytes() == original
    runtime.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file-handle semantics")
def test_real_windows_locked_audio_delete_journal(client):
    first = create(client)
    runtime = client.app.state.runtime
    _, folder = ready(runtime, first["message"])
    with (folder / "full.wav").open("rb"):
        response = client.delete(f"/api/v1/chats/{first['chat']['id']}").json()
        assert response["pending"] and folder.exists()
    assert runtime.chats.recover_deletions() == 0
    assert not folder.exists()


def test_transfer_draft_no_empty_chat_save_without_regeneration(client):
    runtime = client.app.state.runtime
    transfer = client.post("/api/v1/extension/transfer", json={"text": "С сайта"}).json()
    assert client.get("/api/handoff/" + transfer["id"]).json()["text"] == "С сайта"
    assert client.get("/api/handoff/" + transfer["id"]).status_code == 404
    assert runtime.chats.list() == []
    job = runtime.add(Synthesis(text="Быстрая речь", start=False, temporary=True))
    source = runtime.folder(job)
    source.mkdir(parents=True)
    (source / "full.wav").write_bytes(b"same audio")
    job.update(state="completed", duration=1)
    result = client.post("/api/v1/extension/save-to-chat", json={"job_id": job["id"]}).json()
    assert result.get("chat_id"), result
    assert not source.exists()
    assert (runtime.folder(job) / "full.wav").read_bytes() == b"same audio"
    assert runtime.process is None and len(runtime.jobs) == 1
    assert client.get(f"/api/jobs/{job['id']}").status_code == 200


def test_import_text_and_docx_limits(client):
    assert (
        client.post("/api/v1/import-text", files={"file": ("a.md", "Русский текст".encode())}).json()["text"]
        == "Русский текст"
    )
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Привет</w:t></w:r></w:p></w:document>',
        )
    assert (
        client.post("/api/v1/import-text", files={"file": ("a.docx", archive.getvalue())}).json()["text"]
        == "Привет"
    )
    assert client.post("/api/v1/import-text", files={"file": ("a.txt", b"x" * 2_000_001)}).status_code == 400
    assert client.post("/api/v1/import-text", files={"file": ("a.docx", b"bad")}).status_code == 400


def test_sessions_ws_ticket_one_use_and_origin(client):
    token = client.post("/api/v1/sessions/ticket").json()["ticket"]
    with client.websocket_connect(
        "ws://127.0.0.1/api/v1/sessions/ws?ticket=" + token, headers={"Origin": "http://127.0.0.1"}
    ) as ws:
        assert ws.receive_json()["type"] == "ping"
        ws.send_text("pong")
        assert client.app.state.runtime.sessions
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://127.0.0.1/api/v1/sessions/ws?ticket=" + token):
            pass
    assert client.get("/api/v1/chats", headers={"Authorization": ""}).status_code == 401


def test_history_view_survives_without_model_and_cancel_active_delete(client, monkeypatch):
    runtime = client.app.state.runtime
    first = create(client)
    job, folder = ready(runtime, first["message"])
    runtime.sessions.clear()
    runtime.tick()
    assert runtime.job(job["id"])["state"] == "completed"
    job["state"] = "generating"
    runtime.active = job["id"]
    stopped = []
    monkeypatch.setattr(runtime, "stop_worker", lambda: stopped.append(True))
    assert client.delete(f"/api/v1/chats/{first['chat']['id']}").json()["deleted"]
    assert stopped and runtime.active is None and not folder.exists()
