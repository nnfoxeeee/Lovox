import io

import numpy as np
import soundfile as sf


def test_real_ffmpeg_voice_upload_and_preview(client):
    rate = 48000
    t = np.arange(rate * 4) / rate
    # Signal used exclusively to validate audio IO, never as synthesized speech.
    signal = np.column_stack([0.2 * np.sin(2 * np.pi * 220 * t)] * 2)
    stream = io.BytesIO()
    sf.write(stream, signal, rate, format="WAV")
    response = client.post(
        "/api/voices",
        data={"name": "Тест аудиотракта", "consent": "true"},
        files={"file": ("test.wav", stream.getvalue(), "audio/wav")},
    )
    assert response.status_code == 200, response.text
    row = response.json()
    assert 3.9 <= row["duration"] <= 4.1
    key = row["id"]
    assert client.get(f"/api/voices/{key}/sample").content[:4] == b"RIFF"
    assert client.patch(f"/api/voices/{key}", json={"name": "Новое имя", "favorite": True}).status_code == 200
    assert client.delete(f"/api/voices/{key}").status_code == 200
    assert client.get(f"/api/voices/{key}/sample").status_code == 404
