from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.services import runner_heartbeat
from app.services.runner_heartbeat import (
    HEARTBEAT_PATH_ENV,
    RunnerHeartbeat,
    check_heartbeat,
    default_heartbeat_path,
    pid_alive,
    read_heartbeat,
)
from scripts import check_runner_heartbeat

BACKEND_DIR = Path(__file__).resolve().parents[1]


class _Clock:
    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_beat_writes_timestamp_pid_and_loop_count(tmp_path):
    clock = _Clock()
    path = tmp_path / "hb" / "default.json"
    heartbeat = RunnerHeartbeat(path, clock=clock)

    assert heartbeat.beat() is True
    clock.now += 10
    assert heartbeat.beat() is True

    data = read_heartbeat(path)
    assert data["pid"] == os.getpid()
    assert data["loop_count"] == 2
    assert data["unix_time"] == clock.now
    assert data["timestamp"].startswith("2027-01-15T")
    assert data["last_error"] is None
    # The atomic write leaves no temp file behind.
    assert sorted(p.name for p in path.parent.iterdir()) == ["default.json"]


def test_last_error_is_reported_by_following_beats_and_truncated(tmp_path):
    path = tmp_path / "default.json"
    heartbeat = RunnerHeartbeat(path, clock=_Clock())

    heartbeat.record_error(ValueError("watcher lost the terminal"))
    heartbeat.beat()
    assert read_heartbeat(path)["last_error"] == "ValueError: watcher lost the terminal"

    heartbeat.record_error("x" * 2000)
    heartbeat.beat()
    data = read_heartbeat(path)
    assert len(data["last_error"]) == 500
    assert data["last_error_at"] is not None


def test_fresh_heartbeat_is_alive_and_old_one_is_stale(tmp_path):
    clock = _Clock()
    path = tmp_path / "default.json"
    RunnerHeartbeat(path, clock=clock).beat()

    fresh = check_heartbeat(path, max_age_seconds=600, now=clock.now + 30)
    assert fresh.alive is True
    assert fresh.age_seconds == 30

    stale = check_heartbeat(path, max_age_seconds=600, now=clock.now + 601)
    assert stale.alive is False
    assert "stale" in stale.reason
    assert stale.age_seconds == 601


def test_missing_or_garbage_heartbeat_is_dead(tmp_path):
    missing = check_heartbeat(tmp_path / "nope.json")
    assert missing.alive is False
    assert missing.heartbeat is None

    garbage = tmp_path / "garbage.json"
    garbage.write_text("{not json", encoding="utf-8")
    assert read_heartbeat(garbage) is None
    assert check_heartbeat(garbage).alive is False

    no_time = tmp_path / "no_time.json"
    no_time.write_text(json.dumps({"pid": 1}), encoding="utf-8")
    assert check_heartbeat(no_time).reason == "heartbeat has no timestamp"


def test_a_read_that_collides_with_the_writer_is_retried(tmp_path, monkeypatch, capsys):
    path = tmp_path / "default.json"
    RunnerHeartbeat(path).beat()
    real_read_text = runner_heartbeat.Path.read_text
    calls = []

    # Every first try fails the way a read overlapping os.replace does on Windows.
    def collides_once(self, *args, **kwargs):
        calls.append(self)
        if len(calls) % 2:
            raise PermissionError(13, "Access is denied", str(self))
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(runner_heartbeat.Path, "read_text", collides_once)

    assert read_heartbeat(path, retry_delay=0)["loop_count"] == 1
    assert check_heartbeat(path).alive is True
    assert check_runner_heartbeat.main(["--path", str(path)]) == 0
    assert capsys.readouterr().out.startswith("ALIVE")
    assert len(calls) == 6


def test_a_file_that_stays_unreadable_gives_up_after_the_retries(tmp_path, monkeypatch):
    path = tmp_path / "default.json"
    RunnerHeartbeat(path).beat()
    calls = []

    def always_denied(self, *args, **kwargs):
        calls.append(self)
        raise PermissionError(13, "Access is denied", str(self))

    monkeypatch.setattr(runner_heartbeat.Path, "read_text", always_denied)

    assert read_heartbeat(path, attempts=3, retry_delay=0) is None
    assert len(calls) == 3


@pytest.mark.skipif(os.name != "nt", reason="only Windows fails a read during os.replace")
def test_reads_never_fail_while_another_process_keeps_beating(tmp_path):
    path = tmp_path / "default.json"
    RunnerHeartbeat(path).beat()
    writer = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys, time\n"
            "from app.services.runner_heartbeat import RunnerHeartbeat\n"
            "heartbeat = RunnerHeartbeat(sys.argv[1])\n"
            "end = time.time() + 3\n"
            "while time.time() < end:\n"
            "    heartbeat.beat()\n"
            "    time.sleep(0.001)\n",
            str(path),
        ],
        cwd=str(BACKEND_DIR),
    )

    failed_reads = 0
    try:
        while writer.poll() is None:
            if read_heartbeat(path) is None:
                failed_reads += 1
    finally:
        writer.wait(timeout=30)

    assert writer.returncode == 0
    assert failed_reads == 0


def test_fresh_heartbeat_of_a_dead_process_is_dead(tmp_path):
    dead_pid = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_pid.wait()

    path = tmp_path / "default.json"
    heartbeat = RunnerHeartbeat(path)
    heartbeat.pid = dead_pid.pid
    heartbeat.beat()

    status = check_heartbeat(path)
    assert status.alive is False
    assert status.reason == f"process {dead_pid.pid} is gone"


def test_beat_never_raises_even_when_the_file_cannot_be_written(tmp_path):
    blocked = tmp_path / "is_a_directory.json"
    blocked.mkdir()

    heartbeat = RunnerHeartbeat(blocked)

    assert heartbeat.beat() is False
    assert heartbeat.loop_count == 1


def test_default_path_follows_override_then_account_slot(monkeypatch, tmp_path):
    monkeypatch.delenv(HEARTBEAT_PATH_ENV, raising=False)
    monkeypatch.delenv("AI_MT5_ACCOUNT_ID", raising=False)
    assert default_heartbeat_path() == runner_heartbeat.HEARTBEAT_DIR / "default.json"

    monkeypatch.setenv("AI_MT5_ACCOUNT_ID", "acct-42")
    assert default_heartbeat_path() == runner_heartbeat.HEARTBEAT_DIR / "acct-42.json"

    monkeypatch.setenv(HEARTBEAT_PATH_ENV, str(tmp_path / "custom.json"))
    assert default_heartbeat_path() == tmp_path / "custom.json"


def test_pid_alive_tells_running_from_finished_processes():
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait()

    assert pid_alive(os.getpid()) is True
    assert pid_alive(finished.pid) is False
    assert pid_alive(0) is False


def test_check_script_prints_alive_or_dead_with_exit_codes(tmp_path, capsys):
    path = tmp_path / "default.json"

    assert check_runner_heartbeat.main(["--path", str(path)]) == 2
    assert capsys.readouterr().out.startswith("DEAD | age=unknown | reason=no heartbeat file")

    RunnerHeartbeat(path).beat()
    assert check_runner_heartbeat.main(["--path", str(path)]) == 0
    output = capsys.readouterr().out
    assert output.startswith("ALIVE | age=0s")
    assert f"pid={os.getpid()}" in output
    assert "loops=1" in output

    data = read_heartbeat(path)
    data["unix_time"] -= 3 * 3600
    path.write_text(json.dumps(data), encoding="utf-8")
    assert check_runner_heartbeat.main(["--path", str(path), "--max-age", "60"]) == 1
    assert capsys.readouterr().out.startswith("DEAD | age=3h00m | reason=heartbeat is stale")


def test_runner_main_loop_beats_and_reports_errors():
    from scripts import ai_demo_learning_runner

    source = inspect.getsource(ai_demo_learning_runner.run_live)

    assert "heartbeat = RunnerHeartbeat()" in source
    assert source.index("while True:") < source.index("heartbeat.beat()")
    assert source.count("heartbeat.record_error(") == 2
