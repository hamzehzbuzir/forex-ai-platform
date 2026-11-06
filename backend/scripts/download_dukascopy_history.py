"""Download free M1 history from Dukascopy's public datafeed for backtests.

Stores one raw .bi5 file per symbol/side/day under
backend/data/history/dukascopy/ (git-ignored), then compiles one compact
file per symbol/side/year that app.services.dukascopy_history.load_bars
reads. Read-only public market data - no broker, MT5 or account access.

The feed rate-limits hard, so this is slow on purpose: one request at a
time, at least --min-delay seconds apart, and exponential backoff (30 s
doubling to 10 min, with jitter) on 429/5xx/timeouts. A fresh 10-year run
for all default symbols is ~37k requests, i.e. most of a day. Stop it with
Ctrl-C at any time and rerun the same command: finished days are cached,
empty days (holidays) are remembered, and every file is written atomically.

Usage:
  python scripts/download_dukascopy_history.py           # 11 symbols, 2016-01-01 -> yesterday
  python scripts/download_dukascopy_history.py --symbols EURUSD XAUUSD --start 2020-01-01
  python scripts/download_dukascopy_history.py --side BOTH --min-delay 3
  python scripts/download_dukascopy_history.py --compile-only    # rebuild compiled, no network
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.dukascopy_history import (  # noqa: E402
    DEFAULT_SYMBOLS,
    SIDES,
    BackoffPolicy,
    DayFetcher,
    DayResult,
    DownloadStats,
    DukascopyDownloader,
    DukascopyRetryExhausted,
    DukascopyUnexpectedStatus,
    HistoryStore,
    HttpxDayFetcher,
    compile_symbol,
    normalize_symbol,
)
from app.services.windows_named_mutex import WindowsNamedMutex  # noqa: E402

DEFAULT_START = date(2016, 1, 1)
MIN_DELAY_FLOOR_SECONDS = 0.5
CACHED_PROGRESS_EVERY = 250
MUTEX_NAME = r"Local\ForexAI-DukascopyHistoryDownload"


class AlreadyRunning(RuntimeError):
    pass


def say(message: str) -> None:
    print(message, flush=True)


def yesterday_utc() -> date:
    return datetime.now(UTC).date() - timedelta(days=1)


def parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {value!r}") from exc


def format_duration(seconds: float) -> str:
    seconds = int(round(max(0.0, seconds)))
    if seconds < 60:
        return f"{seconds}s"
    minutes, secs = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m{secs:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


def progress_line(result: DayResult, stats: DownloadStats) -> str:
    percent = 100.0 * stats.done / stats.total if stats.total else 100.0
    label = result.outcome.replace("_", "-")
    if result.outcome == "fetched":
        label += f" ({result.records} min)"
    elif result.outcome == "empty":
        label += f" ({result.reason}{'' if result.remembered else ', recent: not remembered'})"
    return (
        f"[{stats.symbol} {stats.side}] {result.day} {label} | "
        f"{stats.done}/{stats.total} ({percent:.1f}%) | "
        f"fetched {stats.fetched} cached {stats.cached} empty {stats.empty} "
        f"retries {stats.retries} | ETA {format_duration(stats.eta_seconds())}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--symbols",
        nargs="+",
        default=list(DEFAULT_SYMBOLS),
        help="Dukascopy symbols (default: %(default)s).",
    )
    parser.add_argument(
        "--start",
        type=parse_day,
        default=DEFAULT_START,
        help="First day, YYYY-MM-DD (default: %(default)s).",
    )
    parser.add_argument(
        "--end",
        type=parse_day,
        default=None,
        help="Last day, inclusive (default: yesterday UTC; today is never complete).",
    )
    parser.add_argument(
        "--side",
        type=str.upper,
        choices=[*SIDES, "BOTH"],
        default="BID",
        help="Price side (default: BID, which is what MT5 bars are built from).",
    )
    parser.add_argument(
        "--min-delay",
        type=float,
        default=1.5,
        help=(
            "Minimum seconds between requests "
            f"(default: %(default)s, floor {MIN_DELAY_FLOOR_SECONDS})."
        ),
    )
    parser.add_argument(
        "--compile-only",
        action="store_true",
        help="Only rebuild compiled per-year files from the raw cache; no network.",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="History folder (default: backend/data/history/dukascopy).",
    )
    parser.add_argument(
        "--include-saturdays",
        action="store_true",
        help="Also request Saturdays (FX has no Saturday data, so skipped by default).",
    )
    parser.add_argument(
        "--max-backoff-total",
        type=float,
        default=None,
        help="Give up (exit 1) after this many seconds of backoff on one day "
        "(default: no limit beyond 12 retries).",
    )
    return parser


@contextmanager
def single_instance() -> Iterator[None]:
    """Two downloaders would double the request rate the feed already throttles."""
    if os.name != "nt":
        yield
        return
    mutex = WindowsNamedMutex(MUTEX_NAME)
    try:
        mutex.acquire()
    except RuntimeError as exc:
        raise AlreadyRunning(
            "Another Dukascopy download is already running; not starting a second one."
        ) from exc
    try:
        yield
    finally:
        mutex.release()


def run_compile(
    store: HistoryStore, symbols: list[str], sides: list[str], start: date, end: date
) -> None:
    for symbol in symbols:
        for side in sides:
            years = [
                year for year in store.raw_years(symbol, side) if start.year <= year <= end.year
            ]
            rebuilt, current = compile_symbol(store, symbol, side, years=years)
            for result in rebuilt:
                say(
                    f"[{symbol} {side}] compiled {result.year}: {result.days} days, "
                    f"{result.rows:,} minutes -> {result.path}"
                )
            say(f"[{symbol} {side}] compile: {len(rebuilt)} rebuilt, {current} already current")


def run_download(
    args: argparse.Namespace,
    store: HistoryStore,
    fetcher: DayFetcher,
    symbols: list[str],
    sides: list[str],
) -> None:
    downloader = DukascopyDownloader(
        store,
        fetcher,
        min_delay_seconds=args.min_delay,
        backoff=BackoffPolicy(max_total_seconds=args.max_backoff_total),
        skip_saturdays=not args.include_saturdays,
        log=say,
    )

    def on_day(result: DayResult, stats: DownloadStats) -> None:
        if (
            result.used_network
            or stats.done % CACHED_PROGRESS_EVERY == 0
            or stats.done == stats.total
        ):
            say(progress_line(result, stats))

    for symbol in symbols:
        for side in sides:
            say(f"[{symbol} {side}] {args.start} -> {args.end} into {store.root}")
            stats = downloader.download_range(symbol, side, args.start, args.end, on_day=on_day)
            say(
                f"[{symbol} {side}] done: {stats.total} days, fetched {stats.fetched}, "
                f"cached {stats.cached}, empty {stats.empty}, retries {stats.retries}"
            )
            run_compile(store, [symbol], [side], args.start, args.end)


def main(argv: list[str] | None = None, *, fetcher: DayFetcher | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        symbols = [normalize_symbol(symbol) for symbol in args.symbols]
    except ValueError as exc:
        parser.error(str(exc))
    sides = list(SIDES) if args.side == "BOTH" else [args.side]
    latest = yesterday_utc()
    if args.end is None:
        args.end = latest
    elif args.end > latest:
        say(f"--end {args.end} is not a finished UTC day yet; using {latest}.")
        args.end = latest
    if args.start > args.end:
        parser.error(f"--start {args.start} is after --end {args.end}.")
    if args.min_delay < MIN_DELAY_FLOOR_SECONDS:
        parser.error(f"--min-delay must be at least {MIN_DELAY_FLOOR_SECONDS} s (be polite).")

    store = HistoryStore.at(args.root)
    try:
        if args.compile_only:
            run_compile(store, symbols, sides, args.start, args.end)
            return 0
        with single_instance():
            active = fetcher or HttpxDayFetcher()
            try:
                run_download(args, store, active, symbols, sides)
            finally:
                if fetcher is None:
                    active.close()
    except KeyboardInterrupt:
        say("Stopped by Ctrl-C. Finished days are saved; rerun the same command to resume.")
        return 130
    except AlreadyRunning as exc:
        say(str(exc))
        return 2
    except (DukascopyRetryExhausted, DukascopyUnexpectedStatus) as exc:
        say(f"Stopped: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
