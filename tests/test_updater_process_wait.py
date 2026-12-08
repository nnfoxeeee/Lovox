from pathlib import Path

import psutil
import pytest

from updater import process_wait


def test_wait_uses_identity_polling_when_synchronize_access_is_denied(monkeypatch, tmp_path):
    class Process:
        def create_time(self):
            return 123

        def exe(self):
            return str(tmp_path / "app/Lovox.exe")

        def wait(self, *args, **kwargs):
            raise psutil.AccessDenied(123)

        def is_running(self):
            return next(states)

    states = iter([True, True, False])
    monkeypatch.setattr(process_wait.psutil, "Process", lambda pid: Process())
    monkeypatch.setattr(process_wait.time, "sleep", lambda seconds: None)
    process_wait.wait_for_application(tmp_path, [123, 123])


def test_wait_does_not_ignore_persistent_access_denied(monkeypatch, tmp_path):
    class Process:
        def create_time(self):
            raise psutil.AccessDenied(123)

        def is_running(self):
            raise psutil.AccessDenied(123)

    monkeypatch.setattr(process_wait.psutil, "Process", lambda pid: Process())
    with pytest.raises(RuntimeError, match="Закройте Lovox"):
        process_wait.wait_for_application(tmp_path, [123], timeout=0)


def test_wait_ignores_processes_outside_application(monkeypatch, tmp_path):
    class Process:
        def create_time(self):
            return 123

        def exe(self):
            return str(tmp_path / "other/application.exe")

        def is_running(self):
            pytest.fail("must not wait for unrelated processes")

    monkeypatch.setattr(process_wait.psutil, "Process", lambda pid: Process())
    process_wait.wait_for_application(Path(tmp_path), [123])
