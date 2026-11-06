"""Keep the demo runner alive 24/7: restart it whenever it exits or hangs.

    python -m scripts.runner_supervisor             # supervise the real runner
    python -m scripts.runner_supervisor --dry-run   # print what would run, start nothing
    python -m scripts.runner_supervisor --no-heartbeat --command python -c "import sys; sys.exit(1)"

The child (by default run-demo-worker-autostart.ps1, the same
start-demo-runner.ps1 path a manual start uses) is restarted
- whenever it exits, after an exponential backoff (5s, 10s, 20s ...
  capped at 5 minutes, reset once a run has stayed up for 10 minutes);
- whenever its heartbeat goes stale (no beat for 10 minutes, or none at
  all 15 minutes after a start), which catches a hung main loop.

The child's output and every supervisor decision go to one UTF-8
rotating log, logs/demo-runner-supervisor.log, so a stop is never silent
again. Ctrl-C / Ctrl-Break / closing the console stops the child and
exits 0. On Windows the child tree lives in a kill-on-close job object:
killing the supervisor (Stop-ScheduledTask, Task Manager) can never leave
an orphaned runner trading on its own.

Runner-agnostic on purpose: it only knows a command line and a heartbeat
file. It never talks to MT5, a broker or the database.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.services.runner_heartbeat import (
    DEFAULT_MAX_AGE_SECONDS,
    HEARTBEAT_PATH_ENV,
    default_heartbeat_path,
    heartbeat_unix_time,
    read_heartbeat,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_LOG_FILE = BACKEND_DIR / "logs" / "demo-runner-supervisor.log"
WORKER_SCRIPT = BACKEND_DIR / "run-demo-worker-autostart.ps1"

EXIT_STOPPED = 0
EXIT_GAVE_UP = 1


def _system32() -> Path:
    return Path(os.getenv("SystemRoot", r"C:\Windows")) / "System32"


def default_command() -> list[str]:
    powershell = _system32() / "WindowsPowerShell" / "v1.0" / "powershell.exe"

    return [
        str(powershell),
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(WORKER_SCRIPT),
    ]


def backoff_delay(failures: int, *, base: float, cap: float) -> float:
    """Wait before the next start after `failures` failed runs in a row."""

    if failures <= 0:
        return 0.0

    return min(cap, base * 2 ** min(failures - 1, 32))


def consecutive_failures(previous: int, *, ran_seconds: float, stable_after: float) -> int:
    """A run that stayed up `stable_after` seconds resets the backoff."""

    return 1 if ran_seconds >= stable_after else previous + 1


@dataclass
class SupervisorConfig:
    command: list[str] = field(default_factory=default_command)
    cwd: Path = BACKEND_DIR
    log_file: Path = DEFAULT_LOG_FILE
    # None disables the hang check (for children that never beat).
    heartbeat_file: Path | None = None
    stale_after: float = DEFAULT_MAX_AGE_SECONDS
    # Calendar refresh, MT5 identity retries and trade recovery all run
    # before the runner's first main-loop beat.
    startup_grace: float = 900.0
    backoff_base: float = 5.0
    backoff_cap: float = 300.0
    stable_after: float = 600.0
    max_restarts: int | None = None
    poll_interval: float = 1.0
    log_max_bytes: int = 5 * 1024 * 1024
    log_backups: int = 5
    console: bool = True


# ---------------------------------------------------------------------------
# Windows job object: children die with the supervisor, whatever kills it.
# ---------------------------------------------------------------------------

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100


class _IoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ulonglong)
        for name in ("reads", "writes", "others", "read_bytes", "write_bytes", "other_bytes")
    ]


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("per_process_user_time_limit", ctypes.c_int64),
        ("per_job_user_time_limit", ctypes.c_int64),
        ("limit_flags", ctypes.c_uint32),
        ("minimum_working_set_size", ctypes.c_size_t),
        ("maximum_working_set_size", ctypes.c_size_t),
        ("active_process_limit", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority_class", ctypes.c_uint32),
        ("scheduling_class", ctypes.c_uint32),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits),
        ("io", _IoCounters),
        ("process_memory_limit", ctypes.c_size_t),
        ("job_memory_limit", ctypes.c_size_t),
        ("peak_process_memory_used", ctypes.c_size_t),
        ("peak_job_memory_used", ctypes.c_size_t),
    ]


def _kernel32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    kernel32.SetInformationJobObject.restype = ctypes.c_bool
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.AssignProcessToJobObject.restype = ctypes.c_bool
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_bool
    return kernel32


def create_kill_on_close_job() -> int | None:
    if os.name != "nt":
        return None

    kernel32 = _kernel32()
    job = kernel32.CreateJobObjectW(None, None)

    if not job:
        return None

    limits = _ExtendedLimits()
    limits.basic.limit_flags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE

    if not kernel32.SetInformationJobObject(
        job,
        _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(limits),
        ctypes.sizeof(limits),
    ):
        kernel32.CloseHandle(job)
        return None

    return job


def assign_to_job(job: int | None, pid: int) -> bool:
    if job is None or os.name != "nt":
        return False

    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)

    if not handle:
        return False

    try:
        return bool(kernel32.AssignProcessToJobObject(job, handle))
    finally:
        kernel32.CloseHandle(handle)


def close_job(job: int | None) -> None:
    """Closing the last handle kills anything still inside the job."""

    if job is not None and os.name == "nt":
        _kernel32().CloseHandle(job)


# ---------------------------------------------------------------------------
# Supervisor
# ---------------------------------------------------------------------------


class _RotatingLog(RotatingFileHandler):
    """A RotatingFileHandler that never drops a record over a failed rename.

    The stock rollover shifts the backups first and renames the live log
    last. While another process holds the log open without delete sharing
    (an editor, a backup or AV scan) that last rename fails, the record is
    lost, and each retry pushes one more backup off the end. Move the live
    log aside first instead: if that fails nothing has been touched, the
    record is appended to the current file and a later record retries.
    """

    def doRollover(self) -> None:
        if self.backupCount <= 0:
            super().doRollover()
            return

        if self.stream:
            self.stream.close()
            self.stream = None

        staged = f"{self.baseFilename}.rotating"

        try:
            os.replace(self.baseFilename, staged)
        except OSError:
            self.stream = self._open()
            return

        try:
            # The live log is already aside, so this only shifts the backups.
            super().doRollover()
            os.replace(staged, self.rotation_filename(f"{self.baseFilename}.1"))
        except OSError:
            # A backup is held open as well: put the live log back.
            if self.stream:
                self.stream.close()
                self.stream = None
            try:
                os.replace(staged, self.baseFilename)
            except OSError:
                pass
        finally:
            if self.stream is None:
                self.stream = self._open()


def _build_logger(config: SupervisorConfig, name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%dT%H:%M:%SZ")
    formatter.converter = time.gmtime

    config.log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = _RotatingLog(
        config.log_file,
        maxBytes=config.log_max_bytes,
        backupCount=config.log_backups,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # pythonw.exe (how Task Scheduler runs this) has no stderr at all.
    if config.console and sys.stderr is not None:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger


class Supervisor:
    def __init__(self, config: SupervisorConfig) -> None:
        self.config = config
        self.restarts = 0
        self.child: subprocess.Popen[bytes] | None = None
        self.log = _build_logger(config, f"runner_supervisor.{id(self)}")
        self._stop = threading.Event()
        self._stop_reason = ""
        self._job: int | None = None
        self._last_beat_at: float | None = None

    # -- control ------------------------------------------------------------

    def request_stop(self, reason: str = "stop requested") -> None:
        if not self._stop.is_set():
            self._stop_reason = reason
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def _wait(self, seconds: float) -> bool:
        """Sleep in short slices so a stop request is seen within 0.5s."""

        deadline = time.monotonic() + seconds

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return self._stop.is_set()
            if self._stop.wait(min(remaining, 0.5)):
                return True

    def _info(self, message: str, *args: object) -> None:
        self.log.info("[supervisor] " + message, *args)

    # -- main loop ----------------------------------------------------------

    def run(self) -> int:
        config = self.config
        failures = 0
        exit_code = EXIT_STOPPED

        self._info(
            "started (pid %s) | command: %s | heartbeat: %s",
            os.getpid(),
            subprocess.list2cmdline(config.command),
            config.heartbeat_file or "disabled",
        )
        self._job = create_kill_on_close_job()

        try:
            while not self.stopping:
                started = time.time()
                self._run_child_once(started)

                if self.stopping:
                    break

                ran_seconds = time.time() - started
                failures = consecutive_failures(
                    failures,
                    ran_seconds=ran_seconds,
                    stable_after=config.stable_after,
                )

                if config.max_restarts is not None and self.restarts >= config.max_restarts:
                    self._info("giving up after %s restart(s) (--max-restarts)", self.restarts)
                    exit_code = EXIT_GAVE_UP
                    break

                delay = backoff_delay(
                    failures,
                    base=config.backoff_base,
                    cap=config.backoff_cap,
                )
                self._info(
                    "restart #%s in %ss (%s failure(s) in a row, last run lasted %.1fs)",
                    self.restarts + 1,
                    f"{delay:g}",
                    failures,
                    ran_seconds,
                )

                if self._wait(delay):
                    break

                self.restarts += 1
        except Exception:
            # Task Scheduler restarts a crashed supervisor; make sure the
            # reason is in the log, since pythonw.exe has no stderr.
            self.log.exception("[supervisor] crashed")
            raise
        finally:
            self._stop_child()
            close_job(self._job)
            self._job = None

            if self.stopping:
                self._info("stopped cleanly (%s)", self._stop_reason)

            for handler in list(self.log.handlers):
                handler.close()
                self.log.removeHandler(handler)

        return exit_code

    def _run_child_once(self, started: float) -> None:
        try:
            child = self._spawn()
        except OSError as exc:
            self._info("could not start the runner: %s", exc)
            return

        self.child = child
        reader = threading.Thread(target=self._pump_output, args=(child,), daemon=True)
        reader.start()
        self._info("runner started (pid %s)", child.pid)

        try:
            while True:
                code = child.poll()

                if code is not None:
                    # Let the last lines (usually the traceback) land first.
                    reader.join(timeout=5)
                    self._info(
                        "runner exited with code %s after %.1fs",
                        code,
                        time.time() - started,
                    )
                    return

                problem = self._heartbeat_problem(started)

                if problem:
                    self._info("runner looks hung: %s - killing pid %s", problem, child.pid)
                    return

                if self._wait(self.config.poll_interval):
                    return
        finally:
            self._stop_child()
            reader.join(timeout=5)
            self.child = None

    def _spawn(self) -> subprocess.Popen[bytes]:
        config = self.config
        env = os.environ.copy()
        env.setdefault("PYTHONUNBUFFERED", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")

        if config.heartbeat_file is not None:
            env[HEARTBEAT_PATH_ENV] = str(config.heartbeat_file)

        if os.name == "nt":
            platform_options = {
                "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            }
        else:
            platform_options = {"start_new_session": True}

        child = subprocess.Popen(  # noqa: S603 - argv list, no shell
            config.command,
            cwd=str(config.cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            **platform_options,
        )

        if self._job is not None and not assign_to_job(self._job, child.pid):
            self._info("warning: could not attach pid %s to the kill-on-close job", child.pid)

        return child

    def _pump_output(self, child: subprocess.Popen[bytes]) -> None:
        if child.stdout is None:
            return

        try:
            for raw in iter(child.stdout.readline, b""):
                line = raw.decode("utf-8", errors="replace").rstrip()
                if line:
                    self.log.info("[runner] %s", line)
        except (OSError, ValueError):
            pass
        finally:
            child.stdout.close()

    def _heartbeat_problem(self, started: float) -> str | None:
        config = self.config

        if config.heartbeat_file is None or config.stale_after <= 0:
            return None

        now = time.time()
        heartbeat = read_heartbeat(config.heartbeat_file)
        written_at = heartbeat_unix_time(heartbeat) if heartbeat else None

        # Judge by the last beat that could be read: one failed read (it can
        # collide with the writer's os.replace on Windows) is not a missing
        # beat. A file that stays unreadable still goes stale in time.
        if written_at is not None:
            self._last_beat_at = written_at
        written_at = self._last_beat_at

        # A beat older than this start belongs to a previous child.
        if written_at is None or written_at < started:
            waited = now - started
            if waited > config.startup_grace:
                return f"no heartbeat {waited:.0f}s after start (grace {config.startup_grace:g}s)"
            return None

        age = now - written_at

        if age > config.stale_after:
            return f"heartbeat is {age:.0f}s old (limit {config.stale_after:g}s)"

        return None

    def _stop_child(self) -> None:
        child = self.child

        if child is None or child.poll() is not None:
            return

        # The whole tree: the PowerShell wrapper and the Python runner below it.
        try:
            if os.name == "nt":
                subprocess.run(
                    [str(_system32() / "taskkill.exe"), "/PID", str(child.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                    timeout=30,
                )
            else:
                os.killpg(child.pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            pass

        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)

        self._info("runner pid %s stopped (exit code %s)", child.pid, child.returncode)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="Print the plan, start nothing.")
    parser.add_argument("--cwd", type=Path, default=BACKEND_DIR, help="Child working directory.")
    parser.add_argument("--log-file", type=Path, default=DEFAULT_LOG_FILE)
    parser.add_argument("--heartbeat-file", type=Path, default=None)
    parser.add_argument(
        "--no-heartbeat",
        action="store_true",
        help="Only restart on exit (for children that never write a heartbeat).",
    )
    parser.add_argument("--stale-after", type=float, default=DEFAULT_MAX_AGE_SECONDS)
    parser.add_argument("--startup-grace", type=float, default=900.0)
    parser.add_argument("--backoff-base", type=float, default=5.0)
    parser.add_argument("--backoff-cap", type=float, default=300.0)
    parser.add_argument("--stable-after", type=float, default=600.0)
    parser.add_argument(
        "--max-restarts",
        type=int,
        default=None,
        help="Exit with code 1 after this many restarts (default: never give up).",
    )
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--log-max-bytes", type=int, default=5 * 1024 * 1024)
    parser.add_argument("--log-backups", type=int, default=5)
    parser.add_argument(
        "--command",
        nargs=argparse.REMAINDER,
        default=None,
        help="Child command line instead of the runner; must be the last option.",
    )
    return parser


def config_from_args(args: argparse.Namespace) -> SupervisorConfig:
    if args.no_heartbeat:
        heartbeat_file = None
    else:
        heartbeat_file = args.heartbeat_file or default_heartbeat_path()

    return SupervisorConfig(
        command=list(args.command) if args.command else default_command(),
        cwd=args.cwd,
        log_file=args.log_file,
        heartbeat_file=heartbeat_file,
        stale_after=args.stale_after,
        startup_grace=args.startup_grace,
        backoff_base=args.backoff_base,
        backoff_cap=args.backoff_cap,
        stable_after=args.stable_after,
        max_restarts=args.max_restarts,
        poll_interval=args.poll_interval,
        log_max_bytes=args.log_max_bytes,
        log_backups=args.log_backups,
    )


def describe(config: SupervisorConfig) -> str:
    max_restarts = "unlimited" if config.max_restarts is None else config.max_restarts

    return "\n".join(
        [
            f"command        : {subprocess.list2cmdline(config.command)}",
            f"cwd            : {config.cwd}",
            f"log file       : {config.log_file}",
            f"heartbeat file : {config.heartbeat_file or 'disabled'}",
            f"stale after    : {config.stale_after:g}s (startup grace {config.startup_grace:g}s)",
            f"backoff        : {config.backoff_base:g}s doubling, capped at "
            f"{config.backoff_cap:g}s, reset after {config.stable_after:g}s up",
            f"max restarts   : {max_restarts}",
        ]
    )


def _single_instance_mutex(config: SupervisorConfig):
    """One supervisor per log file, across sessions (task + manual run)."""

    from app.services.windows_named_mutex import WindowsNamedMutex

    key = hashlib.sha256(str(config.log_file.resolve()).lower().encode("utf-8")).hexdigest()
    return WindowsNamedMutex(rf"Global\ForexAIPlatformRunnerSupervisor_{key[:16]}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is not None and not args.command:
        parser.error("--command needs a command line after it.")

    config = config_from_args(args)

    if args.dry_run:
        print("DRY RUN - nothing is started.")
        print(describe(config))
        return EXIT_STOPPED

    supervisor = Supervisor(config)

    def _on_signal(signum: int, _frame: object) -> None:
        supervisor.request_stop(f"signal {signal.Signals(signum).name}")

    # Ctrl-C -> SIGINT; Ctrl-Break and closing the console -> SIGBREAK.
    previous_handlers = {}
    for signal_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        signal_number = getattr(signal, signal_name, None)
        if signal_number is not None:
            previous_handlers[signal_number] = signal.signal(signal_number, _on_signal)

    mutex = _single_instance_mutex(config) if os.name == "nt" else None

    try:
        if mutex is not None:
            try:
                mutex.acquire()
            except RuntimeError:
                supervisor.log.info(
                    "[supervisor] another supervisor is already running for %s - exiting",
                    config.log_file,
                )
                for handler in list(supervisor.log.handlers):
                    handler.close()
                    supervisor.log.removeHandler(handler)
                return EXIT_STOPPED

        try:
            return supervisor.run()
        except KeyboardInterrupt:
            supervisor.request_stop("KeyboardInterrupt")
            return EXIT_STOPPED
    finally:
        if mutex is not None:
            mutex.release()
        for signal_number, handler in previous_handlers.items():
            signal.signal(signal_number, handler)


if __name__ == "__main__":
    raise SystemExit(main())
