import hashlib
import io
import zipfile

import pytest
from pydantic import ValidationError

from backend.app import bundles, compute
from backend.app.engines.native_cosy import ensure_selected
from backend.app.lifecycle import Runtime
from backend.app.schemas import ComputeChoice, Settings


def test_old_settings_default_to_cpu_and_cross_engine_backends_rejected():
    settings = Settings.model_validate({"threads": 3})
    assert settings.cosy_compute.backend == settings.tiny_compute.backend == "cpu"
    for field, backend in [("cosy_compute", "directml"), ("tiny_compute", "vulkan")]:
        with pytest.raises(ValidationError):
            Settings.model_validate({field: {"backend": backend, "name": "GPU"}})
    with pytest.raises(ValidationError):
        ComputeChoice(backend="vulkan", name="")


def test_gpu_selection_is_saved_and_snapshotted_in_queue(client, monkeypatch):
    monkeypatch.setattr(bundles, "installed", lambda key: True)
    settings = client.get("/api/settings").json()
    settings["cosy_compute"] = {"backend": "vulkan", "device": 1, "name": "Selected GPU"}
    assert client.put("/api/settings", json=settings).status_code == 200
    queued = client.post("/api/jobs", json={"text": "Привет", "voice": "cosyvoice3-F", "start": False}).json()
    assert queued["parameters"]["cosy_compute"] == settings["cosy_compute"]
    assert "audio-cpp/audio.cpp-gguf" in queued["model_revisions"]
    settings["cosy_compute"] = {"backend": "cpu"}
    client.put("/api/settings", json=settings)
    assert client.app.state.runtime.jobs[queued["id"]]["parameters"]["cosy_compute"]["backend"] == "vulkan"
    # A queued GPU task cannot be started merely because legacy CPU weights exist.
    monkeypatch.setattr(bundles, "installed", lambda key: key == "cosyvoice3")
    assert client.post(f"/api/jobs/{queued['id']}/start").status_code == 400
    assert not client.app.state.runtime.jobs[queued["id"]]["run"]


def test_missing_gpu_component_never_uses_available_cpu(client, monkeypatch):
    monkeypatch.setattr(bundles, "installed", lambda key: key in bundles.CATALOG)
    settings = client.get("/api/settings").json()
    settings["tiny_compute"] = {"backend": "directml", "device": 0, "name": "GPU"}
    client.put("/api/settings", json=settings)
    result = client.post("/api/jobs", json={"text": "Привет", "voice": "tiny-ru-F"})
    assert result.status_code == 400
    assert client.app.state.runtime.process is None
    assert client.app.state.runtime.jobs == {}


def test_adapter_disappearance_or_reordering_rejects_selection():
    selected = ComputeChoice(backend="vulkan", device=1, name="My GPU")
    ensure_selected([{"device": 1, "name": "My GPU"}], selected)
    for rows in [[], [{"device": 0, "name": "My GPU"}], [{"device": 1, "name": "Other GPU"}]]:
        with pytest.raises(ValueError, match="недоступен"):
            ensure_selected(rows, selected)
    old = Settings(cosy_compute=selected)
    assert Runtime.worker_key(old, "cosyvoice3") != Runtime.worker_key(Settings(), "cosyvoice3")
    assert Runtime.worker_key(old, "tiny-voca-ru") == Runtime.worker_key(Settings(), "tiny-voca-ru")


def test_compute_api_is_read_only_until_explicit_probe(client, monkeypatch):
    def forbidden(*args):
        raise AssertionError("No implicit driver probe")

    monkeypatch.setattr(compute, "probe", forbidden)
    status = client.get("/api/compute").json()
    assert {row["id"] for row in status["profiles"]} == set(compute.PROFILES)
    assert not any(row["installed"] for row in status["components"])
    assert client.app.state.runtime.compute_process is None
    assert client.post("/api/compute/unknown/probe").status_code == 400
    assert client.post("/api/compute/vulkan/probe", headers={"Authorization": ""}).status_code == 401
    client.app.state.runtime.maintenance = True
    assert client.post("/api/compute/vulkan/probe").status_code == 409


def test_component_extraction_cannot_escape_cache(tmp_path, monkeypatch):
    folder = tmp_path / "models"
    folder.mkdir()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("../../escape.dll", b"bad")
    (folder / "runtime.zip").write_bytes(stream.getvalue())
    monkeypatch.setattr(bundles, "validate", lambda key: None)
    monkeypatch.setattr(bundles, "root", lambda key: folder)
    monkeypatch.setattr(
        bundles,
        "manifest",
        lambda key: {
            "files": [
                {
                    "path": "runtime.zip",
                    "size": len(stream.getvalue()),
                    "sha256": hashlib.sha256(stream.getvalue()).hexdigest(),
                }
            ]
        },
    )
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(compute, "data_dir", lambda key: cache)
    with pytest.raises(ValueError, match="путь"):
        compute.extract("gpu-vulkan")
    assert not (tmp_path / "escape.dll").exists()
    assert not list(cache.iterdir())


def test_directml_cpu_only_profile_is_rejected_and_removed(tmp_path):
    import json

    from backend.app.engines.directml import verify_session

    path = tmp_path / "profile.json"
    path.write_text(json.dumps([{"args": {"provider": "CPUExecutionProvider"}}]), encoding="utf-8")

    class CpuOnlySession:
        def end_profiling(self):
            return str(path)

    with pytest.raises(ValueError, match="не выполнил"):
        verify_session(CpuOnlySession())
    assert not path.exists()
