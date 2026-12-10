import io

import pytest

from backend.app import bundles
from backend.app.engines.alternative import pieces


def test_optional_model_not_downloaded_or_queued_implicitly(client):
    status = client.get("/api/model-bundles").json()
    assert {row["id"] for row in status} == {"cosyvoice3", "tiny-voca-ru"}
    assert not any(row["installed"] for row in status)
    assert not client.app.state.runtime.maintenance
    result = client.post("/api/jobs", json={"text": "Привет", "voice": "tiny-ru-F"})
    assert result.status_code == 400
    assert client.app.state.runtime.jobs == {}
    assert client.post("/api/model-bundles/unknown/download").status_code == 400


def test_clone_transcript_required_and_snapshotted(client, monkeypatch):
    monkeypatch.setattr(bundles, "installed", lambda key: True)
    runtime = client.app.state.runtime
    runtime.storage.put("voices", "personal", {"id": "personal", "name": "Мой голос"})
    settings = client.get("/api/settings").json()
    settings["clone_engine"] = "cosyvoice3"
    assert client.put("/api/settings", json=settings).status_code == 200
    assert client.post("/api/jobs", json={"text": "Привет", "voice": "personal"}).status_code == 400
    assert client.patch("/api/voices/personal", json={"reference_text": 1}).status_code == 400
    assert (
        client.patch("/api/voices/personal", json={"reference_text": "  Слова из записи.  "}).status_code
        == 200
    )
    row = client.post("/api/jobs", json={"text": "Привет", "voice": "personal", "start": False}).json()
    assert row["engine"] == "cosyvoice3"
    assert row["reference_text"] == "Слова из записи."
    assert "FunAudioLLM/Fun-CosyVoice3-0.5B-2512" in row["model_revisions"]
    client.patch("/api/voices/personal", json={"reference_text": "Другие слова"})
    assert runtime.jobs[row["id"]]["reference_text"] == "Слова из записи."
    tiny = client.post("/api/jobs", json={"text": "Привет", "voice": "tiny-ru-M", "start": False}).json()
    assert tiny["engine"] == "tiny-voca-ru"  # Fixed voices never use the clone preference.


def test_bundle_download_rejects_bad_checksum_without_installing(tmp_path, monkeypatch):
    import hashlib

    entry = {
        "files": [
            {
                "path": "test.onnx",
                "remote": "test.onnx",
                "repo": "owner/repo",
                "revision": "a" * 40,
                "size": 4,
                "sha256": hashlib.sha256(b"good").hexdigest(),
            }
        ]
    }
    monkeypatch.setattr(bundles, "manifest", lambda key: entry)
    monkeypatch.setattr(bundles, "root", lambda key: tmp_path)

    class Response(io.BytesIO):
        status = 200

    requested = []

    def retrieve(request, **kwargs):
        requested.append(request.full_url)
        return Response(b"evil")

    monkeypatch.setattr(bundles.urllib.request, "urlopen", retrieve)
    with pytest.raises(ValueError, match="контрольной суммы"):
        bundles.download("test", lambda value: None)
    assert requested == ["https://huggingface.co/owner/repo/resolve/" + "a" * 40 + "/test.onnx"]
    assert not list(tmp_path.iterdir())


def test_chunking_preserves_all_words_and_bounds_context():
    text = "Первое предложение. " + "Длинная фраза " * 100 + "Конец."
    chunks = pieces(text, 180)
    assert " ".join(chunks).split() == text.split()
    assert all(len(chunk) <= 180 for chunk in chunks)
    with pytest.raises(ValueError):
        pieces("а" * 181, 180)


def test_blank_paragraphs_and_separator_lines_do_not_abort_a_reading():
    text = "Первое предложение.\n \n\t\n---\n...\n\u00a0\nВторое предложение.\n \nКонец."
    assert pieces(text, 400) == ["Первое предложение.", "Второе предложение.", "Конец."]
    assert pieces(" \n---\n...\n" + "_" * 2000, 400) == []
    assert pieces("Первое " + "_" * 2000, 400) == ["Первое"]
    assert all(any(c.isalnum() for c in part) for part in pieces("--- " * 200 + "Конец.", 40))
    # Unsupported letters are not silently discarded as if they were separators.
    assert pieces("Русский текст.\nOpenAI\n123", 400) == ["Русский текст.", "OpenAI", "123"]


def test_symbol_only_text_is_rejected_before_a_worker_is_started(client):
    result = client.post("/api/jobs", json={"text": "---\n ...\n ", "voice": "tiny-ru-F"})
    assert result.status_code == 400
    assert "нет слов" in result.json()["detail"]
    assert not client.app.state.runtime.jobs
    assert client.app.state.runtime.process is None


def test_offline_import_verifies_source_before_replacing_installed_model(client, tmp_path, monkeypatch):
    import hashlib

    source = tmp_path / "downloaded"
    source.mkdir()
    (source / "model.onnx").write_bytes(b"good")
    entry = {
        "name": "QA",
        "files": [{"path": "model.onnx", "size": 4, "sha256": hashlib.sha256(b"good").hexdigest()}],
    }
    monkeypatch.setattr(bundles, "manifest", lambda key: entry)
    result = client.post("/api/model-bundles/tiny-voca-ru/import", json={"path": str(source)})
    assert result.status_code == 200, result.text
    assert client.get("/api/settings").json()["default_voice"] == "tiny-ru-F"
    installed = bundles.root("tiny-voca-ru") / "model.onnx"
    assert installed.read_bytes() == b"good"
    (source / "model.onnx").write_bytes(b"evil")
    result = client.post("/api/model-bundles/tiny-voca-ru/import", json={"path": str(source)})
    assert result.status_code == 400
    assert installed.read_bytes() == b"good"
    assert not client.app.state.runtime.maintenance
    assert (
        client.post(
            "/api/model-bundles/tiny-voca-ru/import",
            json={"path": str(source)},
            headers={"Authorization": ""},
        ).status_code
        == 401
    )


def test_model_dns_error_gives_an_offline_recovery_action():
    import socket
    import urllib.error

    error = urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))
    text = bundles.download_error(error)
    assert "huggingface.co" in text and "Из папки" in text
