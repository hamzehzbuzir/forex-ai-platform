"""Free, deep (10+ year) M1 candle history from Dukascopy's public datafeed.

Why this exists: MT5 history depth is whatever the broker keeps (XAUUSD M1
only reaches back to 2023-04 on the demo terminal), which is what kept
backtests on samples too small to trust. Dukascopy serves one file of
minute candles per symbol per day back well past 2016, for free.

Datafeed facts (verified 2026-11-06):
  URL   http://datafeed.dukascopy.com/datafeed/{SYMBOL}/{YYYY}/{MM}/{DD}/{BID|ASK}_candles_min_1.bi5
        MM is ZERO-based (January = 00). Plain HTTP usually answers 200;
        some paths 301 to HTTPS, and HTTPS sometimes times out on connect.
        The host rate-limits (HTTP 429) after only a handful of quick
        requests - so this module is deliberately slow and patient.
  Body  LZMA ("alone" format). Records are 24 bytes, big-endian ">5if":
        seconds since 00:00 UTC of that day, open, CLOSE, low, high
        (integers) and volume (float32). Note the order: open, close,
        low, high - not OHLC.
  Price integer / point divisor: 1e3 for JPY-quoted pairs and XAUUSD,
        1e5 for other FX pairs. A full day has 1440 records; minutes
        without trading are flat candles with volume 0.

Storage layout under the history root (default backend/data/history/dukascopy
of the MAIN checkout, even when the code runs from a linked git worktree such
as .claude/worktrees/...; git-ignored; override with FOREXAI_DUKASCOPY_HISTORY_DIR):
  raw/{SYMBOL}/{SIDE}/{YYYY}/{YYYY-MM-DD}.bi5  the exact bytes served; source of truth
  state/{SYMBOL}.json                          known-empty days, per side
  compiled/{SYMBOL}/{SIDE}/{YYYY}.npz          one compact minute table per year

Local paths use normal 1-based months; only the remote URL is zero-based.

Compiled format: a NumPy .npz written with np.savez_compressed, one array per
column (time int64 epoch seconds, open/high/low/close int32 raw price
integers, volume float32), zero-volume minutes already dropped. Why:
  * no new dependency - pyarrow is not installed, so Parquet/Feather are
    out, and HDF5 would need PyTables;
  * no pickle - pandas.to_pickle is pandas-version fragile and executes
    code on load; .npz loads with allow_pickle=False;
  * integer prices keep the feed's exact values; the point divisor is
    applied at load time, so fixing a wrong divisor needs no recompile;
  * zlib keeps a symbol-year to a few MB (CSV would be 5-10x larger and
    far slower to parse) and one year loads in tens of milliseconds.
Each file also records which raw days it was built from, so the loader can
rebuild a year automatically when new raw days arrive.

Politeness: single-threaded, a minimum delay between requests (default
1.5 s, counted from the END of the previous answer), and exponential
backoff with jitter (30 s doubling to a 10 min cap) on 429, 5xx, timeouts,
connection, redirect and decoding errors. A day that still fails after
every retry is skipped for this run (after one more max-length pause) so
it cannot block the days and symbols behind it; several such days in a
row stop the run, since the feed is then probably blocking us. Every file
is written atomically (temp file + rename), cached days are never fetched
again, and days the feed has no data for are remembered so a restart does
not ask for them twice.
"""

from __future__ import annotations

import json
import logging
import lzma
import os
import random
import time
import zipfile
import zlib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import BinaryIO, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

DATAFEED_BASE_URL = "http://datafeed.dukascopy.com/datafeed"
USER_AGENT = "ForexAI-HistoryDownloader/1.0"
SIDES = ("BID", "ASK")

DEFAULT_SYMBOLS = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDCHF",
    "AUDUSD",
    "USDCAD",
    "NZDUSD",
    "EURJPY",
    "GBPJPY",
    "AUDJPY",
    "XAUUSD",
)

# Integer price -> real price. Explicit table first; any other JPY-quoted
# pair falls back to 1e3 (same rule as backtest_carry_trade.pip_size_for),
# everything else to 1e5. Callers can pass overrides for new instruments.
DEFAULT_POINT_DIVISOR = 100_000.0
JPY_POINT_DIVISOR = 1_000.0
POINT_DIVISORS: dict[str, float] = {
    "USDJPY": 1_000.0,
    "EURJPY": 1_000.0,
    "GBPJPY": 1_000.0,
    "AUDJPY": 1_000.0,
    "NZDJPY": 1_000.0,
    "CADJPY": 1_000.0,
    "CHFJPY": 1_000.0,
    "XAUUSD": 1_000.0,
}

TIMEFRAME_SECONDS: dict[str, int] = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1_800,
    "H1": 3_600,
    "H4": 14_400,
    "D1": 86_400,
}

BAR_COLUMNS = ["open", "high", "low", "close", "volume"]

# The on-wire record, and the same record in native byte order.
BI5_RECORD_DTYPE = np.dtype(
    [
        ("seconds", ">i4"),
        ("open", ">i4"),
        ("close", ">i4"),
        ("low", ">i4"),
        ("high", ">i4"),
        ("volume", ">f4"),
    ]
)
MINUTE_RECORD_DTYPE = np.dtype(
    [
        ("seconds", "<i4"),
        ("open", "<i4"),
        ("close", "<i4"),
        ("low", "<i4"),
        ("high", "<i4"),
        ("volume", "<f4"),
    ]
)
assert BI5_RECORD_DTYPE.itemsize == 24

COMPILED_FORMAT_VERSION = 1
COMPILED_PRICE_COLUMNS = ("open", "high", "low", "close")

RETRYABLE_STATUS_CODES = frozenset({403, 408, 425, 429}) | frozenset(range(500, 600))
EMPTY_STATUS_CODES = frozenset({404, 410})
# httpx.RequestError, not just TransportError: TooManyRedirects (the host
# already bounces some paths http -> https) and DecodingError (a bad
# Content-Encoding) are RequestErrors too and deserve the same backoff.
RETRYABLE_REQUEST_ERRORS: tuple[type[BaseException], ...] = (httpx.RequestError, OSError)
# What reading a damaged compiled .npz can raise (truncated, bit-flipped,
# half-copied). Any of these means "rebuild from raw", never "crash".
COMPILED_READ_ERRORS: tuple[type[BaseException], ...] = (
    OSError,
    KeyError,
    ValueError,
    EOFError,
    zipfile.BadZipFile,
    zlib.error,
)
# Windows refuses to rename onto a file another handle has open (a backtest's
# np.load mid-read, an indexer, antivirus). Those handles live milliseconds,
# so the rename is retried briefly before giving up (~3 s in total).
REPLACE_RETRY_DELAYS_SECONDS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6)
RETRY_REPLACE_ON_PERMISSION_ERROR = os.name == "nt"


class DukascopyHistoryError(RuntimeError):
    """Base error for the Dukascopy history layer."""


class DukascopyDecodeError(DukascopyHistoryError):
    """A .bi5 payload could not be decompressed or decoded."""


class DukascopyRetryExhausted(DukascopyHistoryError):
    """The feed kept refusing or failing after every allowed backoff."""

    def __init__(self, message: str, *, retries: int = 0, problem: str = "") -> None:
        super().__init__(message)
        self.retries = retries
        self.problem = problem


class DukascopyUnexpectedStatus(DukascopyHistoryError):
    """The feed answered with a status this module does not know how to treat."""


# ---------------------------------------------------------------------------
# Names, URLs, divisors, decoding
# ---------------------------------------------------------------------------


def normalize_symbol(symbol: str) -> str:
    cleaned = str(symbol).strip().upper().replace("/", "")
    if not cleaned or not cleaned.isalnum():
        raise ValueError(f"Invalid Dukascopy symbol: {symbol!r}")
    return cleaned


def normalize_side(side: str) -> str:
    cleaned = str(side).strip().upper()
    if cleaned not in SIDES:
        raise ValueError(f"side must be BID or ASK, got {side!r}")
    return cleaned


def normalize_timeframe(timeframe: str) -> str:
    cleaned = str(timeframe).strip().upper()
    if cleaned not in TIMEFRAME_SECONDS:
        raise ValueError(
            f"timeframe must be one of {', '.join(TIMEFRAME_SECONDS)}, got {timeframe!r}"
        )
    return cleaned


def point_divisor_for(symbol: str, overrides: Mapping[str, float] | None = None) -> float:
    key = normalize_symbol(symbol)
    if overrides:
        for name, divisor in overrides.items():
            if normalize_symbol(name) == key:
                return float(divisor)
    if key in POINT_DIVISORS:
        return POINT_DIVISORS[key]
    if key.endswith("JPY"):
        return JPY_POINT_DIVISOR
    return DEFAULT_POINT_DIVISOR


def day_url(
    symbol: str,
    day: date,
    side: str = "BID",
    *,
    base_url: str = DATAFEED_BASE_URL,
) -> str:
    """Remote URL for one day of minute candles. The month is ZERO-based."""
    return (
        f"{base_url.rstrip('/')}/{normalize_symbol(symbol)}/"
        f"{day.year:04d}/{day.month - 1:02d}/{day.day:02d}/"
        f"{normalize_side(side)}_candles_min_1.bi5"
    )


def decode_bi5(payload: bytes) -> np.ndarray:
    """Decode one day file into a native-endian MINUTE_RECORD_DTYPE array.

    Fields keep the feed's names and integer prices: seconds (since 00:00
    UTC of that day), open, close, low, high, volume.
    """
    if not payload:
        return np.empty(0, dtype=MINUTE_RECORD_DTYPE)
    try:
        raw = lzma.decompress(payload)
    except lzma.LZMAError as exc:
        raise DukascopyDecodeError(f"Not a valid LZMA .bi5 payload: {exc}") from exc
    if len(raw) % BI5_RECORD_DTYPE.itemsize:
        raise DukascopyDecodeError(
            f"Decoded .bi5 length {len(raw)} is not a multiple of "
            f"{BI5_RECORD_DTYPE.itemsize}-byte records."
        )
    records = np.frombuffer(raw, dtype=BI5_RECORD_DTYPE).astype(MINUTE_RECORD_DTYPE)
    if len(records) and (
        int(records["seconds"].min()) < 0 or int(records["seconds"].max()) >= 86_400
    ):
        raise DukascopyDecodeError("Decoded .bi5 has minute offsets outside one day.")
    return records


def day_epoch_seconds(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


def iter_days(start: date, end: date, *, skip_saturdays: bool = True) -> Iterator[date]:
    """Every calendar day from start to end inclusive (Saturday has no FX data)."""
    current = start
    while current <= end:
        if not (skip_saturdays and current.weekday() == 5):
            yield current
        current += timedelta(days=1)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


def main_checkout_dir(checkout_dir: Path) -> Path:
    """The main working tree when checkout_dir is a linked git worktree, else itself.

    A 15+ hour download kept inside a disposable worktree (.claude/worktrees/...)
    would be deleted without a prompt by `git worktree remove` - it is
    git-ignored - and no other checkout could see it. Only git's own link
    files are read, so no git executable is needed: a linked worktree has a
    .git FILE "gitdir: <common .git>/worktrees/<name>", and that folder's
    "commondir" file points back to the shared .git folder.
    """
    dot_git = checkout_dir / ".git"
    if not dot_git.is_file():
        return checkout_dir  # the main checkout itself, or not a git checkout
    try:
        text = dot_git.read_text(encoding="utf-8").strip()
        if not text.startswith("gitdir:"):
            return checkout_dir
        gitdir = Path(text[len("gitdir:") :].strip())
        if not gitdir.is_absolute():
            gitdir = checkout_dir / gitdir
        common = Path((gitdir / "commondir").read_text(encoding="utf-8").strip())
        if not common.is_absolute():
            common = gitdir / common
        common = common.resolve()
    except OSError:
        return checkout_dir  # e.g. a submodule: no commondir file
    if common.name != ".git" or not common.is_dir():
        return checkout_dir  # bare repository or an unusual layout
    return common.parent


def default_history_root() -> Path:
    configured = os.getenv("FOREXAI_DUKASCOPY_HISTORY_DIR", "").strip()
    if configured:
        return Path(configured)
    backend_dir = Path(__file__).resolve().parents[2]
    shared_backend = main_checkout_dir(backend_dir.parent) / backend_dir.name
    if not shared_backend.is_dir():
        shared_backend = backend_dir
    return shared_backend / "data" / "history" / "dukascopy"


def _replace(source: Path, target: Path) -> None:
    for delay in REPLACE_RETRY_DELAYS_SECONDS if RETRY_REPLACE_ON_PERMISSION_ERROR else ():
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(delay)
    os.replace(source, target)


def _atomic_write(path: Path, write: Callable[[BinaryIO], None]) -> None:
    """Write via a temp file in the same folder, then rename over the target.

    A crash or Ctrl-C leaves either the old file or the new one, never a
    half-written file. Temp names start with '.' and end with '.tmp' so the
    raw-day listing never mistakes one for a cached day.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(temporary, "wb") as handle:
            write(handle)
            handle.flush()
            os.fsync(handle.fileno())
        _replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def atomic_write_bytes(path: Path, data: bytes) -> None:
    _atomic_write(path, lambda handle: handle.write(data))


@dataclass(frozen=True)
class HistoryStore:
    root: Path

    @classmethod
    def at(cls, root: str | Path | None = None) -> HistoryStore:
        return cls(Path(root) if root is not None else default_history_root())

    def raw_path(self, symbol: str, side: str, day: date) -> Path:
        return (
            self.root
            / "raw"
            / normalize_symbol(symbol)
            / normalize_side(side)
            / f"{day.year:04d}"
            / f"{day.isoformat()}.bi5"
        )

    def state_path(self, symbol: str) -> Path:
        return self.root / "state" / f"{normalize_symbol(symbol)}.json"

    def compiled_path(self, symbol: str, side: str, year: int) -> Path:
        return (
            self.root
            / "compiled"
            / normalize_symbol(symbol)
            / normalize_side(side)
            / f"{year:04d}.npz"
        )

    def raw_days(self, symbol: str, side: str, year: int) -> list[date]:
        folder = self.raw_path(symbol, side, date(year, 1, 1)).parent
        if not folder.is_dir():
            return []
        days = []
        for path in folder.glob("*.bi5"):
            try:
                days.append(date.fromisoformat(path.stem))
            except ValueError:
                continue
        return sorted(days)

    def raw_years(self, symbol: str, side: str) -> list[int]:
        return self._year_names(
            self.root / "raw" / normalize_symbol(symbol) / normalize_side(side),
            directories=True,
        )

    def compiled_years(self, symbol: str, side: str) -> list[int]:
        return self._year_names(
            self.root / "compiled" / normalize_symbol(symbol) / normalize_side(side),
            directories=False,
        )

    @staticmethod
    def _year_names(folder: Path, *, directories: bool) -> list[int]:
        if not folder.is_dir():
            return []
        years = []
        for path in folder.iterdir():
            if directories and not path.is_dir():
                continue
            if not directories and path.suffix != ".npz":
                continue
            name = path.name if directories else path.stem
            if name.isdigit() and len(name) == 4:
                years.append(int(name))
        return sorted(years)


class KnownEmptyDays:
    """Per-symbol memory of days the feed has no usable data for.

    File: state/{SYMBOL}.json -> {"symbol": ..., "known_empty": {"BID": {"2024-12-25": "reason"}}}
    """

    def __init__(self, store: HistoryStore, symbol: str) -> None:
        self.symbol = normalize_symbol(symbol)
        self.path = store.state_path(self.symbol)
        self._days: dict[str, dict[str, str]] = {side: {} for side in SIDES}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            known = payload.get("known_empty", {})
            for side in SIDES:
                self._days[side] = {str(k): str(v) for k, v in known.get(side, {}).items()}
        except (OSError, ValueError, AttributeError) as exc:
            # Only a cache of empty days: losing it costs a few refetches.
            logger.warning("Ignoring unreadable Dukascopy state file %s: %s", self.path, exc)

    def contains(self, side: str, day: date) -> bool:
        return day.isoformat() in self._days[normalize_side(side)]

    def reason(self, side: str, day: date) -> str | None:
        return self._days[normalize_side(side)].get(day.isoformat())

    def count(self, side: str) -> int:
        return len(self._days[normalize_side(side)])

    def add(self, side: str, day: date, reason: str) -> None:
        self._days[normalize_side(side)][day.isoformat()] = reason
        payload = {
            "symbol": self.symbol,
            "known_empty": {
                name: dict(sorted(days.items())) for name, days in self._days.items()
            },
        }
        atomic_write_bytes(self.path, json.dumps(payload, indent=1).encode("utf-8"))


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FetchResponse:
    status_code: int
    content: bytes
    headers: Mapping[str, str] = field(default_factory=dict)
    url: str = ""


class DayFetcher(Protocol):
    def fetch(self, url: str) -> FetchResponse: ...


class HttpxDayFetcher:
    """One reusable HTTP client; follows the occasional 301 to HTTPS."""

    def __init__(
        self,
        *,
        connect_timeout_seconds: float = 20.0,
        read_timeout_seconds: float = 60.0,
        user_agent: str = USER_AGENT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            follow_redirects=True,
            timeout=httpx.Timeout(read_timeout_seconds, connect=connect_timeout_seconds),
            headers={"User-Agent": user_agent},
            transport=transport,
        )

    def fetch(self, url: str) -> FetchResponse:
        response = self._client.get(url)
        return FetchResponse(
            status_code=response.status_code,
            content=response.content,
            headers=dict(response.headers),
            url=str(response.url),
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpxDayFetcher:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


@dataclass(frozen=True)
class BackoffPolicy:
    initial_seconds: float = 30.0
    multiplier: float = 2.0
    max_seconds: float = 600.0
    max_retries: int = 12
    jitter_fraction: float = 0.2
    # Optional ceiling on total backoff spent on ONE day before giving up.
    max_total_seconds: float | None = None

    def delay(self, retry_index: int, rng: Callable[[], float] = random.random) -> float:
        base = min(self.max_seconds, self.initial_seconds * self.multiplier**retry_index)
        jittered = base * (1.0 + self.jitter_fraction * (2.0 * rng() - 1.0))
        return max(0.0, min(self.max_seconds, jittered))


def _retry_after_seconds(headers: Mapping[str, str]) -> float | None:
    for name, value in headers.items():
        if name.lower() == "retry-after":
            try:
                return max(0.0, float(str(value).strip()))
            except ValueError:
                return None
    return None


@dataclass(frozen=True)
class DayResult:
    day: date
    # "cached" | "known_empty" | "fetched" | "empty" | "failed" (every retry
    # used up; skipped for this run only - the next run asks again)
    outcome: str
    retries: int = 0
    reason: str | None = None
    records: int = 0
    remembered: bool = False

    @property
    def used_network(self) -> bool:
        return self.outcome in {"fetched", "empty", "failed"}


def _eta_seconds(
    to_fetch: int, network_days: int, network_seconds: float, min_delay_seconds: float
) -> float:
    remaining = max(0, to_fetch - network_days)
    per_day = network_seconds / network_days if network_days else 0.0
    # Every request after the first waits at least the minimum delay.
    return remaining * max(per_day, min_delay_seconds)


@dataclass
class DownloadStats:
    """Counters for one symbol and side."""

    symbol: str
    side: str
    total: int = 0
    to_fetch: int = 0
    done: int = 0
    fetched: int = 0
    cached: int = 0
    empty: int = 0
    failed: int = 0
    retries: int = 0
    network_days: int = 0
    network_seconds: float = 0.0
    min_delay_seconds: float = 1.5

    def eta_seconds(self) -> float:
        return _eta_seconds(
            self.to_fetch, self.network_days, self.network_seconds, self.min_delay_seconds
        )


@dataclass(frozen=True)
class FailedDay:
    symbol: str
    side: str
    day: date
    reason: str


@dataclass
class RunProgress:
    """Counters across every symbol and side of one run, for the overall ETA."""

    to_fetch: int = 0
    network_days: int = 0
    network_seconds: float = 0.0
    min_delay_seconds: float = 1.5
    failed_days: list[FailedDay] = field(default_factory=list)

    def eta_seconds(self) -> float:
        return _eta_seconds(
            self.to_fetch, self.network_days, self.network_seconds, self.min_delay_seconds
        )


class DukascopyDownloader:
    """Polite, resumable, single-threaded day-file downloader."""

    def __init__(
        self,
        store: HistoryStore,
        fetcher: DayFetcher,
        *,
        min_delay_seconds: float = 1.5,
        backoff: BackoffPolicy | None = None,
        skip_saturdays: bool = True,
        unsettled_days: int = 3,
        max_failed_days_in_a_row: int = 3,
        base_url: str = DATAFEED_BASE_URL,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: Callable[[], float] = random.random,
        today: Callable[[], date] | None = None,
        log: Callable[[str], None] | None = None,
    ) -> None:
        if min_delay_seconds < 0:
            raise ValueError("min_delay_seconds cannot be negative.")
        if max_failed_days_in_a_row < 0:
            raise ValueError("max_failed_days_in_a_row cannot be negative (0 = never stop).")
        self.store = store
        self.fetcher = fetcher
        self.min_delay_seconds = float(min_delay_seconds)
        self.backoff = backoff or BackoffPolicy()
        self.skip_saturdays = skip_saturdays
        # An empty answer for a very recent day may just mean "not
        # published yet", so it is not remembered as permanently empty.
        self.unsettled_days = unsettled_days
        # A day that fails after every retry is skipped so it cannot block the
        # rest of the run; this many in a row means the feed is refusing us
        # as a whole, so the run stops instead (0 = never stop).
        self.max_failed_days_in_a_row = max_failed_days_in_a_row
        self.base_url = base_url
        self._sleep = sleep
        self._clock = clock
        self._rng = rng
        self._today = today or (lambda: datetime.now(UTC).date())
        self._log = log or logger.warning
        self._last_response_at: float | None = None
        self._pause_before_next_seconds = 0.0
        self._failed_in_a_row = 0
        self._known_empty: dict[str, KnownEmptyDays] = {}
        self.run = RunProgress(min_delay_seconds=self.min_delay_seconds)

    def known_empty(self, symbol: str) -> KnownEmptyDays:
        key = normalize_symbol(symbol)
        if key not in self._known_empty:
            self._known_empty[key] = KnownEmptyDays(self.store, key)
        return self._known_empty[key]

    def candidate_days(self, start: date, end: date) -> list[date]:
        return list(iter_days(start, end, skip_saturdays=self.skip_saturdays))

    def needs_fetch(self, symbol: str, side: str, day: date) -> bool:
        if self.store.raw_path(symbol, side, day).exists():
            return False
        return not self.known_empty(symbol).contains(side, day)

    def plan(
        self, symbols: list[str], sides: list[str], start: date, end: date
    ) -> RunProgress:
        """Count the day files the whole run still has to ask for (overall ETA)."""
        days = self.candidate_days(start, end)
        self.run.to_fetch = sum(
            1
            for symbol in symbols
            for side in sides
            for day in days
            if self.needs_fetch(symbol, side, day)
        )
        return self.run

    def _fetch(self, url: str) -> FetchResponse:
        # The pause runs from the END of the previous answer: slow answers
        # are when the server struggles, and it still gets the full gap.
        if self._last_response_at is not None:
            gap = max(self.min_delay_seconds, self._pause_before_next_seconds)
            wait = self._last_response_at + gap - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._pause_before_next_seconds = 0.0
        try:
            return self.fetcher.fetch(url)
        finally:
            self._last_response_at = self._clock()

    def _empty(
        self, symbol: str, side: str, day: date, reason: str, retries: int
    ) -> DayResult:
        settled = day < self._today() - timedelta(days=self.unsettled_days)
        if settled:
            self.known_empty(symbol).add(side, day, reason)
        return DayResult(day, "empty", retries=retries, reason=reason, remembered=settled)

    def download_day(self, symbol: str, side: str, day: date) -> DayResult:
        symbol = normalize_symbol(symbol)
        side = normalize_side(side)
        raw_path = self.store.raw_path(symbol, side, day)
        if raw_path.exists():
            return DayResult(day, "cached")
        known = self.known_empty(symbol)
        if known.contains(side, day):
            return DayResult(day, "known_empty", reason=known.reason(side, day))

        url = day_url(symbol, day, side, base_url=self.base_url)
        retries = 0
        waited = 0.0
        while True:
            retry_after: float | None = None
            try:
                response = self._fetch(url)
            except RETRYABLE_REQUEST_ERRORS as exc:
                problem = f"{type(exc).__name__}: {exc}".rstrip(": ")
            else:
                status = response.status_code
                if status == 200:
                    if not response.content:
                        return self._empty(symbol, side, day, "empty_body", retries)
                    try:
                        records = decode_bi5(response.content)
                    except DukascopyDecodeError as exc:
                        problem = f"undecodable 200 body ({exc})"
                    else:
                        if len(records) == 0:
                            return self._empty(symbol, side, day, "no_records", retries)
                        if not bool((records["volume"] > 0).any()):
                            return self._empty(symbol, side, day, "all_zero_volume", retries)
                        atomic_write_bytes(raw_path, response.content)
                        return DayResult(day, "fetched", retries=retries, records=len(records))
                elif status in EMPTY_STATUS_CODES:
                    return self._empty(symbol, side, day, f"http_{status}", retries)
                elif status in RETRYABLE_STATUS_CODES:
                    problem = f"HTTP {status}"
                    retry_after = _retry_after_seconds(response.headers)
                else:
                    raise DukascopyUnexpectedStatus(
                        f"{symbol} {side} {day}: unexpected HTTP {status} from {url}"
                    )

            if retries >= self.backoff.max_retries:
                raise DukascopyRetryExhausted(
                    f"{symbol} {side} {day}: still failing after {retries} retries ({problem}).",
                    retries=retries,
                    problem=problem,
                )
            delay = self.backoff.delay(retries, self._rng)
            if retry_after is not None:
                delay = max(delay, min(retry_after, self.backoff.max_seconds))
            limit = self.backoff.max_total_seconds
            if limit is not None and waited + delay > limit:
                raise DukascopyRetryExhausted(
                    f"{symbol} {side} {day}: still failing after {retries} retries and "
                    f"{waited:.0f}s of backoff ({problem}).",
                    retries=retries,
                    problem=problem,
                )
            self._log(
                f"[{symbol} {side}] {day} {problem}; backing off {delay:.0f}s "
                f"(retry {retries + 1}/{self.backoff.max_retries})"
            )
            self._sleep(delay)
            waited += delay
            retries += 1

    def download_range(
        self,
        symbol: str,
        side: str,
        start: date,
        end: date,
        *,
        on_day: Callable[[DayResult, DownloadStats], None] | None = None,
    ) -> DownloadStats:
        """Download every missing day; a day that never succeeds is skipped.

        Skipped days are listed in self.run.failed_days and asked for again
        by the next run. Raises DukascopyRetryExhausted only when
        max_failed_days_in_a_row days fail back to back.
        """
        symbol = normalize_symbol(symbol)
        side = normalize_side(side)
        days = self.candidate_days(start, end)
        stats = DownloadStats(
            symbol=symbol,
            side=side,
            total=len(days),
            to_fetch=sum(1 for day in days if self.needs_fetch(symbol, side, day)),
            min_delay_seconds=self.min_delay_seconds,
        )
        for day in days:
            started = self._clock()
            try:
                result = self.download_day(symbol, side, day)
            except DukascopyRetryExhausted as exc:
                result = self._skip_failed_day(symbol, side, day, exc)
            else:
                if result.used_network:
                    self._failed_in_a_row = 0
            stats.done += 1
            stats.retries += result.retries
            if result.outcome == "cached":
                stats.cached += 1
            elif result.outcome == "fetched":
                stats.fetched += 1
            elif result.outcome == "failed":
                stats.failed += 1
            else:
                stats.empty += 1
            if result.used_network:
                elapsed = self._clock() - started
                stats.network_days += 1
                stats.network_seconds += elapsed
                self.run.network_days += 1
                self.run.network_seconds += elapsed
            if on_day is not None:
                on_day(result, stats)
        return stats

    def _skip_failed_day(
        self, symbol: str, side: str, day: date, exc: DukascopyRetryExhausted
    ) -> DayResult:
        self._failed_in_a_row += 1
        self.run.failed_days.append(FailedDay(symbol, side, day, str(exc)))
        limit = self.max_failed_days_in_a_row
        if limit and self._failed_in_a_row >= limit:
            raise DukascopyRetryExhausted(
                f"{self._failed_in_a_row} days in a row still failing after every retry "
                f"(last: {exc}) - the feed looks blocked.",
                retries=exc.retries,
                problem=exc.problem,
            ) from exc
        # One more full-length pause before anything else is asked for.
        self._pause_before_next_seconds = self.backoff.max_seconds
        self._log(
            f"{exc} Skipping it for this run (the next run asks again); "
            f"pausing {self.backoff.max_seconds:.0f}s before the next request."
        )
        return DayResult(day, "failed", retries=exc.retries, reason=exc.problem or str(exc))


# ---------------------------------------------------------------------------
# Compile (raw day files -> one compact file per symbol-side-year)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CompileResult:
    symbol: str
    side: str
    year: int
    path: Path
    days: int
    rows: int
    first_time: int | None
    last_time: int | None


def _day_code(day: date) -> int:
    return day.year * 10_000 + day.month * 100 + day.day


def _read_compiled(path: Path, names: tuple[str, ...]) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as data:
        arrays = {name: data[name] for name in names}
    for name, value in arrays.items():
        # NpzFile hands back raw bytes for a member that lost its .npy header.
        if not isinstance(value, np.ndarray):
            raise ValueError(f"{path.name}: member {name!r} is not a NumPy array")
    return arrays


def compiled_is_current(store: HistoryStore, symbol: str, side: str, year: int) -> bool:
    """True when the compiled year holds every raw day currently on disk.

    Raw days missing from disk do not make it stale: deleting raw files to
    save space must not silently shrink the compiled history.
    """
    path = store.compiled_path(symbol, side, year)
    if not path.exists():
        return False
    try:
        meta = _read_compiled(path, ("format_version", "source_days"))
    except COMPILED_READ_ERRORS:
        return False  # damaged: rebuild it from raw
    if int(meta["format_version"]) != COMPILED_FORMAT_VERSION:
        return False
    on_disk = {_day_code(day) for day in store.raw_days(symbol, side, year)}
    return on_disk.issubset(set(meta["source_days"].tolist()))


def compile_year(
    store: HistoryStore, symbol: str, side: str, year: int
) -> CompileResult | None:
    symbol = normalize_symbol(symbol)
    side = normalize_side(side)
    days = store.raw_days(symbol, side, year)
    if not days:
        return None

    times, columns = [], {name: [] for name in (*COMPILED_PRICE_COLUMNS, "volume")}
    for day in days:
        path = store.raw_path(symbol, side, day)
        try:
            records = decode_bi5(path.read_bytes())
        except DukascopyDecodeError as exc:
            raise DukascopyDecodeError(
                f"Cached file {path} is corrupt ({exc}); delete it and rerun the download."
            ) from exc
        records = records[records["volume"] > 0]
        times.append(day_epoch_seconds(day) + records["seconds"].astype(np.int64))
        for name in columns:
            columns[name].append(records[name])

    time_array = np.concatenate(times) if times else np.empty(0, dtype=np.int64)
    order = np.argsort(time_array, kind="stable")
    time_array = time_array[order]
    arrays: dict[str, np.ndarray] = {"time": time_array}
    for name, chunks in columns.items():
        dtype = np.float32 if name == "volume" else np.int32
        arrays[name] = np.concatenate(chunks).astype(dtype)[order]
    if len(time_array) > 1:
        keep = np.concatenate(([True], np.diff(time_array) != 0))
        arrays = {name: values[keep] for name, values in arrays.items()}
    arrays["source_days"] = np.array([_day_code(day) for day in days], dtype=np.int32)
    arrays["format_version"] = np.array(COMPILED_FORMAT_VERSION, dtype=np.int16)

    path = store.compiled_path(symbol, side, year)
    _atomic_write(path, lambda handle: np.savez_compressed(handle, **arrays))
    compiled_times = arrays["time"]
    return CompileResult(
        symbol=symbol,
        side=side,
        year=year,
        path=path,
        days=len(days),
        rows=len(compiled_times),
        first_time=int(compiled_times[0]) if len(compiled_times) else None,
        last_time=int(compiled_times[-1]) if len(compiled_times) else None,
    )


def compile_symbol(
    store: HistoryStore,
    symbol: str,
    side: str,
    *,
    years: list[int] | None = None,
) -> tuple[list[CompileResult], int]:
    """Rebuild stale or missing years. Returns (rebuilt, already_current_count)."""
    candidates = store.raw_years(symbol, side) if years is None else sorted(years)
    rebuilt: list[CompileResult] = []
    current = 0
    for year in candidates:
        if not store.raw_days(symbol, side, year):
            continue
        if compiled_is_current(store, symbol, side, year):
            current += 1
            continue
        result = compile_year(store, symbol, side, year)
        if result is not None:
            rebuilt.append(result)
    return rebuilt, current


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


def _to_utc_timestamp(value: object) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        return stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC")


def _empty_bars() -> pd.DataFrame:
    index = pd.DatetimeIndex([], dtype="datetime64[ns, UTC]", name="timestamp")
    return pd.DataFrame(np.empty((0, len(BAR_COLUMNS))), columns=BAR_COLUMNS, index=index)


def _shift_seconds(
    times: np.ndarray, tz_offset_hours: float, server_timezone: str | None
) -> np.ndarray:
    if server_timezone:
        try:
            zone = ZoneInfo(server_timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                f"Unknown server timezone {server_timezone!r}; use an IANA name "
                "such as Europe/Athens."
            ) from exc
        wall = pd.to_datetime(times, unit="s", utc=True).tz_convert(zone).tz_localize(None)
        return wall.as_unit("s").asi8.astype(np.int64)
    offset = int(round(float(tz_offset_hours) * 3600))
    return times + offset if offset else times


def _load_compiled_year(
    store: HistoryStore,
    symbol: str,
    side: str,
    year: int,
    names: tuple[str, ...],
    *,
    auto_compile: bool,
) -> dict[str, np.ndarray] | None:
    path = store.compiled_path(symbol, side, year)
    if auto_compile and not compiled_is_current(store, symbol, side, year):
        try:
            compile_year(store, symbol, side, year)
        except PermissionError as exc:
            # Windows: another process (a download's compile step, a second
            # backtest) holds the file. The existing year is still valid,
            # just missing the newest raw days; a later load rebuilds it.
            if not path.exists():
                raise
            logger.warning(
                "Could not rebuild %s (%s); using the existing compiled year.", path, exc
            )
    if not path.exists():
        return None
    try:
        return _read_compiled(path, names)
    except COMPILED_READ_ERRORS as exc:
        error: BaseException = exc
    # Damaged in a column the freshness check does not read: rebuild once.
    if auto_compile and store.raw_days(symbol, side, year):
        compile_year(store, symbol, side, year)
        try:
            return _read_compiled(path, names)
        except COMPILED_READ_ERRORS as exc:
            error = exc
    raise DukascopyHistoryError(
        f"Compiled file {path} is unreadable ({type(error).__name__}: {error}) and "
        "cannot be rebuilt from raw days; delete it and rerun "
        "scripts/download_dukascopy_history.py."
    ) from error


def _aggregate(
    times: np.ndarray, columns: dict[str, np.ndarray], period: int
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Group sorted minute rows into bars labelled by their open time."""
    buckets = (times // period) * period
    starts = np.concatenate(([0], np.flatnonzero(np.diff(buckets)) + 1))
    ends = np.concatenate((starts[1:], [len(times)])) - 1
    return buckets[starts], {
        "open": columns["open"][starts],
        "high": np.maximum.reduceat(columns["high"], starts),
        "low": np.minimum.reduceat(columns["low"], starts),
        "close": columns["close"][ends],
        "volume": np.add.reduceat(columns["volume"].astype(np.float64), starts),
    }


def load_bars(
    symbol: str,
    timeframe: str = "M1",
    start: object = None,
    end: object = None,
    tz_offset_hours: float = 0,
    side: str = "BID",
    *,
    server_timezone: str | None = None,
    root: str | Path | None = None,
    point_divisors: Mapping[str, float] | None = None,
    auto_compile: bool = True,
) -> pd.DataFrame:
    """Load Dukascopy history as OHLCV bars shaped like the MT5 backtest frames.

    Returns columns open, high, low, close, volume (all float64) on a sorted,
    unique DatetimeIndex named "timestamp" with dtype datetime64[ns, UTC] -
    the engine's convention (ai_trading_engine.indicators.technical) and
    exactly what scripts/backtest_fx_scalper.py's rates_to_frame builds.
    Bars are labelled by OPEN time; zero-volume minutes are dropped before
    resampling, so there are no weekend/holiday filler bars.

    tz_offset_hours shifts every timestamp before resampling so H4/D1
    boundaries can match a broker's server clock (MT5 timestamps are server
    wall time presented as UTC). Brokers on Eastern European time change
    offset with DST; pass server_timezone="Europe/Athens" instead of a fixed
    offset for those. start/end are compared with the returned (shifted)
    timestamps; the range is half-open: start <= bar open time < end.

    volume is Dukascopy's traded volume, not MT5's tick count; nothing in
    the engine reads it, but do not compare it with MT5 tick_volume.
    """
    symbol = normalize_symbol(symbol)
    side = normalize_side(side)
    timeframe = normalize_timeframe(timeframe)
    if server_timezone and tz_offset_hours:
        raise ValueError("Pass either tz_offset_hours or server_timezone, not both.")
    period = TIMEFRAME_SECONDS[timeframe]
    store = HistoryStore.at(root)
    divisor = point_divisor_for(symbol, point_divisors)

    start_ts = _to_utc_timestamp(start) if start is not None else None
    end_ts = _to_utc_timestamp(end) if end is not None else None
    if start_ts is not None and end_ts is not None and end_ts <= start_ts:
        raise ValueError("end must be after start.")

    years = sorted(set(store.raw_years(symbol, side)) | set(store.compiled_years(symbol, side)))
    if not years:
        raise DukascopyHistoryError(
            f"No Dukascopy {symbol} {side} history under {store.root}. "
            "Run scripts/download_dukascopy_history.py first."
        )
    # One day of margin either side covers any server-time offset.
    if start_ts is not None:
        years = [year for year in years if year >= (start_ts - pd.Timedelta(days=1)).year]
    if end_ts is not None:
        last_needed = (end_ts + pd.Timedelta(seconds=period) + pd.Timedelta(days=1)).year
        years = [year for year in years if year <= last_needed]

    names = ("time", *COMPILED_PRICE_COLUMNS, "volume")
    pieces: list[dict[str, np.ndarray]] = []
    for year in years:
        piece = _load_compiled_year(store, symbol, side, year, names, auto_compile=auto_compile)
        if piece is not None:
            pieces.append(piece)
    if not pieces:
        return _empty_bars()

    times = np.concatenate([piece["time"] for piece in pieces]).astype(np.int64)
    columns = {name: np.concatenate([piece[name] for piece in pieces]) for name in names[1:]}
    keep = columns["volume"] > 0
    times = _shift_seconds(times[keep], tz_offset_hours, server_timezone)
    columns = {name: values[keep] for name, values in columns.items()}

    # Minutes that can belong to a bar opening inside [start, end).
    window = np.ones(len(times), dtype=bool)
    if start_ts is not None:
        window &= times >= int(start_ts.timestamp())
    if end_ts is not None:
        window &= times < int(end_ts.timestamp()) + period
    times = times[window]
    columns = {name: values[window] for name, values in columns.items()}
    if len(times) == 0:
        return _empty_bars()
    if np.any(np.diff(times) < 0):
        order = np.argsort(times, kind="stable")
        times = times[order]
        columns = {name: values[order] for name, values in columns.items()}

    bar_times, bars = _aggregate(times, columns, period)
    in_range = np.ones(len(bar_times), dtype=bool)
    if start_ts is not None:
        in_range &= bar_times >= int(start_ts.timestamp())
    if end_ts is not None:
        in_range &= bar_times < int(end_ts.timestamp())

    index = pd.to_datetime(bar_times[in_range], unit="s", utc=True)
    index.name = "timestamp"
    frame = pd.DataFrame(
        {
            "open": bars["open"][in_range] / divisor,
            "high": bars["high"][in_range] / divisor,
            "low": bars["low"][in_range] / divisor,
            "close": bars["close"][in_range] / divisor,
            "volume": bars["volume"][in_range],
        },
        index=index,
    )[BAR_COLUMNS].astype("float64")
    frame.attrs.update(
        {
            "source": "dukascopy",
            "symbol": symbol,
            "side": side,
            "timeframe": timeframe,
            "tz_offset_hours": float(tz_offset_hours),
            "server_timezone": server_timezone,
        }
    )
    return frame
