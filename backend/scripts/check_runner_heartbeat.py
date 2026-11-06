"""Print ALIVE or DEAD for the demo runner, from its heartbeat file.

    python -m scripts.check_runner_heartbeat
    python -m scripts.check_runner_heartbeat --max-age 300 --path some\\heartbeat.json

Exit code 0 = ALIVE, 1 = DEAD (stale heartbeat or process gone),
2 = DEAD (no readable heartbeat file at all). Read-only: it never touches
MT5, the database or the network, so it is safe to run at any time.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.services.runner_heartbeat import (
    DEFAULT_MAX_AGE_SECONDS,
    check_heartbeat,
    default_heartbeat_path,
)


def format_age(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"

    seconds = int(seconds)

    if seconds < 120:
        return f"{seconds}s"

    if seconds < 7200:
        return f"{seconds // 60}m{seconds % 60:02d}s"

    return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Heartbeat file (default: data/runner_heartbeat/<account slot>.json).",
    )
    parser.add_argument(
        "--max-age",
        type=float,
        default=DEFAULT_MAX_AGE_SECONDS,
        help=f"Seconds after which the heartbeat counts as stale "
        f"(default {DEFAULT_MAX_AGE_SECONDS:.0f}).",
    )
    args = parser.parse_args(argv)

    path = args.path or default_heartbeat_path()
    status = check_heartbeat(path, max_age_seconds=args.max_age)
    heartbeat = status.heartbeat or {}

    print(
        " | ".join(
            [
                "ALIVE" if status.alive else "DEAD",
                f"age={format_age(status.age_seconds)}",
                f"reason={status.reason}",
                f"pid={heartbeat.get('pid', '-')}",
                f"loops={heartbeat.get('loop_count', '-')}",
                f"last_beat={heartbeat.get('timestamp', '-')}",
                f"last_error={heartbeat.get('last_error') or 'none'}",
                f"file={path}",
            ]
        )
    )

    if status.alive:
        return 0

    return 2 if status.heartbeat is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
