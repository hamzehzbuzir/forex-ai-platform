"""Supervisor tests. Every child is a throwaway `python -c` process in a
temp dir - nothing here starts the real runner, MT5 or the network."""

from __future__ import annotations

import itertools
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.services.runner_heartbeat import pid_alive
from scripts import runner_supervisor
from scripts.runner_supervisor import (
    Supervisor,
    SupervisorConfig,
    backoff_delay,
    consecutive_failures,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]

CRASHING_CHILD = "import sys; print('dummy child crashing', flush=True); sys.exit(1)"
SLEEPING_CHILD = "import time; print('dummy child sleeping', flush=True); time.sleep(120)"
# Beats exactly once through the env var the supervisor exports, then hangs.
BEAT_ONCE_THEN_HANG_CHILD = (
    "import json, os, time\n"
    "path = os.environ['FOREXAI_RUNNER_HEARTBEAT_PATH']\n"
    "with open(path, 'w', encoding='utf-8') as handle:\n"
    "    json.dump({'unix_time': time.time(), 'pid': os.getpid(), 'loop_count': 1}, handle)\n"
    "print('beat once, now hanging', flush=True)\n"
    "time.sleep(120)\n"
)
# A healthy runner: beats through the real heartbeat writer until killed.
BEATING_CHILD = (
    "import time\n"
    "from app.services.runner_heartbeat import RunnerHeartbeat\n"
    "heartbeat = RunnerHeartbeat()\n"
    "print('dummy child beating', flush=True)\n"
    "while True:\n"
    "    heartbeat.beat()\n"
    "    time.sleep(0.05)\n"
)


def _config(tmp_path: Path, code: str, **overrides) -> SupervisorConfig:
    values = {
        "command": [sys.executable, "-c", code],
        "cwd": tmp_path,
        "log_file": tmp_path / "logs" / "supervisor.log",
        "heartbeat_file": None,
        "backoff_base": 0.05,
        "backoff_cap": 0.2,
        "poll_interval": 0.05,
        "console": False,
    }
    values.update(overrides)
    return SupervisorConfig(**values)


def _log(config: SupervisorConfig) -> str:
    return config.log_file.read_text(encoding="utf-8")


def _started_pids(log_text: str) -> list[int]:
    return [int(pid) for pid in re.findall(r"runner started \(pid (\d+)\)", log_text)]


def _wait_for(predicate, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_backoff_doubles_from_base_and_stops_at_the_cap():
    delays = [backoff_delay(n, base=5, cap=300) for n in range(0, 10)]

    assert delays == [0.0, 5, 10, 20, 40, 80, 160, 300, 300, 300]
    # Huge failure counts must not overflow.
    assert backoff_delay(10_000, base=5, cap=300) == 300


def test_a_long_stable_run_resets_the_failure_count():
    assert consecutive_failures(0, ran_seconds=1, stable_after=600) == 1
    assert consecutive_failures(4, ran_seconds=30, stable_after=600) == 5
    assert consecutive_failures(4, ran_seconds=601, stable_after=600) == 1


def test_supervisor_restarts_a_crashing_child_with_growing_backoff(tmp_path):
    config = _config(tmp_path, CRASHING_CHILD, max_restarts=3)
    supervisor = Supervisor(config)

    assert supervisor.run() == runner_supervisor.EXIT_GAVE_UP
    assert supervisor.restarts == 3

    log = _log(config)
    assert log.count("runner exited with code 1") == 4
    assert log.count("[runner] dummy child crashing") == 4
    assert re.findall(r"restart #\d+ in ([\d.]+)s", log) == ["0.05", "0.1", "0.2"]
    assert "giving up after 3 restart(s)" in log
    assert len(set(_started_pids(log))) == 4


def test_supervisor_keeps_going_when_the_command_cannot_start(tmp_path):
    config = _config(tmp_path, "", max_restarts=1)
    config.command = [str(tmp_path / "no-such-runner.exe")]

    assert Supervisor(config).run() == runner_supervisor.EXIT_GAVE_UP
    assert _log(config).count("could not start the runner") == 2


def test_supervisor_kills_and_restarts_a_child_whose_heartbeat_goes_stale(tmp_path):
    heartbeat_file = tmp_path / "heartbeat.json"
    config = _config(
        tmp_path,
        BEAT_ONCE_THEN_HANG_CHILD,
        heartbeat_file=heartbeat_file,
        stale_after=0.5,
        startup_grace=30,
        max_restarts=1,
    )

    assert Supervisor(config).run() == runner_supervisor.EXIT_GAVE_UP

    log = _log(config)
    assert log.count("[runner] beat once, now hanging") == 2
    assert len(re.findall(r"runner looks hung: heartbeat is \d+s old", log)) == 2
    pids = _started_pids(log)
    assert len(pids) == 2
    assert not any(pid_alive(pid) for pid in pids)


def test_supervisor_kills_a_child_that_never_beats_after_the_startup_grace(tmp_path):
    config = _config(
        tmp_path,
        SLEEPING_CHILD,
        heartbeat_file=tmp_path / "heartbeat.json",
        startup_grace=0.5,
        max_restarts=0,
    )

    assert Supervisor(config).run() == runner_supervisor.EXIT_GAVE_UP

    log = _log(config)
    assert "runner looks hung: no heartbeat" in log
    assert not pid_alive(_started_pids(log)[0])


def _close_log(supervisor: Supervisor) -> None:
    for handler in list(supervisor.log.handlers):
        handler.close()
        supervisor.log.removeHandler(handler)


def test_one_unreadable_heartbeat_read_does_not_get_a_healthy_runner_killed(
    tmp_path, monkeypatch
):
    config = _config(
        tmp_path,
        "",
        heartbeat_file=tmp_path / "heartbeat.json",
        stale_after=600,
        startup_grace=10,
    )
    supervisor = Supervisor(config)
    started = time.time() - 100  # long past the startup grace
    beat = {"unix_time": time.time() - 5}
    reads = iter([beat, None, None, beat])
    monkeypatch.setattr(runner_supervisor, "read_heartbeat", lambda path: next(reads))

    try:
        assert [supervisor._heartbeat_problem(started) for _ in range(4)] == [None] * 4
    finally:
        _close_log(supervisor)


def test_a_heartbeat_that_stays_unreadable_still_goes_stale(tmp_path, monkeypatch):
    config = _config(
        tmp_path,
        "",
        heartbeat_file=tmp_path / "heartbeat.json",
        stale_after=0.3,
        startup_grace=0.1,
    )
    supervisor = Supervisor(config)
    started = time.time() - 100
    beat_at = time.time()
    reads = iter([{"unix_time": beat_at}, None, None])
    monkeypatch.setattr(runner_supervisor, "read_heartbeat", lambda path: next(reads))

    try:
        assert supervisor._heartbeat_problem(started) is None
        time.sleep(0.5)
        assert re.fullmatch(
            r"heartbeat is \d+s old \(limit 0.3s\)",
            supervisor._heartbeat_problem(started),
        )
        # The remembered beat belongs to the old child: one started after it
        # never counts it.
        assert supervisor._heartbeat_problem(beat_at + 0.1).startswith("no heartbeat")
    finally:
        _close_log(supervisor)


def test_supervisor_leaves_a_beating_child_alone_when_reads_keep_failing(
    tmp_path, monkeypatch
):
    real_read_heartbeat = runner_supervisor.read_heartbeat
    reads = itertools.count()
    # Every other poll fails, as a read overlapping the writer's os.replace can.
    monkeypatch.setattr(
        runner_supervisor,
        "read_heartbeat",
        lambda path: None if next(reads) % 2 else real_read_heartbeat(path),
    )
    config = _config(
        tmp_path,
        BEATING_CHILD,
        cwd=BACKEND_DIR,
        heartbeat_file=tmp_path / "heartbeat.json",
        stale_after=5,
        startup_grace=1,
    )
    supervisor = Supervisor(config)
    thread = threading.Thread(target=supervisor.run)
    thread.start()

    try:
        assert _wait_for(lambda: "dummy child beating" in _log(config))
        time.sleep(config.startup_grace + 1.5)
    finally:
        supervisor.request_stop("test asked to stop")
        thread.join(timeout=20)

    log = _log(config)
    assert next(reads) > 20
    assert "looks hung" not in log
    assert len(_started_pids(log)) == 1
    assert "stopped cleanly (test asked to stop)" in log


@pytest.mark.skipif(os.name != "nt", reason="only Windows refuses to rename an open file")
def test_log_lines_survive_a_rollover_blocked_by_another_open_handle(tmp_path):
    config = _config(
        tmp_path,
        "for i in range(50): print('line', i, flush=True)",
        max_restarts=0,
        log_max_bytes=1000,
        log_backups=3,
    )
    log_file = config.log_file
    log_file.parent.mkdir(parents=True)
    log_file.write_text("x" * 2000 + "\n", encoding="utf-8")
    for n in (1, 2):
        Path(f"{log_file}.{n}").write_text(f"old backup {n}\n", encoding="utf-8")

    # A plain open() shares read/write but not delete, like many editors,
    # backup tools and scanners: renaming the log fails while it is held.
    with open(log_file, "rb"):
        assert Supervisor(config).run() == runner_supervisor.EXIT_GAVE_UP

    log = _log(config)
    assert log.count("[runner] line") == 50
    assert "giving up after 0 restart(s)" in log
    assert Path(f"{log_file}.1").read_text("utf-8") == "old backup 1\n"
    assert Path(f"{log_file}.2").read_text("utf-8") == "old backup 2\n"

    # Once the handle is gone the next record rotates, losing nothing.
    config.command = [sys.executable, "-c", "print('after release', flush=True)"]
    config.log_max_bytes = 2000  # the held-open log is past this; one run stays under it
    assert Supervisor(config).run() == runner_supervisor.EXIT_GAVE_UP

    assert "[runner] after release" in _log(config)
    assert Path(f"{log_file}.1").read_text("utf-8").count("[runner] line") == 50
    assert Path(f"{log_file}.2").read_text("utf-8") == "old backup 1\n"
    assert Path(f"{log_file}.3").read_text("utf-8") == "old backup 2\n"
    assert not Path(f"{log_file}.rotating").exists()


def test_supervisor_stops_cleanly_and_takes_the_child_with_it(tmp_path):
    config = _config(tmp_path, SLEEPING_CHILD)
    supervisor = Supervisor(config)
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(supervisor.run()))
    thread.start()

    assert _wait_for(lambda: "dummy child sleeping" in _log(config))
    child_pid = _started_pids(_log(config))[0]
    assert pid_alive(child_pid)

    supervisor.request_stop("test asked to stop")
    thread.join(timeout=20)

    assert not thread.is_alive()
    assert result == [runner_supervisor.EXIT_STOPPED]
    assert not pid_alive(child_pid)
    log = _log(config)
    assert "stopped cleanly (test asked to stop)" in log
    assert "restart #" not in log


def test_dry_run_prints_the_plan_and_starts_nothing(tmp_path, capsys):
    log_file = tmp_path / "logs" / "supervisor.log"

    assert runner_supervisor.main(["--dry-run", "--log-file", str(log_file)]) == 0

    output = capsys.readouterr().out
    assert output.startswith("DRY RUN - nothing is started.")
    assert "run-demo-worker-autostart.ps1" in output
    assert "default.json" in output
    assert not log_file.exists()


def test_command_override_needs_a_command(capsys):
    with pytest.raises(SystemExit):
        runner_supervisor.main(["--command"])


def _supervisor_process(tmp_path: Path, *args: str, **popen_options) -> subprocess.Popen:
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "scripts.runner_supervisor",
            "--cwd",
            str(tmp_path),
            "--log-file",
            str(tmp_path / "supervisor.log"),
            *args,
        ],
        cwd=str(BACKEND_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **popen_options,
    )


def test_real_supervisor_process_restarts_a_dummy_child_that_exits_1(tmp_path):
    process = _supervisor_process(
        tmp_path,
        "--no-heartbeat",
        "--backoff-base",
        "0.1",
        "--max-restarts",
        "2",
        "--poll-interval",
        "0.05",
        "--command",
        sys.executable,
        "-c",
        "import sys; sys.exit(1)",
    )

    assert process.wait(timeout=60) == runner_supervisor.EXIT_GAVE_UP

    log = (tmp_path / "supervisor.log").read_text(encoding="utf-8")
    assert log.count("runner exited with code 1") == 3
    assert re.findall(r"restart #\d+ in ([\d.]+)s", log) == ["0.1", "0.2"]


@pytest.mark.skipif(os.name != "nt", reason="Ctrl-Break and job objects are Windows-only")
def test_real_supervisor_process_stops_cleanly_on_ctrl_break(tmp_path):
    process = _supervisor_process(
        tmp_path,
        "--no-heartbeat",
        "--command",
        sys.executable,
        "-c",
        SLEEPING_CHILD,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    log_file = tmp_path / "supervisor.log"

    try:
        assert _wait_for(
            lambda: log_file.exists() and "dummy child sleeping" in log_file.read_text("utf-8")
        )
        child_pid = _started_pids(log_file.read_text("utf-8"))[0]

        try:
            os.kill(process.pid, signal.CTRL_BREAK_EVENT)
        except OSError as exc:  # no console attached to this test run
            pytest.skip(f"cannot send Ctrl-Break here: {exc}")

        assert process.wait(timeout=30) == runner_supervisor.EXIT_STOPPED
    finally:
        if process.poll() is None:
            process.kill()

    assert "stopped cleanly (signal SIGBREAK)" in log_file.read_text("utf-8")
    assert not pid_alive(child_pid)


@pytest.mark.skipif(os.name != "nt", reason="job objects are Windows-only")
def test_killing_the_supervisor_never_leaves_an_orphaned_child(tmp_path):
    process = _supervisor_process(
        tmp_path,
        "--no-heartbeat",
        "--command",
        sys.executable,
        "-c",
        SLEEPING_CHILD,
    )
    log_file = tmp_path / "supervisor.log"

    try:
        assert _wait_for(
            lambda: log_file.exists() and "dummy child sleeping" in log_file.read_text("utf-8")
        )
        child_pid = _started_pids(log_file.read_text("utf-8"))[0]
        assert pid_alive(child_pid)

        # Same as Stop-ScheduledTask / Task Manager: no chance to clean up.
        process.kill()
        process.wait(timeout=10)
    finally:
        if process.poll() is None:
            process.kill()

    assert _wait_for(lambda: not pid_alive(child_pid), timeout=10)


@pytest.mark.skipif(os.name != "nt", reason="named mutexes are Windows-only")
def test_a_second_supervisor_for_the_same_log_exits_without_starting_a_child(tmp_path):
    config = _config(tmp_path, SLEEPING_CHILD)

    with runner_supervisor._single_instance_mutex(config):
        code = runner_supervisor.main(
            [
                "--cwd",
                str(tmp_path),
                "--log-file",
                str(config.log_file),
                "--no-heartbeat",
                "--command",
                sys.executable,
                "-c",
                SLEEPING_CHILD,
            ]
        )

    assert code == runner_supervisor.EXIT_STOPPED
    log = _log(config)
    assert "another supervisor is already running" in log
    assert "runner started" not in log
