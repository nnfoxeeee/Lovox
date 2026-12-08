import base64
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from backend.app import updates
from backend.app.main import create_app
from backend.app.storage import Storage


@pytest.mark.parametrize("corrupt", [False, True])
def test_online_download_checks_signature_and_archive(tmp_path, monkeypatch, corrupt):
    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path))
    private = Ed25519PrivateKey.generate()
    public = base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    monkeypatch.setitem(updates.BRAND, "update_public_key", public)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("app/VERSION", "0.3.0")
    content = archive.getvalue()
    manifest = json.dumps(
        {
            "version": "0.3.0",
            "architecture": "x64",
            "min_updater": "0.1.0",
            "archive_size": len(content),
            "archive_sha256": hashlib.sha256(content).hexdigest(),
            "files": {"app/VERSION": hashlib.sha256(b"0.3.0").hexdigest()},
        }
    ).encode()
    files = {
        "LocalVoice-Update-x64.zip": content,
        "update-manifest.json": manifest,
        "update-manifest.sig": base64.b64encode(private.sign(manifest)),
    }
    prefix = "https://github.com/nnfoxeeee/Lovox/releases/download/v0.3.0/"
    release = {
        "tag_name": "v0.3.0",
        "body": "Signed update",
        "html_url": "https://github.com/nnfoxeeee/Lovox/releases/tag/v0.3.0",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"name": name, "size": len(body), "browser_download_url": prefix + name}
            for name, body in files.items()
        ],
    }
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.host == "api.github.com":
            return httpx.Response(200, json=[release])
        body = files[request.url.path.rsplit("/", 1)[-1]]
        if corrupt and request.url.path.endswith(".zip"):
            body = b"x" * len(body)
        return httpx.Response(200, content=body)

    factory = httpx.Client
    app = create_app("updates-token", Storage(tmp_path / "test.db"))
    with TestClient(
        app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer updates-token"}
    ) as client:
        monkeypatch.setattr(
            updates.httpx, "Client", lambda **kw: factory(transport=httpx.MockTransport(handle), **kw)
        )
        found = client.post("/api/v1/updates/check").json()
        assert found["available"] and found["version"] == "0.3.0" and found["installable"]
        assert "assets" not in found
        assert client.post("/api/v1/updates/download").status_code == 200
        for _ in range(100):
            state = client.get("/api/v1/updates/status").json()
            if state["state"] in {"error", "ready"}:
                break
            time.sleep(0.01)
        assert state["state"] == ("error" if corrupt else "ready"), state
        if corrupt:
            assert not (tmp_path / "updates/download/package.zip").exists()
        else:
            assert (tmp_path / "updates/download/package.zip").read_bytes() == content
        assert app.state.runtime.process is None
        assert all(not request.content for request in requests)
        assert client.post("/api/v1/updates/apply").status_code == 409
        if not corrupt:
            installed = tmp_path / "installation"
            (installed / "app").mkdir(parents=True)
            (installed / "updater").mkdir()
            (installed / "updater/LocalVoice.Updater.exe").write_bytes(b"test helper")
            monkeypatch.setattr(updates, "ROOT", installed / "app")
            monkeypatch.setattr(updates, "sys", SimpleNamespace(frozen=True))
            decision = {"state": "error", "error": "UAC cancelled"}

            def launch(arguments, **kwargs):
                # The receipt arrives only after the Windows consent decision.
                assert str(installed / "updater") not in arguments[0]
                assert kwargs["cwd"] == Path(arguments[0]).parent
                receipt = arguments[arguments.index("--launch-result") + 1]
                Path(receipt).write_text(json.dumps(decision), encoding="utf-8")
                return SimpleNamespace(poll=lambda: None)

            monkeypatch.setattr(updates.subprocess, "Popen", launch)
            declined = client.post("/api/v1/updates/apply")
            assert declined.status_code == 409 and declined.json()["detail"] == "UAC cancelled"
            assert not app.state.runtime.stopping and not app.state.runtime.maintenance
            assert client.get("/api/v1/updates/status").json()["state"] == "ready"
            decision = {"state": "accepted"}
            assert client.post("/api/v1/updates/apply").status_code == 200
            assert app.state.runtime.stopping and not app.state.runtime.maintenance
