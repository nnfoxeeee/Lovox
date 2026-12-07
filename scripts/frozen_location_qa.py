"""Exercise the frozen launcher/Host across an actual, isolated data-home relocation."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.location import FOLDERS  # noqa: E402


def wait_for(check, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError("Frozen relocation did not complete")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lovox-relocation-") as temporary:
        base = Path(temporary)
        old, new = base / "Исходные данные", base / "Новые данные"
        config, address_file = base / "launcher.json", base / "opened-url.txt"
        old.mkdir()
        config.write_text(json.dumps({"data_home": str(old)}), encoding="utf-8")
        # Hardlinks keep the pinned original weights intact; only QA directory entries move.
        model = old / "models/tiny-voca-ru"
        for source in (args.models.resolve() / "tiny-voca-ru").rglob("*"):
            if source.is_file():
                target = model / source.relative_to(args.models.resolve() / "tiny-voca-ru")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, target)
        env = {
            **os.environ,
            "LOCALVOICE_CONFIG": str(config),
            "LOCALVOICE_BROWSER_COMMAND": json.dumps(
                [sys.executable, str(ROOT / "scripts/qa_browser_opener.py"), str(address_file)]
            ),
        }
        env.pop("LOCALVOICE_HOME", None)
        env.pop("LOCALVOICE_MODELS", None)
        backend_pids = []
        launcher = subprocess.Popen([str(ROOT / "dist/portable/app/Lovox.exe"), "--no-browser"], env=env)
        try:
            wait_for(lambda: (old / "connection.json").is_file())
            info = json.loads((old / "connection.json").read_text(encoding="utf-8"))
            backend_pids.append(info["pid"])
            with httpx.Client(
                base_url=info["url"],
                headers={"Authorization": "Bearer " + info["token"]},
                trust_env=False,
                timeout=30,
            ) as client:
                session = client.post("/api/sessions").json()["id"]
                created = client.post(
                    "/api/v1/chats", json={"text": "Доброе утро!", "voice": "tiny-ru-F"}
                ).json()
                row = created["job"]

                def ready():
                    client.post(f"/api/sessions/{session}/heartbeat")
                    job = client.get("/api/jobs/" + row["id"]).json()
                    assert job["state"] != "error", job
                    return job["state"] == "ready"

                wait_for(ready)
                audio = client.get(f"/api/audio/{row['id']}/full.wav").content
                assert len(audio) > 10000
                # Preserve real-sized voice audio bytes and independent folders as well as SQLite.
                voice = old / "voices" / ("a" * 32)
                voice.mkdir(parents=True)
                (voice / "prepared.wav").write_bytes(audio)
                result = client.post("/api/v1/storage/move", json={"path": str(new)})
                assert result.status_code == 200, result.text
            wait_for(
                lambda: (
                    config.is_file()
                    and json.loads(config.read_text(encoding="utf-8")).get("data_home") == str(new)
                )
            )
            wait_for(lambda: (new / "connection.json").is_file())
            updated = json.loads((new / "connection.json").read_text(encoding="utf-8"))
            backend_pids.append(updated["pid"])
            assert updated["pid"] != info["pid"]
            with httpx.Client(
                base_url=updated["url"],
                headers={"Authorization": "Bearer " + updated["token"]},
                trust_env=False,
                timeout=30,
            ) as client:
                client.post("/api/sessions")
                assert client.get(f"/api/v1/audio/{row['id']}").content == audio
                assert client.get(f"/api/v1/chats/{created['chat']['id']}/messages").json()["items"]
                assert client.get("/api/v1/storage/status").json()["data_path"] == str(new)
                assert (new / "voices" / ("a" * 32) / "prepared.wav").read_bytes() == audio
                for source in (args.models.resolve() / "tiny-voca-ru").rglob("*"):
                    if source.is_file():
                        target = (
                            new
                            / "models/tiny-voca-ru"
                            / source.relative_to(args.models.resolve() / "tiny-voca-ru")
                        )
                        assert (
                            hashlib.sha256(source.read_bytes()).digest()
                            == hashlib.sha256(target.read_bytes()).digest()
                        )
                assert not any((old / name).exists() for name in FOLDERS)
                # The real frozen Native Host follows the launcher configuration after the move.
                import struct

                raw = json.dumps({"id": "qa", "command": "get_connection_info", "version": 1}).encode()
                host = subprocess.Popen(
                    [str(ROOT / "dist/portable/app/LocalVoice.Host.exe")],
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                out, err = host.communicate(struct.pack("<I", len(raw)) + raw, timeout=20)
                assert host.returncode == 0, err
                native = json.loads(out[4 : 4 + struct.unpack("<I", out[:4])[0]])
                assert native["ok"] and native["result"]["pid"] == updated["pid"]
                again = client.post(
                    "/api/jobs", json={"text": "Речь после переноса.", "voice": "tiny-ru-M"}
                ).json()

                def generated():
                    item = client.get("/api/jobs/" + again["id"]).json()
                    assert item["state"] != "error", item
                    return item["state"] == "ready"

                wait_for(generated)
                client.post("/api/shutdown")
            wait_for(lambda: not any(psutil.pid_exists(pid) for pid in backend_pids))
            report = dict(
                frozen=True,
                real_data_move=True,
                sqlite_and_audio_preserved=True,
                voice_audio_preserved=True,
                model_hashes_preserved=True,
                native_host_follows_move=True,
                synthesis_after_move=True,
                old_data_folders_removed=True,
                all_backends_exited=True,
            )
            (ROOT / "docs/frozen-location-qa.json").write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8"
            )
            print(json.dumps(report, indent=2))
        finally:
            launcher.wait(timeout=10)
            for pid in backend_pids:
                try:
                    process = psutil.Process(pid)
                    for child in process.children(recursive=True):
                        child.kill()
                    process.kill()
                except psutil.NoSuchProcess:
                    pass


if __name__ == "__main__":
    main()
