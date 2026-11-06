"""Liveness heartbeat for long-running worker processes (the demo runner).

The runner used to die silently: a closed window, a logoff or a reboot
killed it without a single line in its log, and nothing noticed for
weeks. A heartbeat file turns "is it alive?" into a file read: the worker
rewrites a tiny JSON document once per main-loop iteration, and anyone
(the supervisor, check_runner_heartbeat.py, a human) can tell how old it
is.

Deliberately stdlib-only and worker-agnostic: nothing here knows about
MT5, the database or trading, so the same file works for whatever ends up
executing trades (local MT5 terminal today, MetaApi cloud later).

Writing a heartbeat must never break the worker it reports on, so
RunnerHeartbeat.beat() swallows every error and returns False instead.
"""

from __future__ import annotations

import ctypes
import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
HEARTBEAT_DIR = BACKEND_DIR / "data" / "runner_heartbeat"

# Set by the supervisor for its child so both always agree on the file.
HEARTBEAT_PATH_ENV = "FOREXAI_RUNNER_HEARTBEAT_PATH"

# The runner's main loop polls every 10 seconds; a full candle-close scan
# takes well under a minute. Ten minutes without a beat means it is dead
# or stuck, not busy.
DEFAULT_MAX_AGE_SECONDS = 600.0

_MAX_ERROR_LENGTH = 500


def default_heartbeat_path() -> Path:
    """Heartbeat file for this process's account slot.

    Same slot convention as runner_control: AI_MT5_ACCOUNT_ID, or
    "default" when it is unset.
    """

    override = os.getenv(HEARTBEAT_PATH_ENV, "").strip()

    if override:
        return Path(override)

    slot = os.getenv("AI_MT5_ACCOUNT_ID", "").strip() or "default"
    return HEARTBEAT_DIR / f"{slot}.json"


def _iso(unix_time: float) -> str:
    return datetime.fromtimestamp(unix_time, UTC).isoformat()


class RunnerHeartbeat:
    """Writes {timestamp, pid, loop_count, last_error} once per loop."""

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        clock=time.time,
    ) -> None:
        self.path = Path(path) if path is not None else default_heartbeat_path()
        self._clock = clock
        self.pid = os.getpid()
        self.started_at = clock()
        self.loop_count = 0
        self.last_error: str | None = None
        self.last_error_at: float | None = None

    def record_error(self, error: BaseException | str) -> None:
        """Remember an error; it is reported by every following beat."""

        if isinstance(error, BaseException):
            text = f"{type(error).__name__}: {error}"
        else:
            text = str(error)

        self.last_error = text[:_MAX_ERROR_LENGTH]
        self.last_error_at = self._clock()

    def payload(self) -> dict[str, Any]:
        now = self._clock()

        return {
            "timestamp": _iso(now),
            "unix_time": now,
            "pid": self.pid,
            "loop_count": self.loop_count,
            "started_at": _iso(self.started_at),
            "last_error": self.last_error,
            "last_error_at": (
                _iso(self.last_error_at)
                if self.last_error_at is not None
                else None
            ),
        }

    def beat(self) -> bool:
        """Count one loop iteration and rewrite the file. Never raises."""

        self.loop_count += 1

        try:
            write_heartbeat(self.path, self.payload())
        except Exception:  # noqa: BLE001 - a heartbeat must never stop the worker
            return False

        return True


def write_heartbeat(path: str | os.PathLike[str], payload: dict[str, Any]) -> None:
    """Atomically replace the heartbeat file (readers never see half a file)."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload), encoding="utf-8")

    # On Windows os.replace fails while a reader has the target open for
    # the instant it takes to read it; retry briefly instead of skipping.
    for attempt in range(5):
        try:
            os.replace(temporary, target)
            return
        except PermissionError:
            if attempt == 4:
                temporary.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def read_heartbeat(
    path: str | os.PathLike[str],
    *,
    attempts: int = 3,
    retry_delay: float = 0.05,
) -> dict[str, Any] | None:
    """The heartbeat document, or None when missing or unreadable.

    On Windows a read that lands on the writer's os.replace fails with
    PermissionError for an instant; retry briefly so one unlucky read is not
    reported as a missing heartbeat.
    """

    for attempt in range(attempts):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except PermissionError:
            if attempt + 1 < attempts:
                time.sleep(retry_delay)
            continue
        except (OSError, ValueError):
            return None

        return data if isinstance(data, dict) else None

    return None


def heartbeat_unix_time(heartbeat: dict[str, Any]) -> float | None:
    value = heartbeat.get("unix_time")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)

    try:
        return datetime.fromisoformat(str(heartbeat.get("timestamp"))).timestamp()
    except (TypeError, ValueError):
        return None


def heartbeat_age_seconds(
    heartbeat: dict[str, Any],
    *,
    now: float | None = None,
) -> float | None:
    written_at = heartbeat_unix_time(heartbeat)

    if written_at is None:
        return None

    return max(0.0, (time.time() if now is None else now) - written_at)


def pid_alive(pid: int) -> bool:
    """True while a process with this PID exists. Stdlib only."""

    if pid <= 0:
        return False

    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    process_query_limited_information = 0x1000
    still_active = 259
    error_access_denied = 5

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.GetExitCodeProcess.restype = ctypes.c_bool
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_bool

    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)

    if not handle:
        # Access denied still proves the process exists.
        return ctypes.get_last_error() == error_access_denied

    try:
        exit_code = ctypes.c_uint32()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return False
        return exit_code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


@dataclass(frozen=True)
class HeartbeatStatus:
    alive: bool
    reason: str
    age_seconds: float | None
    heartbeat: dict[str, Any] | None


def check_heartbeat(
    path: str | os.PathLike[str],
    *,
    max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
    now: float | None = None,
    check_pid: bool = True,
) -> HeartbeatStatus:
    heartbeat = read_heartbeat(path)

    if heartbeat is None:
        return HeartbeatStatus(False, "no heartbeat file", None, None)

    age = heartbeat_age_seconds(heartbeat, now=now)

    if age is None:
        return HeartbeatStatus(False, "heartbeat has no timestamp", None, heartbeat)

    if age > max_age_seconds:
        return HeartbeatStatus(
            False,
            f"heartbeat is stale (older than {max_age_seconds:.0f}s)",
            age,
            heartbeat,
        )

    pid = heartbeat.get("pid")

    if check_pid and isinstance(pid, int) and not pid_alive(pid):
        return HeartbeatStatus(False, f"process {pid} is gone", age, heartbeat)

    return HeartbeatStatus(True, "fresh", age, heartbeat)
