import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.storage import Storage


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALVOICE_HOME", str(tmp_path))
    app = create_app("test-token", Storage(tmp_path / "test.db"))
    with TestClient(
        app, base_url="http://127.0.0.1", headers={"Authorization": "Bearer test-token"}
    ) as value:
        yield value
