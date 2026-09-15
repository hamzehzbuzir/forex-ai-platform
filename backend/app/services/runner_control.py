"""Start/stop control for the local AI demo-learning runner process(es).

This only makes sense when the FastAPI backend itself is running on the
same Windows machine as the MetaTrader5 terminal(s) (the local dev/desktop
deployment) - the exact same constraint that already applies to
MT5_CONNECTOR_MODE=real. On the cloud (Render) deployment there is no
MT5 terminal and no runner script alongside the API process, so start/stop
there will simply fail with a clear error rather than doing anything
unsafe.

Each runner is a long-lived, detached OS process (not a request/response
call), so this module only ever tracks PID files - it does not try to
own a process's lifecycle beyond starting or killing it.

Multi-account: the official MetaTrader5 Python package binds one OS
process to one running terminal, so "one account" means "one process
attached to that account's own terminal instance". Every function below
is keyed by `account_id` (a plain string; `None` maps to a "default"
slot, preserving the original single-runner behaviour for accounts that
haven't been assigned their own terminal). Concurrently starting two
*different* accounts never contends with each other - each gets its own
PID file, log file, and O_CREAT|O_EXCL start-lock.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BACKEND_DIR / "data"
LOGS_DIR = BACKEND_DIR / "logs"
PID_DIR = DATA_DIR / "runner_pids"
ENV_FILE = BACKEND_DIR / ".env.production-worker"
DEFAULT_TERMINAL_PATH = r"C:\Program Files\MetaTrader 5\terminal64.exe"

# ALLOW_RESEARCH_DEMO_STRATEGIES used to be required here too, which forced
# every worker into research mode: retired strategies such as
# gold_scalp_video_strategy kept placing demo orders despite their
# RESEARCH status. It is now an explicit opt-in, never a start condition.
REQUIRED_ENV_FLAGS = (
    "ALLOW_DEMO_ORDERS",
)


class RunnerControlError(Exception):
    """Raised for any condition that prevents starting/stopping a runner."""


@dataclass(frozen=True)
class RunnerStatus:
    running: bool
    pid: int | None
    log_file: str | None
    account_id: str | None = None
    terminal_path: str | None = None


def _slot(account_id: str | None) -> str:
    """Filesystem-safe key for an account's PID file. `None` (no account
    configured) maps to a fixed "default" slot, preserving pre-multi-tenant
    behaviour for the one account that predates this feature.
    """

    return (account_id or "default").strip()


def _pid_file(account_id: str | None) -> Path:
    return PID_DIR / f"{_slot(account_id)}.pid"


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


def _read_pid_file(
    account_id: str | None,
) -> tuple[int | None, str | None, str | None]:
    pid_file = _pid_file(account_id)

    if not pid_file.exists():
        return None, None, None

    try:
        raw = pid_file.read_text(encoding="utf-8").strip()
        # Tolerate the pre-multi-tenant 2-part format ("pid|log_path")
        # for any file written before this change.
        pid_str, _, rest = raw.partition("|")
        log_path, _, terminal_path = rest.partition("|")
        return (
            int(pid_str),
            (log_path or None),
            (terminal_path or None),
        )
    except (ValueError, OSError):
        return None, None, None


def get_status(account_id: str | None = None) -> RunnerStatus:
    pid, log_file, terminal_path = _read_pid_file(account_id)

    if pid is None:
        return RunnerStatus(
            running=False,
            pid=None,
            log_file=None,
            account_id=_slot(account_id),
            terminal_path=None,
        )

    if not _pid_alive(pid):
        # Stale PID file from a crashed/killed process - clean it up so
        # status doesn't keep reporting a phantom "running" state.
        _pid_file(account_id).unlink(missing_ok=True)
        return RunnerStatus(
            running=False,
            pid=None,
            log_file=None,
            account_id=_slot(account_id),
            terminal_path=None,
        )

    return RunnerStatus(
        running=True,
        pid=pid,
        log_file=log_file,
        account_id=_slot(account_id),
        terminal_path=terminal_path,
    )


def list_running() -> list[RunnerStatus]:
    """All currently-running runner processes across every account slot.
    Also opportunistically cleans up any stale PID files it encounters,
    via get_status()'s existing side effect.
    """

    PID_DIR.mkdir(parents=True, exist_ok=True)

    statuses = (
        get_status(path.stem)
        for path in sorted(PID_DIR.glob("*.pid"))
    )

    return [status for status in statuses if status.running]


def _load_worker_env() -> dict[str, str]:
    if not ENV_FILE.exists():
        raise RunnerControlError(
            f"{ENV_FILE.name} is missing. Create it with DATABASE_URL, "
            "APP_ENCRYPTION_KEY and ALLOW_DEMO_ORDERS before starting "
            "the runner."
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


def start_runner(
    *,
    account_id: str | None = None,
    terminal_path: str | None = None,
) -> RunnerStatus:
    current = get_status(account_id)

    if current.running:
        raise RunnerControlError(
            f"Runner is already running (PID {current.pid})."
        )

    effective_terminal_path = terminal_path or DEFAULT_TERMINAL_PATH

    # Two accounts can never share one MT5 terminal instance - the
    # official MetaTrader5 package binds one OS process to one running
    # terminal, so a second process pointed at the same terminal would
    # either fail to connect or silently steal the first account's
    # session. Reject the collision up front with a clear error instead
    # of letting it fail confusingly deep inside the child process.
    for other in list_running():
        if (
            other.account_id != _slot(account_id)
            and other.terminal_path == effective_terminal_path
        ):
            raise RunnerControlError(
                "Another running account "
                f"({other.account_id}) is already using terminal "
                f"{effective_terminal_path}."
            )

    python_exe = _venv_python()
    worker_env = _load_worker_env()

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

    # Only override when a dedicated terminal was configured - omitting
    # the env var entirely (rather than setting it to the default path)
    # lets the child process fall back to its own hardcoded default
    # identically to today, for the account that predates this feature.
    if terminal_path:
        env["MT5_TERMINAL_PATH"] = terminal_path

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    PID_DIR.mkdir(parents=True, exist_ok=True)

    pid_file = _pid_file(account_id)

    # Atomically claim the PID file as a start-lock. The `current.running`
    # check above and the Popen() call below are otherwise two separate
    # steps with a gap between them - two /runner/start calls arriving
    # close together for the *same* account could both pass the check and
    # each spawn their own runner process against it. O_CREAT|O_EXCL is an
    # atomic "create only if absent" at the OS level, so only one caller
    # can ever win this race; the other gets FileExistsError immediately.
    # Different accounts use different pid_file paths, so this never
    # contends across accounts.
    try:
        lock_fd = os.open(str(pid_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RunnerControlError(
            "Runner start is already in progress, or a stale lock file "
            f"exists at {pid_file}."
        ) from exc

    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    log_path = LOGS_DIR / f"runner-{_slot(account_id)}-{timestamp}.log"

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
        pid_file.unlink(missing_ok=True)
        raise

    with os.fdopen(lock_fd, "w", encoding="utf-8") as pid_handle:
        pid_handle.write(
            f"{process.pid}|{log_path}|{effective_terminal_path}"
        )

    return RunnerStatus(
        running=True,
        pid=process.pid,
        log_file=str(log_path),
        account_id=_slot(account_id),
        terminal_path=effective_terminal_path,
    )


def stop_runner(account_id: str | None = None) -> None:
    status = get_status(account_id)
    pid_file = _pid_file(account_id)

    if not status.running or status.pid is None:
        pid_file.unlink(missing_ok=True)
        raise RunnerControlError("Runner is not running.")

    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(status.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        import signal

        try:
            os.kill(status.pid, signal.SIGTERM)
        except OSError:
            pass

    pid_file.unlink(missing_ok=True)
