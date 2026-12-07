"""Install pinned local weights through the frozen API, then synthesize without MOSS or downloads."""

import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
import psutil

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lovox-offline-model-") as temporary:
        env = {**os.environ, "LOCALVOICE_HOME": temporary}
        env.pop("LOCALVOICE_MODELS", None)
        log_path = ROOT / ".runtime/offline-import-qa.log"
        with log_path.open("wb") as log:
            launcher = subprocess.Popen(
                [
                    str(
                        Path(os.environ.get("LOCALVOICE_BUILD_ROOT", str(ROOT / "dist")))
                        / "portable/app/Lovox.exe"
                    ),
                    "--no-browser",
                ],
                env=env,
                stdout=log,
                stderr=log,
            )
            info = None
            try:
                connection = Path(temporary) / "connection.json"
                deadline = time.monotonic() + 30
                while not connection.is_file() and time.monotonic() < deadline:
                    time.sleep(0.1)
                info = json.loads(connection.read_text(encoding="utf-8"))
                with httpx.Client(
                    base_url=info["url"],
                    headers={"Authorization": "Bearer " + info["token"]},
                    trust_env=False,
                    timeout=60,
                ) as client:
                    session = client.post("/api/sessions").json()["id"]
                    assert not client.get("/api/models").json()["installed"]
                    assert not client.get("/api/voices").json()
                    result = client.post(
                        "/api/model-bundles/tiny-voca-ru/import", json={"path": str(args.source.resolve())}
                    )
                    assert result.status_code == 200, result.text
                    assert client.post("/api/model-bundles/tiny-voca-ru/verify").status_code == 200
                    assert client.get("/api/settings").json()["default_voice"] == "tiny-ru-F"
                    assert {v["id"] for v in client.get("/api/voices").json()} == {"tiny-ru-F", "tiny-ru-M"}
                    assert (
                        client.put(
                            "/api/settings/playback-mode", json={"mode": "after_generation"}
                        ).status_code
                        == 200
                    )
                    job = client.post(
                        "/api/jobs",
                        json={
                            "text": "Проверяем русскую речь "
                            + "_" * 1000
                            + "\n \n---\n...\nПоследняя фраза.",
                            "voice": "tiny-ru-F",
                        },
                    ).json()
                    deadline = time.monotonic() + 60
                    while time.monotonic() < deadline:
                        client.post(f"/api/sessions/{session}/heartbeat")
                        job = client.get("/api/jobs/" + job["id"]).json()
                        if job["state"] in {"ready", "error"}:
                            break
                        time.sleep(0.2)
                    assert job["state"] == "ready", job
                    assert [chunk["index"] for chunk in job["chunks"]] == [0, 1]
                    assert job["parameters"]["playback_mode"] == "after_generation"
                    audio = client.get(f"/api/audio/{job['id']}/full.wav").content
                    assert audio[:4] == b"RIFF" and len(audio) > 10000
                    assert job["model"] == "tiny-voca-ru"
                    client.post("/api/shutdown")
                launcher.wait(timeout=10)
                deadline = time.monotonic() + 15
                while psutil.pid_exists(info["pid"]) and time.monotonic() < deadline:
                    time.sleep(0.1)
                assert not psutil.pid_exists(info["pid"])
                report = dict(
                    frozen=True,
                    offline_import=True,
                    hashes_verified=True,
                    russian_fm_available=True,
                    no_moss_installed=True,
                    real_cpu_generation=True,
                    deferred_mode_full_wav=True,
                    blank_paragraphs_and_separators=True,
                    audio_seconds=job["duration"],
                    all_processes_exited=True,
                )
                (ROOT / "docs/frozen-model-import-qa.json").write_text(
                    json.dumps(report, indent=2) + "\n", encoding="utf-8"
                )
                print(json.dumps(report, indent=2))
            finally:
                if launcher.poll() is None:
                    launcher.kill()
                    launcher.wait(timeout=5)
                if info:
                    try:
                        process = psutil.Process(info["pid"])
                        if abs(process.create_time() - info["created"]) < 0.01:
                            for child in process.children(recursive=True):
                                child.kill()
                            process.kill()
                    except psutil.NoSuchProcess:
                        pass


if __name__ == "__main__":
    main()
