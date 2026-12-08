import json
import time
from pathlib import Path

import pytest

from updater import main as updater
from updater.windows_uac import UacCancelled


def prepare(monkeypatch, tmp_path):
    original_directory = Path.cwd()
    monkeypatch.chdir(original_directory)
    receipt = tmp_path / "launch.json"
    (tmp_path / "staged").mkdir()
    monkeypatch.setattr(updater.sys, "frozen", True, raising=False)
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater.sys, "executable", str(tmp_path / "staged/updater.exe"))
    monkeypatch.setitem(updater.BRAND, "update_public_key", "test-key")
    monkeypatch.setattr(updater, "requires_elevation", lambda root: True)
    monkeypatch.setattr(
        updater.sys,
        "argv",
        [
            "updater.exe",
            "--root",
            str(tmp_path),
            "--restart",
            "--launch-result",
            str(receipt),
        ],
    )
    return receipt


def test_uac_acceptance_restarts_from_original_supervisor(monkeypatch, tmp_path):
    receipt = prepare(monkeypatch, tmp_path)
    calls = []

    def elevate(executable, arguments, started):
        assert executable == Path(updater.sys.executable)
        assert "--elevated" in arguments
        assert "--restart" not in arguments and "--launch-result" not in arguments
        assert not receipt.exists()
        started()
        assert json.loads(receipt.read_text(encoding="utf-8"))["state"] == "accepted"
        calls.append("elevated installer finished")

    monkeypatch.setattr(updater, "elevate_and_wait", elevate)
    monkeypatch.setattr(updater, "restart_application", lambda root: calls.append("normal restart"))
    updater.main()
    assert calls == ["elevated installer finished", "normal restart"]


def test_uac_cancellation_reports_receipt_without_restart(monkeypatch, tmp_path):
    receipt = prepare(monkeypatch, tmp_path)

    def cancel(*args):
        raise UacCancelled("UAC cancelled")

    monkeypatch.setattr(updater, "elevate_and_wait", cancel)
    monkeypatch.setattr(updater, "restart_application", lambda root: pytest.fail("must not restart"))
    with pytest.raises(UacCancelled):
        updater.main()
    assert json.loads(receipt.read_text(encoding="utf-8")) == {
        "state": "error",
        "error": "UAC cancelled",
    }


def test_supervisor_does_not_lock_old_app_directory_during_install(monkeypatch, tmp_path):
    prepare(monkeypatch, tmp_path)
    app = tmp_path / "app"
    app.mkdir()
    monkeypatch.chdir(app)

    def elevate(executable, arguments, started):
        assert Path.cwd() == tmp_path / "staged"
        started()
        # On Windows this fails with WinError 32 if the supervisor still has app/ as cwd.
        app.rename(tmp_path / "previous-app")

    monkeypatch.setattr(updater, "elevate_and_wait", elevate)
    monkeypatch.setattr(updater, "restart_application", lambda root: None)
    updater.main()
    assert (tmp_path / "previous-app").is_dir()


@pytest.mark.parametrize("phase", [None, "rolled_back", "health_check"])
def test_install_failure_keeps_detail_and_restarts_only_intact_application(monkeypatch, tmp_path, phase):
    prepare(monkeypatch, tmp_path)
    (tmp_path / "app").mkdir()
    (tmp_path / "app/Lovox.exe").write_bytes(b"not executed")
    (tmp_path / "updates").mkdir()
    calls = []

    def fail(executable, arguments, started):
        started()
        (tmp_path / "updates/result.json").write_text(
            json.dumps({"state": "error", "error": "locked directory", "time": time.time() + 1}),
            encoding="utf-8",
        )
        if phase:
            (tmp_path / "updates/transaction.json").write_text(json.dumps({"phase": phase}), encoding="utf-8")
        raise RuntimeError("installer exit code 1")

    monkeypatch.setattr(updater, "elevate_and_wait", fail)
    monkeypatch.setattr(updater, "restart_application", lambda root: calls.append(root))
    with pytest.raises(RuntimeError, match="locked directory"):
        updater.main()
    assert calls == ([tmp_path] if phase in {None, "rolled_back"} else [])


def test_writable_user_installation_does_not_request_uac(monkeypatch, tmp_path):
    receipt = prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(updater, "requires_elevation", lambda root: False)
    updater.sys.argv.append("--recover")
    calls = []
    monkeypatch.setattr(updater, "elevate_and_wait", lambda *args: pytest.fail("must not request UAC"))
    monkeypatch.setattr(updater, "recover", lambda root: calls.append("user transaction"))
    monkeypatch.setattr(updater, "restart_application", lambda root: calls.append("normal restart"))
    updater.main()
    assert calls == ["user transaction", "normal restart"]
    assert json.loads(receipt.read_text(encoding="utf-8")) == {"state": "accepted", "elevated": False}


def test_writable_probe_does_not_leave_files(tmp_path):
    assert not updater.requires_elevation(tmp_path)
    assert list(tmp_path.iterdir()) == []
