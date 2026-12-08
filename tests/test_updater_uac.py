import json
from pathlib import Path

import pytest

from updater import main as updater
from updater.windows_uac import UacCancelled


def prepare(monkeypatch, tmp_path):
    receipt = tmp_path / "launch.json"
    monkeypatch.setattr(updater.sys, "frozen", True, raising=False)
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater.sys, "executable", str(tmp_path / "staged/updater.exe"))
    monkeypatch.setitem(updater.BRAND, "update_public_key", "test-key")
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
