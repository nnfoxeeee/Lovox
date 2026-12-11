"""Apply an authentic signed candidate with the previous frozen updater in an isolated copy."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.chats import Chats, generation_dir
from backend.app.storage import Storage

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--previous", required=True, type=Path, help="Previous build root containing portable/"
    )
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--audio", required=True, type=Path, help="Synthetic fixture WAV, never user audio")
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    old, candidate = args.previous.resolve(), args.candidate.resolve()
    target = ROOT / ".runtime" / ("signed-upgrade-" + uuid.uuid4().hex)
    shutil.copytree(old / "portable", target)
    os.environ["LOCALVOICE_HOME"] = str(target)
    previous_version = (target / "app/_internal/VERSION").read_text(encoding="utf-8").strip()
    version = json.loads((candidate / "update-manifest.json").read_text(encoding="utf-8"))["version"]
    registration = b'{"fixture":"preserve native host registration"}'
    (target / "app/native-host.json").write_bytes(registration)
    store = Storage()
    chats = Chats(store)
    chat = chats.create("Приёмка обновления")
    message = chats.add_message(chat["id"], "Сохранённая русская речь", "tiny-ru-F")
    key = uuid.uuid4().hex
    audio = args.audio.read_bytes()
    folder = generation_dir(chat["id"], key)
    folder.mkdir(parents=True)
    (folder / "full.wav").write_bytes(audio)
    chats.sync_job(
        {
            "id": key,
            "chat_id": chat["id"],
            "message_id": message["id"],
            "text": message["text"],
            "voice": "tiny-ru-F",
            "state": "completed",
            "chunks": [],
            "history": True,
            "duration": 3,
            "playback": "completed",
            "created": time.time(),
        }
    )
    store.put("voices", "qa-profile", {"id": "qa-profile", "name": "Сохранённый голос", "duration": 3})
    voice = target / "voices/qa-profile/prepared.wav"
    voice.parent.mkdir(parents=True)
    voice.write_bytes(audio)
    legacy = {"threads": 3, "autoplay": False, "speech_rate": 1.25, "default_voice": "tiny-ru-F"}
    store.put("settings", "main", legacy)
    store.close()
    models = target / "models"
    models.mkdir(exist_ok=True)
    (models / "preserved.txt").write_text("Models must survive", encoding="utf-8")
    receipt = target / "updates/launch.json"
    child = None
    info = None
    try:
        result = subprocess.run(
            [
                str(target / "updater/LocalVoice.Updater.exe"),
                "--root",
                str(target),
                "--archive",
                str(candidate / "LocalVoice-Update-x64.zip"),
                "--manifest",
                str(candidate / "update-manifest.json"),
                "--signature",
                str(candidate / "update-manifest.sig"),
                "--launch-result",
                str(receipt),
            ],
            cwd=ROOT,
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        deadline = time.monotonic() + 120
        outcome = None
        while time.monotonic() < deadline:
            outcome_path = target / "updates/result.json"
            if outcome_path.is_file():
                outcome = json.loads(outcome_path.read_text(encoding="utf-8"))
                break
            time.sleep(0.2)
        assert outcome and outcome["state"] == "complete" and outcome["version"] == version, outcome
        launch = json.loads(receipt.read_text(encoding="utf-8"))
        assert launch["state"] == "accepted" and not launch["elevated"], launch
        for component in ["app", "updater"]:
            assert (target / component / "_internal/VERSION").read_text(encoding="utf-8").strip() == version
        assert (
            json.loads((target / "extension/manifest.json").read_text(encoding="utf-8"))["version"] == version
        )
        assert (target / "app/native-host.json").read_bytes() == registration
        assert (folder / "full.wav").read_bytes() == voice.read_bytes() == audio
        assert (models / "preserved.txt").read_text(encoding="utf-8") == "Models must survive"
        child = subprocess.Popen(
            [str(target / "app/Lovox.exe"), "--no-browser"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        deadline = time.monotonic() + 30
        connection = target / "connection.json"
        while not connection.is_file() and time.monotonic() < deadline:
            time.sleep(0.2)
        info = json.loads(connection.read_text(encoding="utf-8"))
        with httpx.Client(
            base_url=info["url"],
            headers={"Authorization": "Bearer " + info["token"]},
            timeout=15,
            trust_env=False,
        ) as client:
            assert client.get("/api/status").json()["version"] == version
            settings = client.get("/api/settings").json()
            assert all(settings[k] == value for k, value in legacy.items()), settings
            assert settings["cosy_compute"]["backend"] == settings["tiny_compute"]["backend"] == "cpu"
            assert client.get(f"/api/v1/audio/{key}").content == audio
            assert not client.get("/api/status").json()["model_loaded"]
            assert any(row["id"] == "qa-profile" for row in client.get("/api/voices").json())
            assert client.post("/api/shutdown").status_code == 200
        child.wait(timeout=15)
        deadline = time.monotonic() + 15
        while psutil.pid_exists(info["pid"]) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not psutil.pid_exists(info["pid"])
        report = {
            "from": previous_version,
            "to": version,
            "authentic_signed_package": True,
            "previous_frozen_updater": True,
            "without_uac": True,
            "app_updater_extension_updated": True,
            "chats_voices_models_settings_registration_preserved": True,
            "legacy_settings_default_cpu": True,
            "saved_replay_without_model": True,
            "all_processes_exited": True,
        }
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        if info and psutil.pid_exists(info["pid"]):
            process = psutil.Process(info["pid"])
            if process.environ().get("LOCALVOICE_HOME") == str(target):
                for owned in [*process.children(recursive=True), process]:
                    try:
                        owned.kill()
                    except psutil.NoSuchProcess:
                        pass


if __name__ == "__main__":
    main()
