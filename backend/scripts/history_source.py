"""Shared history source for the reference backtest scripts: Dukascopy bars
shaped exactly like each script's MT5 ``rates_to_frame`` output.

Why this exists: the reference backtests (backtest_carry_trade.py,
backtest_gold_1.py, backtest_precision_sl_tp.py, ...) were tuned on whatever
history the MT5 demo terminal keeps (roughly 2021-11 onward, XAUUSD M1 only
from 2023-04). Dukascopy gives ten free years. This module lets those same
scripts - same strategy code, same SL/TP building, same exits - run on that
deeper history, with only the data source swapped. MT5 stays every script's
default; nothing here imports MetaTrader5.

Frame shape (identical to ``rates_to_frame(mt5.copy_rates_*(...))``):
  index    "timestamp", datetime64[ns, UTC], bar OPEN time, sorted, unique
  columns  time (int64 epoch seconds of the index), open/high/low/close
           (float64), tick_volume (uint64), spread (int32), real_volume (uint64)

Clock: bars are labelled in broker SERVER time presented as UTC, exactly like
MT5 does. MetaQuotes-Demo runs on Eastern European time with DST, so the
default server_timezone is "Europe/Athens". That is what makes H4 bars open
at 00/04/08/12/16/20 and D1 bars at 00:00 server time, like the MT5 bars the
strategies were built on, and it keeps quirks such as session_of() reading
server time as UTC identical to what the strategies saw during design.

Volume columns are NOT MT5 tick counts: tick_volume is Dukascopy's traded
volume rounded to an integer, spread and real_volume are 0 (the data is BID
only; spread is modelled by each backtest's own cost settings). No strategy
or engine code reads these columns - they exist only so the frame has the
same shape. Read-only: compiled history is never rebuilt from here unless
the caller passes auto_compile=True.

Usage from a reference script:
    from history_source import get_frames, parse_source_args
    source, start, end = parse_source_args(sys.argv[1:])
    if source == "dukascopy":
        frames = get_frames("XAUUSD", ["M1", "H4"], start, end,
                            warmup_bars={"M1": 300, "H4": 3000})
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.dukascopy_history import (  # noqa: E402
    TIMEFRAME_SECONDS,
    HistoryStore,
    compiled_is_current,
    load_bars,
    normalize_symbol,
    normalize_timeframe,
)

DEFAULT_SERVER_TIMEZONE = "Europe/Athens"
SOURCES = ("mt5", "dukascopy")

# Symbols whose Dukascopy BID history has been checked end to end
# (2016-01-03 -> 2026-11-05, ~373k M1 bars a year, gaps only at Christmas /
# New Year). Other symbols may still be mid-download; a partial history
# would silently produce a shorter backtest, so they are refused unless the
# caller passes allow_unverified=True. Add a symbol here only after checking
# its coverage the same way.
VERIFIED_SYMBOLS = ("XAUUSD", "AUDJPY", "EURUSD", "GBPUSD", "USDJPY")

# Exactly the columns and dtypes rates_to_frame produces from a MetaTrader5
# rates record array (time <i8, OHLC <f8, tick_volume <u8, spread <i4,
# real_volume <u8).
MT5_FRAME_DTYPES: dict[str, str] = {
    "time": "int64",
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "tick_volume": "uint64",
    "spread": "int32",
    "real_volume": "uint64",
}
MT5_FRAME_COLUMNS = list(MT5_FRAME_DTYPES)

# Calendar slack when converting a warm-up bar count into a start date: FX
# trades ~5 of 7 days, plus holidays and thin days with missing minutes.
_WARMUP_CALENDAR_FACTOR = 7.0 / 5.0 * 1.6
_WARMUP_EXTRA_DAYS = 10


class HistorySourceError(RuntimeError):
    pass


def to_utc_timestamp(value: object) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def mt5_shaped(bars: pd.DataFrame) -> pd.DataFrame:
    """load_bars output -> the exact shape of an MT5 rates_to_frame frame."""
    index = bars.index
    if not isinstance(index, pd.DatetimeIndex) or str(index.dtype) != "datetime64[ns, UTC]":
        raise HistorySourceError(f"expected a datetime64[ns, UTC] index, got {index.dtype}")
    ohlc = bars[["open", "high", "low", "close"]]
    if ohlc.isna().to_numpy().any():
        raise HistorySourceError("history contains NaN prices")
    frame = pd.DataFrame(
        {
            "time": (index.asi8 // 1_000_000_000).astype("int64"),
            "open": ohlc["open"].to_numpy(dtype="float64"),
            "high": ohlc["high"].to_numpy(dtype="float64"),
            "low": ohlc["low"].to_numpy(dtype="float64"),
            "close": ohlc["close"].to_numpy(dtype="float64"),
            "tick_volume": np.rint(bars["volume"].to_numpy(dtype="float64"))
            .clip(min=0)
            .astype("uint64"),
            "spread": np.zeros(len(bars), dtype="int32"),
            "real_volume": np.zeros(len(bars), dtype="uint64"),
        },
        index=index.copy(),
    )
    frame.index.name = "timestamp"
    frame.attrs.update(bars.attrs)
    return frame


def _require_compiled(store: HistoryStore, symbol: str, side: str, years: Iterable[int]) -> None:
    stale = [
        year
        for year in years
        if store.raw_days(symbol, side, year) and not compiled_is_current(store, symbol, side, year)
    ]
    if stale:
        raise HistorySourceError(
            f"Compiled Dukascopy history for {symbol} {side} is missing or older than the raw "
            f"days for {stale}. Run 'python scripts/download_dukascopy_history.py --compile-only "
            f"--symbols {symbol}' (writes under {store.root}) or pass auto_compile=True."
        )


def history_years(symbol: str, side: str = "BID", root: str | Path | None = None) -> list[int]:
    store = HistoryStore.at(root)
    return sorted(set(store.raw_years(symbol, side)) | set(store.compiled_years(symbol, side)))


def get_frame(
    symbol: str,
    timeframe: str,
    start: object,
    end: object,
    *,
    warmup_bars: int = 0,
    server_timezone: str | None = DEFAULT_SERVER_TIMEZONE,
    side: str = "BID",
    root: str | Path | None = None,
    auto_compile: bool = False,
    allow_unverified: bool = False,
) -> pd.DataFrame:
    """Bars with open time in [start, end), plus exactly ``warmup_bars`` bars
    before start (fewer only where the history itself begins later)."""
    symbol = normalize_symbol(symbol)
    if symbol not in VERIFIED_SYMBOLS and not allow_unverified:
        raise HistorySourceError(
            f"{symbol} is not in VERIFIED_SYMBOLS {VERIFIED_SYMBOLS}: its Dukascopy history has "
            "not been checked for completeness (it may still be downloading)."
        )
    timeframe = normalize_timeframe(timeframe)
    start_ts = to_utc_timestamp(start)
    end_ts = to_utc_timestamp(end)
    if end_ts <= start_ts:
        raise HistorySourceError("end must be after start")
    period = TIMEFRAME_SECONDS[timeframe]
    load_start = start_ts
    if warmup_bars > 0:
        load_start = (
            start_ts
            - pd.Timedelta(seconds=int(warmup_bars * period * _WARMUP_CALENDAR_FACTOR))
            - pd.Timedelta(days=_WARMUP_EXTRA_DAYS)
        )

    store = HistoryStore.at(root)
    if not auto_compile:
        years = range(load_start.year - 1, end_ts.year + 2)
        _require_compiled(store, symbol, side, years)
    bars = load_bars(
        symbol,
        timeframe,
        load_start,
        end_ts,
        side=side,
        server_timezone=server_timezone,
        root=root,
        auto_compile=auto_compile,
    )
    if warmup_bars > 0 and len(bars):
        first_in_range = int(bars.index.searchsorted(start_ts, side="left"))
        bars = bars.iloc[max(0, first_in_range - warmup_bars) :]
    return mt5_shaped(bars)


def get_frames(
    symbol: str,
    timeframes: Sequence[str],
    start: object,
    end: object,
    *,
    warmup_bars: Mapping[str, int] | None = None,
    server_timezone: str | None = DEFAULT_SERVER_TIMEZONE,
    side: str = "BID",
    root: str | Path | None = None,
    auto_compile: bool = False,
    allow_unverified: bool = False,
) -> dict[str, pd.DataFrame]:
    """{timeframe: MT5-shaped frame} for one symbol, all on the same clock."""
    warmup = {normalize_timeframe(k): int(v) for k, v in (warmup_bars or {}).items()}
    frames: dict[str, pd.DataFrame] = {}
    for timeframe in timeframes:
        tf = normalize_timeframe(timeframe)
        frames[tf] = get_frame(
            symbol,
            tf,
            start,
            end,
            warmup_bars=warmup.get(tf, 0),
            server_timezone=server_timezone,
            side=side,
            root=root,
            auto_compile=auto_compile,
            allow_unverified=allow_unverified,
        )
    return frames


def closed_context(
    context: pd.DataFrame,
    context_timeframe: str,
    decision_time: object,
) -> pd.DataFrame:
    """Context bars already CLOSED at decision_time (bar open + duration <= it).

    This is what the live runner sees: it reads every timeframe with
    copy_rates_from_pos(..., start_pos=1), i.e. closed candles only.
    """
    duration = pd.Timedelta(seconds=TIMEFRAME_SECONDS[normalize_timeframe(context_timeframe)])
    cutoff = int((context.index + duration).searchsorted(to_utc_timestamp(decision_time), "right"))
    return context.iloc[:cutoff]


def parse_source_args(argv: Sequence[str]) -> tuple[str, pd.Timestamp | None, pd.Timestamp | None]:
    """--source/--start/--end in either '--x value' or '--x=value' form.

    The reference scripts parse their own flags with startswith("--x=")
    checks, so this only picks these three out and ignores everything else.
    Defaults: MT5, no range.
    """
    values: dict[str, str] = {}
    args = list(argv)
    for position, arg in enumerate(args):
        for name in ("source", "start", "end"):
            flag = f"--{name}"
            if arg.startswith(flag + "="):
                values[name] = arg.split("=", 1)[1]
            elif arg == flag and position + 1 < len(args):
                values[name] = args[position + 1]
    source = values.get("source", "mt5").strip().lower()
    if source not in SOURCES:
        raise SystemExit(f"--source must be one of {SOURCES}, got {source!r}")
    start = to_utc_timestamp(values["start"]) if "start" in values else None
    end = to_utc_timestamp(values["end"]) if "end" in values else None
    if source == "dukascopy" and (start is None or end is None):
        raise SystemExit("--source dukascopy needs --start and --end (e.g. 2016-01-01 2021-11-01)")
    return source, start, end


def output_dir(run_name: str) -> Path:
    """backend/data/validation/<run_name>/ in THIS checkout (git-ignored)."""
    folder = Path(__file__).resolve().parents[1] / "data" / "validation" / run_name
    folder.mkdir(parents=True, exist_ok=True)
    return folder
