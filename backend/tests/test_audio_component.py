import pytest

from backend.app.audio_component import install_archive


def test_audio_component_status_does_not_start_download(client):
    value = client.get("/api/audio-component").json()
    assert value["size"] == 114768076
    assert value["progress"] == {}
    assert client.app.state.runtime.maintenance is False


def test_audio_component_rejects_untrusted_file(tmp_path):
    source = tmp_path / "fake.zip"
    source.write_bytes(b"not a trusted archive")
    with pytest.raises(ValueError, match="Контрольная сумма"):
        install_archive(source, tmp_path / "components")
    assert not (tmp_path / "components/ffmpeg.exe").exists()
