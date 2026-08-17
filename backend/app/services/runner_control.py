"""Start/stop control for the local AI demo-learning runner process.

This only makes sense when the FastAPI backend itself is running on the
same Windows machine as the MetaTrader5 terminal (the local dev/desktop
deployment) - the exact same constraint that already applies to
MT5_CONNECTOR_MODE=real. On the cloud (Render) deployment there is no
MT5 terminal and no runner script alongside the API process, so start/stop
there will simply fail with a clear error rather than doing anything
unsafe.

The runner is a long-lived, detached OS process (not a request/response
call), so this module only ever tracks a PID file - it does not try to
own the process's lifecycle beyond starting or killing it.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BACKEND_DIR / "data"
LOGS_DIR = BACKEND_DIR / "logs"
PID_FILE = DATA_DIR / "runner_ui.pid"
ENV_FILE = BACKEND_DIR / ".env.production-worker"

REQUIRED_ENV_FLAGS = (
    "ALLOW_DEMO_ORDERS",
    "ALLOW_RESEARCH_DEMO_STRATEGIES",
)


class RunnerControlError(Exception):
    """Raised for any condition that prevents starting/stopping the runner."""


@dataclass(frozen=True)
class RunnerStatus:
    running: bool
    pid: int | None
    log_file: str | None


def _venv_python() -> Path:
    if sys.platform == "win32":
        candidate = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
    else:
        candidate = BACKEND_DIR / ".venv" / "bin" / "python"

    if not candidate.exists():
        raise RunnerControlError(
            "Backend virtual environment not found at "
            f"{candidate}. Run the project setup script first."
        )

    return candidate


def _pid_alive(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            import os

            os.kill(pid, 0)
        except OSError:
            return False
        else:
            return True

    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError:
        return False

    return str(pid) in result.stdout


def _read_pid_file() -> tuple[int | None, str | None]:
    if not PID_FILE.exists():
        return None, None

    try:
        raw = PID_FILE.read_text(encoding="utf-8").strip()
        pid_str, _, log_path = raw.partition("|")
        return int(pid_str), (log_path or None)
    except (ValueError, OSError):
        return None, None


def get_status() -> RunnerStatus:
    pid, log_file = _read_pid_file()

    if pid is None:
        return RunnerStatus(running=False, pid=None, log_file=None)

    if not _pid_alive(pid):
        # Stale PID file from a crashed/killed process - clean it up so
        # status doesn't keep reporting a phantom "running" state.
        PID_FILE.unlink(missing_ok=True)
        return RunnerStatus(running=False, pid=None, log_file=None)

    return RunnerStatus(running=True, pid=pid, log_file=log_file)


def _load_worker_env() -> dict[str, str]:
    if not ENV_FILE.exists():
        raise RunnerControlError(
            f"{ENV_FILE.name} is missing. Create it with DATABASE_URL, "
            "APP_ENCRYPTION_KEY, ALLOW_DEMO_ORDERS, and "
            "ALLOW_RESEARCH_DEMO_STRATEGIES before starting the runner."
        )

    values: dict[str, str] = {}

    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()

        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue

        key, _, value = stripped.partition("=")
        values[key.strip()] = value.strip().strip('"')

    missing = [
        flag
        for flag in REQUIRED_ENV_FLAGS
        if values.get(flag, "").lower() not in {"1", "true", "yes", "on"}
    ]

    if missing:
        raise RunnerControlError(
            "Cannot start: "
            + ", ".join(missing)
            + f" must be set to true in {ENV_FILE.name} first. "
            "These are deliberate safety gates, not a bug."
        )

    return values


def start_runner(*, account_id: str | None = None) -> RunnerStatus:
    current = get_status()

    if current.running:
        raise RunnerControlError(
            f"Runner is already running (PID {current.pid})."
        )

    python_exe = _venv_python()
    worker_env = _load_worker_env()

    import os

    env = os.environ.copy()
    env.update(worker_env)
    env["DEBUG"] = "false"
    # Stdout is fully block-buffered (not line-buffered) once it's
    # redirected to a file instead of an interactive console, so without
    # this the runner's log file stays empty for a long time even though
    # the process is alive and working - it just hasn't filled its
    # buffer yet. Force unbuffered output so the UI's log tail is live.
    env["PYTHONUNBUFFERED"] = "1"

    if account_id:
        env["AI_MT5_ACCOUNT_ID"] = account_id

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    # Atomically claim the PID file as a start-lock. The `current.running`
    # check above and the Popen() call below are otherwise two separate
    # steps with a gap between them - two /runner/start calls arriving
    # close together could both pass the check and each spawn their own
    # runner process against the same MT5 account. O_CREAT|O_EXCL is an
    # atomic "create only if absent" at the OS level, so only one caller
    # can ever win this race; the other gets FileExistsError immediately.
    try:
        lock_fd = os.open(str(PID_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RunnerControlError(
            "Runner start is already in progress, or a stale lock file "
            f"exists at {PID_FILE}."
        ) from exc

    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    log_path = LOGS_DIR / f"runner-ui-{timestamp}.log"

    creationflags = 0
    if sys.platform == "win32":
        creationflags = (
            subprocess.CREATE_NEW_PROCESS_GROUP
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )

    try:
        with open(log_path, "ab") as log_file:
            process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
                [
                    str(python_exe),
                    "-m",
                    "scripts.ai_demo_learning_runner",
                ],
                cwd=str(BACKEND_DIR),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
    except Exception:
        # Release the lock we just claimed - a failed spawn must not
        # leave a stale lock file blocking every future start attempt.
        os.close(lock_fd)
        PID_FILE.unlink(missing_ok=True)
        raise

    with os.fdopen(lock_fd, "w", encoding="utf-8") as pid_handle:
        pid_handle.write(f"{process.pid}|{log_path}")

    return RunnerStatus(
        running=True,
        pid=process.pid,
        log_file=str(log_path),
    )


def stop_runner() -> None:
    status = get_status()

    if not status.running or status.pid is None:
        PID_FILE.unlink(missing_ok=True)
        raise RunnerControlError("Runner is not running.")

    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(status.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        import os
        import signal

        try:
            os.kill(status.pid, signal.SIGTERM)
        except OSError:
            pass

    PID_FILE.unlink(missing_ok=True)
