"""Real Russian neural host -> singleton backend -> worker -> WAV/MP3 -> all processes exit."""

import argparse
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.audio import ffmpeg
from backend.app.config import data_dir

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--frozen", action="store_true")
parser.add_argument("--reference", type=Path)
parser.add_argument("--reference-text", default="")
parser.add_argument("--voice", default="cosyvoice3-F")
parser.add_argument("--engine", choices=["cosyvoice3", "tiny-voca-ru"], default="cosyvoice3")
parser.add_argument("--models", type=Path)
parser.add_argument("--timeout", type=int, default=180)
parser.add_argument("--text", default="Доброе утро! Это настоящая локальная речь.")
parser.add_argument("--report", type=Path)
parser.add_argument("--speech-rate", type=float, default=1)
parser.add_argument("--backend", choices=["cpu", "vulkan", "cuda12", "cuda13", "directml"], default="cpu")
parser.add_argument("--device", type=int, default=0)
parser.add_argument("--device-name", default="")
parser.add_argument("--runtime-cache", type=Path, help="Use an already verified unpacked component for QA")
args = parser.parse_args()
models = args.models.resolve() if args.models else data_dir("models")
spec = importlib.util.spec_from_file_location("host", root / "native-host/host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def command(child, name):
    raw = json.dumps({"id": name, "command": name, "version": 1}).encode()
    child.stdin.write(struct.pack("<I", len(raw)) + raw)
    child.stdin.flush()
    response = host.read_message(child.stdout)
    assert response["ok"], response
    return response["result"]


with tempfile.TemporaryDirectory(prefix="localvoice-e2e-", ignore_cleanup_errors=True) as temporary:
    # Explicit optional component in the isolated QA home; never add FFmpeg to release artifacts.
    component = Path(temporary) / "components" / "ffmpeg.exe"
    component.parent.mkdir()
    shutil.copyfile(ffmpeg(), component)
    if args.runtime_cache:
        import _winapi

        from backend.app import bundles

        item = next(f for f in bundles.manifest("cosyvoice3")["files"] if f["path"] == "runtime.zip")
        destination = Path(temporary) / "cache" / ("cosyvoice-runtime-" + item["sha256"][:16])
        destination.parent.mkdir(exist_ok=True)
        _winapi.CreateJunction(str(args.runtime_cache.resolve()), str(destination))
    env = {**os.environ, "LOCALVOICE_HOME": temporary, "LOCALVOICE_MODELS": str(models)}
    child = subprocess.Popen(
        [
            str(
                Path(os.environ.get("LOCALVOICE_BUILD_ROOT", str(root / "dist")))
                / "portable/app/LocalVoice.Host.exe"
            )
        ]
        if args.frozen
        else [sys.executable, str(root / "native-host/host.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    backend_pid = None
    try:
        info = command(child, "start_session")
        backend_pid = info["pid"]
        assert command(child, "get_connection_info")["pid"] == backend_pid
        peak_rss = 0
        with httpx.Client(
            base_url=info["url"],
            headers={"Authorization": "Bearer " + info["token"]},
            trust_env=False,
            timeout=30,
        ) as client:
            voice = args.voice
            settings = client.get("/api/settings").json()
            settings["clone_engine"] = "cosyvoice3"
            settings["speech_rate"] = args.speech_rate
            compute_key = "cosy_compute" if args.engine == "cosyvoice3" else "tiny_compute"
            settings[compute_key] = {"backend": args.backend, "device": args.device, "name": args.device_name}
            assert client.put("/api/settings", json=settings).status_code == 200
            if args.backend != "cpu":
                probe = client.post(f"/api/compute/{args.backend}/probe", timeout=90)
                assert probe.status_code == 200, probe.text
                assert any(
                    d["device"] == args.device and d["name"] == args.device_name and not d.get("error")
                    for d in probe.json()["devices"]
                ), probe.json()
            if args.reference:
                with args.reference.open("rb") as reference:
                    profile = client.post(
                        "/api/voices",
                        data={
                            "name": "QA персональный голос",
                            "consent": "true",
                            "reference_text": args.reference_text,
                        },
                        files={"file": ("reference.wav", reference, "audio/wav")},
                    )
                assert profile.status_code == 200, profile.text
                voice = profile.json()["id"]
            created = client.post("/api/v1/chats", json={"text": args.text, "voice": voice}).json()
            assert "job" in created, created
            row = created["job"]
            started = time.monotonic()
            while time.monotonic() - started < args.timeout:
                client.post(f"/api/sessions/{info['session']}/heartbeat")
                row = client.get("/api/jobs/" + row["id"]).json()
                processes = [psutil.Process(backend_pid)] + psutil.Process(backend_pid).children(
                    recursive=True
                )
                peak_rss = max(peak_rss, sum(p.memory_info().rss for p in processes))
                if row["state"] in {"ready", "error"}:
                    break
                time.sleep(0.5)
            assert row["state"] == "ready", row
            assert [chunk["index"] for chunk in row["chunks"]] == list(range(len(row["chunks"])))
            audio = client.get(f"/api/audio/{row['id']}/full.wav")
            assert audio.content[:4] == b"RIFF" and len(audio.content) > 10000
            mp3 = client.get(f"/api/export/{row['id']}/mp3")
            assert mp3.status_code == 200 and len(mp3.content) > 1000
            metrics = client.get("/api/diagnostics").json()["metrics"]
            assert metrics["compute"]["backend"] == args.backend, metrics
            if args.backend != "cpu":
                assert metrics["compute"]["device"] == args.device
                assert metrics["compute"]["name"] == args.device_name
            report = {
                "model": row.get("model"),
                "compute": row.get("compute"),
                "speech_rate": row["parameters"]["speech_rate"],
                "chunks": len(row["chunks"]),
                "voice": voice,
                "duration": row["duration"],
                "peak_sampled_rss_bytes": peak_rss,
                "metrics": metrics,
                "wav_bytes": len(audio.content),
                "mp3_bytes": len(mp3.content),
            }
            if args.engine == "cosyvoice3" or args.backend != "cpu":
                pending = client.post("/api/jobs", json={"text": args.text * 3, "voice": voice}).json()
                for _ in range(100):
                    state = client.get(f"/api/jobs/{pending['id']}").json()["state"]
                    if state in {"loading", "generating"}:
                        break
                    time.sleep(0.1)
                assert state in {"loading", "generating"}, "Cancellation must interrupt active inference"
                # The backend's hidden console lives until backend shutdown.
                # Cancellation must stop the inference tree, not that console.
                roots = [
                    p
                    for p in psutil.Process(backend_pid).children()
                    if "--multiprocessing-fork" in p.cmdline()
                ]
                inference = [p for parent in roots for p in [parent, *parent.children(recursive=True)]]
                owned = {p.pid: p.create_time() for p in inference}
                assert owned, "No managed inference process was observed"
                response = client.post(f"/api/jobs/{pending['id']}/cancel")
                assert response.status_code == 200, response.text

                def still_running(pid, created):
                    try:
                        process = psutil.Process(pid)
                        if process.create_time() != created:
                            return False
                        process.wait(timeout=0)
                        return False
                    except psutil.NoSuchProcess:
                        return False
                    except psutil.TimeoutExpired:
                        return True

                for _ in range(100):
                    if not any(still_running(pid, created) for pid, created in owned.items()):
                        break
                    time.sleep(0.1)
                survivors = [pid for pid, created in owned.items() if still_running(pid, created)]
                assert not survivors, "CosyVoice children survived cancellation: " + str(
                    [
                        {
                            "pid": pid,
                            "name": psutil.Process(pid).name(),
                            "args": psutil.Process(pid).cmdline()[1:],
                        }
                        for pid in survivors
                    ]
                )
                report["cancel_stops_all_inference_processes"] = True
        command(child, "release_session")
        child.stdin.close()
        child.wait(timeout=10)
        for _ in range(80):
            if not psutil.pid_exists(backend_pid):
                break
            time.sleep(0.1)
        assert not psutil.pid_exists(backend_pid), "Backend stayed alive after release"
        child = subprocess.Popen(
            [
                str(
                    Path(os.environ.get("LOCALVOICE_BUILD_ROOT", str(root / "dist")))
                    / "portable/app/LocalVoice.Host.exe"
                )
            ]
            if args.frozen
            else [sys.executable, str(root / "native-host/host.py")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        restarted = command(child, "start_session")
        backend_pid = restarted["pid"]
        with httpx.Client(
            base_url=restarted["url"],
            headers={"Authorization": "Bearer " + restarted["token"]},
            trust_env=False,
            timeout=30,
        ) as client:
            assert not client.get("/api/status").json()["model_loaded"]
            assert client.get(f"/api/v1/audio/{row['id']}").content == audio.content
            assert not client.get("/api/status").json()["model_loaded"]
            assert client.delete(f"/api/v1/chats/{created['chat']['id']}").json()["deleted"]
            assert not (Path(temporary) / "data/chats" / created["chat"]["id"]).exists()
            if args.reference:
                assert any(v["id"] == voice for v in client.get("/api/voices").json())
        command(child, "release_session")
        child.stdin.close()
        child.wait(timeout=10)
        for _ in range(80):
            if not psutil.pid_exists(backend_pid):
                break
            time.sleep(0.1)
        assert not psutil.pid_exists(backend_pid)
        report.update(
            chat_restart_replay_without_model=True, full_delete=True, personal_voice=bool(args.reference)
        )
        report["all_processes_exited"] = True
        suffix = (
            "-" + (args.voice if args.voice.startswith("tiny-ru-") else args.engine)
            if args.voice.startswith("tiny-ru-") or args.engine != "moss"
            else ""
        )
        report_path = args.report or (
            root / ("docs/benchmark-e2e" + ("-frozen" if args.frozen else "") + suffix + ".json")
        )
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
        if backend_pid and psutil.pid_exists(backend_pid):
            backend = psutil.Process(backend_pid)
            if backend.environ().get("LOCALVOICE_HOME") == temporary:
                owned = [*backend.children(recursive=True), backend]
                for process in owned:
                    try:
                        process.kill()
                    except psutil.NoSuchProcess:
                        pass
                psutil.wait_procs(owned, timeout=10)
