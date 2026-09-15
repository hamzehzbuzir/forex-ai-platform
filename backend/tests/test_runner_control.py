from __future__ import annotations

import subprocess

import pytest

from app.services import runner_control

_REAL_LOAD_WORKER_ENV = runner_control._load_worker_env


class _FakeProcess:
    def __init__(self, pid: int = 424242):
        self.pid = pid


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_control, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(runner_control, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(runner_control, "PID_DIR", tmp_path / "data" / "runner_pids")
    monkeypatch.setattr(runner_control, "ENV_FILE", tmp_path / ".env.production-worker")


@pytest.fixture(autouse=True)
def _bypass_venv_and_env(monkeypatch):
    monkeypatch.setattr(runner_control, "_venv_python", lambda: __import__("pathlib").Path("python"))
    monkeypatch.setattr(runner_control, "_load_worker_env", lambda: {})


def test_worker_env_does_not_force_research_mode():
    # Requiring ALLOW_RESEARCH_DEMO_STRATEGIES=true made every worker waive
    # the demo-approval gate, so retired strategies kept placing orders.
    runner_control.ENV_FILE.write_text(
        "DATABASE_URL=postgresql://x\nAPP_ENCRYPTION_KEY=k\nALLOW_DEMO_ORDERS=true\n",
        encoding="utf-8",
    )

    values = _REAL_LOAD_WORKER_ENV()

    assert values["ALLOW_DEMO_ORDERS"] == "true"
    assert "ALLOW_RESEARCH_DEMO_STRATEGIES" not in values


def test_worker_env_still_requires_the_demo_orders_kill_switch():
    runner_control.ENV_FILE.write_text(
        "DATABASE_URL=postgresql://x\nAPP_ENCRYPTION_KEY=k\n",
        encoding="utf-8",
    )

    with pytest.raises(runner_control.RunnerControlError, match="ALLOW_DEMO_ORDERS"):
        _REAL_LOAD_WORKER_ENV()


def test_get_status_reports_not_running_when_no_pid_file():
    status = runner_control.get_status()
    assert status.running is False
    assert status.pid is None
    assert status.account_id == "default"


def test_get_status_cleans_up_a_stale_pid_file(monkeypatch):
    pid_file = runner_control._pid_file(None)
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text("999999|/tmp/somelog.log|", encoding="utf-8")
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: False)

    status = runner_control.get_status()

    assert status.running is False
    assert not pid_file.exists()


def test_get_status_reports_running_for_a_live_pid(monkeypatch):
    pid_file = runner_control._pid_file(None)
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text("12345|/tmp/somelog.log|", encoding="utf-8")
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
    pid_file = runner_control._pid_file(None)
    assert pid_file.exists()
    content = pid_file.read_text(encoding="utf-8")
    assert content.startswith("555|")


def test_start_runner_refuses_when_already_running(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=1))
    runner_control.start_runner()
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)

    with pytest.raises(runner_control.RunnerControlError, match="already running"):
        runner_control.start_runner()


def test_start_runner_race_second_caller_sees_existing_lock_file(monkeypatch):
    """Regression: two concurrent start calls for the SAME account must
    never both spawn a process. Simulate the race by pre-creating the PID
    file exactly as the first caller's O_CREAT|O_EXCL claim would, before
    the second call runs.
    """
    pid_file = runner_control._pid_file(None)
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_bytes(b"")  # first caller already claimed the lock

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

    assert not runner_control._pid_file(None).exists(), (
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

    assert not runner_control._pid_file(None).exists()
    assert any("888" in str(part) for cmd in killed_pids for part in cmd)


# --- Multi-account behaviour -------------------------------------------------


def test_two_different_accounts_start_concurrently_without_contention(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=101))
    status_a = runner_control.start_runner(
        account_id="acct-a", terminal_path=r"C:\MT5\acct-a\terminal64.exe"
    )

    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=202))
    status_b = runner_control.start_runner(
        account_id="acct-b", terminal_path=r"C:\MT5\acct-b\terminal64.exe"
    )

    assert status_a.running is True
    assert status_b.running is True
    assert status_a.pid != status_b.pid
    assert runner_control._pid_file("acct-a") != runner_control._pid_file("acct-b")
    assert runner_control._pid_file("acct-a").exists()
    assert runner_control._pid_file("acct-b").exists()


def test_start_runner_rejects_same_terminal_path_as_another_running_account(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=301))
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)
    runner_control.start_runner(
        account_id="acct-a", terminal_path=r"C:\MT5\shared\terminal64.exe"
    )

    with pytest.raises(runner_control.RunnerControlError, match="already using terminal"):
        runner_control.start_runner(
            account_id="acct-b", terminal_path=r"C:\MT5\shared\terminal64.exe"
        )


def test_list_running_returns_only_live_accounts(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=401))
    runner_control.start_runner(
        account_id="acct-a", terminal_path=r"C:\MT5\acct-a\terminal64.exe"
    )
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=402))
    runner_control.start_runner(
        account_id="acct-b", terminal_path=r"C:\MT5\acct-b\terminal64.exe"
    )

    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: pid == 401)

    running = runner_control.list_running()

    assert {status.account_id for status in running} == {"acct-a"}


def test_stopping_one_account_does_not_affect_another(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=501))
    runner_control.start_runner(
        account_id="acct-a", terminal_path=r"C:\MT5\acct-a\terminal64.exe"
    )
    monkeypatch.setattr(runner_control, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProcess(pid=502))
    runner_control.start_runner(
        account_id="acct-b", terminal_path=r"C:\MT5\acct-b\terminal64.exe"
    )
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0))

    runner_control.stop_runner(account_id="acct-a")

    assert not runner_control._pid_file("acct-a").exists()
    assert runner_control.get_status(account_id="acct-b").running is True
