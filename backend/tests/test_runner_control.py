from __future__ import annotations

import subprocess

import pytest

from app.services import runner_control


class _FakeProcess:
    def __init__(self, pid: int = 424242):
        self.pid = pid


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_control, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(runner_control, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(runner_control, "PID_FILE", tmp_path / "data" / "runner_ui.pid")
    monkeypatch.setattr(runner_control, "ENV_FILE", tmp_path / ".env.production-worker")


@pytest.fixture(autouse=True)
def _bypass_venv_and_env(monkeypatch):
    monkeypatch.setattr(runner_control, "_venv_python", lambda: __import__("pathlib").Path("python"))
    monkeypatch.setattr(runner_control, "_load_worker_env", lambda: {})


def test_get_status_reports_not_running_when_no_pid_file():
    status = runner_control.get_status()
    assert status.running is False
    assert status.pid is None


def test_get_status_cleans_up_a_stale_pid_file(monkeypatch):
    runner_control.PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    runner_control.PID_FILE.write_text("999999|/tmp/somelog.log", encoding="utf-8")
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: False)

    status = runner_control.get_status()

    assert status.running is False
    assert not runner_control.PID_FILE.exists()


def test_get_status_reports_running_for_a_live_pid(monkeypatch):
    runner_control.PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    runner_control.PID_FILE.write_text("12345|/tmp/somelog.log", encoding="utf-8")
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)

    status = runner_control.get_status()

    assert status.running is True
    assert status.pid == 12345
    assert status.log_file == "/tmp/somelog.log"


def test_start_runner_writes_pid_file_and_returns_status(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=555))

    result = runner_control.start_runner()

    assert result.running is True
    assert result.pid == 555
    assert runner_control.PID_FILE.exists()
    content = runner_control.PID_FILE.read_text(encoding="utf-8")
    assert content.startswith("555|")


def test_start_runner_refuses_when_already_running(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=1))
    runner_control.start_runner()
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)

    with pytest.raises(runner_control.RunnerControlError, match="already running"):
        runner_control.start_runner()


def test_start_runner_race_second_caller_sees_existing_lock_file(monkeypatch):
    """Regression: two concurrent start calls must never both spawn a
    process. Simulate the race by pre-creating the PID file exactly as the
    first caller's O_CREAT|O_EXCL claim would, before the second call runs.
    """
    runner_control.DATA_DIR.mkdir(parents=True, exist_ok=True)
    runner_control.PID_FILE.write_bytes(b"")  # first caller already claimed the lock

    popen_calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: popen_calls.append(1) or _FakeProcess())

    with pytest.raises(runner_control.RunnerControlError, match="already in progress|stale lock"):
        runner_control.start_runner()

    assert popen_calls == [], "a second racing start() must never spawn a process"


def test_start_runner_cleans_up_lock_file_when_popen_fails(monkeypatch):
    def _boom(*args, **kwargs):
        raise OSError("simulated spawn failure")

    monkeypatch.setattr(subprocess, "Popen", _boom)

    with pytest.raises(OSError):
        runner_control.start_runner()

    assert not runner_control.PID_FILE.exists(), (
        "a failed spawn must release the lock, not leave a stale PID file "
        "blocking every future start attempt"
    )


def test_start_runner_passes_account_id_through_env(monkeypatch):
    captured_env = {}

    def _fake_popen(*args, **kwargs):
        captured_env.update(kwargs["env"])
        return _FakeProcess(pid=77)

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)

    runner_control.start_runner(account_id="acct-123")

    assert captured_env["AI_MT5_ACCOUNT_ID"] == "acct-123"


def test_stop_runner_raises_when_not_running():
    with pytest.raises(runner_control.RunnerControlError, match="not running"):
        runner_control.stop_runner()


def test_stop_runner_kills_process_and_clears_pid_file(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=888))
    runner_control.start_runner()
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)

    killed_pids = []
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: killed_pids.append(cmd) or subprocess.CompletedProcess(cmd, 0),
    )

    runner_control.stop_runner()

    assert not runner_control.PID_FILE.exists()
    assert any("888" in str(part) for cmd in killed_pids for part in cmd)
