"""Offline tests for scripts/history_source.py - the Dukascopy adapter the
reference backtests read when run with --source dukascopy.

Every test builds its own tiny history store in tmp_path with the feed's
exact on-wire record layout (">5if": seconds, open, CLOSE, low, high,
volume), so nothing here needs the real 10-year download or MetaTrader5.
"""

from __future__ import annotations

import lzma
import struct
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.services.dukascopy_history import HistoryStore, atomic_write_bytes

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import history_source as hs  # noqa: E402

UTC = "UTC"


def bi5(rows) -> bytes:
    raw = b"".join(struct.pack(">5if", *row) for row in rows)
    return lzma.compress(raw, format=lzma.FORMAT_ALONE)


def minute_rows(first_minute: int, count: int, *, base: int = 1_900_000, step: int = 10):
    """`count` consecutive traded minutes from minute-of-day `first_minute`.

    Prices rise by `step` points a minute, so every bar's open/close/high/low
    can be predicted exactly (XAUUSD: 1e3 points per dollar).
    """
    rows = []
    for i in range(count):
        open_ = base + (first_minute + i) * step
        rows.append(
            ((first_minute + i) * 60, open_, open_ + step, open_ - 3, open_ + step + 3, 1.0)
        )
    return rows


@pytest.fixture
def store(tmp_path) -> HistoryStore:
    return HistoryStore(tmp_path / "dukascopy")


def write_day(store: HistoryStore, day: date, rows, symbol: str = "XAUUSD") -> None:
    atomic_write_bytes(store.raw_path(symbol, "BID", day), bi5(rows))


def frames(store, timeframes, start, end, **kwargs):
    kwargs.setdefault("auto_compile", True)
    return hs.get_frames("XAUUSD", timeframes, start, end, root=store.root, **kwargs)


def mt5_rates_to_frame(rates) -> pd.DataFrame:
    """Verbatim copy of the reference scripts' rates_to_frame (they all share it)."""
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    return frame.set_index("timestamp").sort_index()


MT5_RATES_DTYPE = np.dtype(
    [
        ("time", "<i8"),
        ("open", "<f8"),
        ("high", "<f8"),
        ("low", "<f8"),
        ("close", "<f8"),
        ("tick_volume", "<u8"),
        ("spread", "<i4"),
        ("real_volume", "<u8"),
    ]
)


# ---------------------------------------------------------------------------
# Frame shape
# ---------------------------------------------------------------------------


def test_frame_has_exactly_the_mt5_rates_to_frame_shape(store):
    write_day(store, date(2024, 1, 9), minute_rows(600, 180))
    reference = mt5_rates_to_frame(np.zeros(3, dtype=MT5_RATES_DTYPE))

    for timeframe, frame in frames(
        store, ["M1", "M5", "H1", "H4"], "2024-01-01", "2024-02-01"
    ).items():
        assert list(frame.columns) == list(reference.columns), timeframe
        assert frame.dtypes.to_dict() == reference.dtypes.to_dict(), timeframe
        assert str(frame.index.dtype) == str(reference.index.dtype) == "datetime64[ns, UTC]"
        assert frame.index.name == reference.index.name == "timestamp"
        assert frame.index.is_monotonic_increasing and frame.index.is_unique
        assert (frame["time"].to_numpy() == frame.index.asi8 // 1_000_000_000).all()
        assert not frame[["open", "high", "low", "close"]].isna().to_numpy().any()
        assert (frame["spread"] == 0).all() and (frame["real_volume"] == 0).all()


def test_prices_and_open_time_labels_survive_the_reshape(store):
    write_day(store, date(2024, 1, 9), minute_rows(600, 120))  # 10:00-11:59 UTC

    h1 = frames(store, ["H1"], "2024-01-01", "2024-02-01", server_timezone=None)["H1"]

    assert list(h1.index) == [
        pd.Timestamp("2024-01-09 10:00", tz=UTC),
        pd.Timestamp("2024-01-09 11:00", tz=UTC),
    ]
    first = h1.iloc[0]
    assert first["open"] == pytest.approx((1_900_000 + 600 * 10) / 1e3)
    assert first["close"] == pytest.approx((1_900_000 + 659 * 10 + 10) / 1e3)
    assert first["high"] == pytest.approx((1_900_000 + 659 * 10 + 13) / 1e3)
    assert first["low"] == pytest.approx((1_900_000 + 600 * 10 - 3) / 1e3)


# ---------------------------------------------------------------------------
# Clock: Europe/Athens server time, so H4/D1 line up with MT5 bars
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "utc_offset_hours"),
    [(date(2024, 1, 9), 2), (date(2024, 7, 9), 3)],  # EET in winter, EEST in summer
)
def test_h4_and_d1_open_on_server_time_boundaries_across_dst(store, day, utc_offset_hours):
    # 19:00 UTC -> 03:59 UTC next day: crosses the server midnight either way.
    write_day(store, day, minute_rows(19 * 60, 5 * 60))
    next_day = date.fromordinal(day.toordinal() + 1)
    write_day(store, next_day, minute_rows(0, 4 * 60, base=2_000_000))

    got = frames(store, ["H4", "D1"], "2024-01-01", "2024-12-31")
    h4, d1 = got["H4"], got["D1"]

    server_midnight_utc = pd.Timestamp(next_day, tz=UTC) - pd.Timedelta(hours=utc_offset_hours)
    # D1: labelled server midnight; the boundary sits at 24:00 - offset UTC.
    assert list(d1.index) == [pd.Timestamp(day, tz=UTC), pd.Timestamp(next_day, tz=UTC)]
    last_minute_before = server_midnight_utc - pd.Timedelta(minutes=1)
    expected_close = (
        1_900_000 + (last_minute_before.hour * 60 + last_minute_before.minute) * 10 + 10
    ) / 1e3
    assert d1["close"].iloc[0] == pytest.approx(expected_close)
    # H4: every bar opens on a server 00/04/08/12/16/20 boundary.
    assert set(h4.index.hour) <= {0, 4, 8, 12, 16, 20}
    assert (h4.index.minute == 0).all()
    assert pd.Timestamp(next_day, tz=UTC) in h4.index  # the server-midnight H4 bar
    first_h4_after_midnight = h4.loc[pd.Timestamp(next_day, tz=UTC)]
    assert first_h4_after_midnight["open"] == pytest.approx(
        (1_900_000 + (server_midnight_utc.hour * 60) * 10) / 1e3
    )


def test_server_clock_matches_session_labels_the_strategies_were_tuned_on(store):
    """10:00 server time in January is 08:00 UTC; the bar is labelled 10:00."""
    write_day(store, date(2024, 1, 9), minute_rows(8 * 60, 60))

    m1 = frames(store, ["M1"], "2024-01-01", "2024-02-01")["M1"]

    assert m1.index[0] == pd.Timestamp("2024-01-09 10:00", tz=UTC)


# ---------------------------------------------------------------------------
# No lookahead in multi-timeframe joins
# ---------------------------------------------------------------------------


def test_closed_context_never_hands_out_a_bar_that_has_not_closed(store):
    write_day(store, date(2024, 1, 9), minute_rows(0, 24 * 60))
    got = frames(store, ["M1", "H4"], "2024-01-01", "2024-02-01")
    m1, h4 = got["M1"], got["H4"]
    duration = pd.Timedelta(hours=4)

    for open_time in m1.index[::7]:
        decision = open_time + pd.Timedelta(minutes=1)  # the M1 bar's close
        context = hs.closed_context(h4, "H4", decision)
        assert (context.index + duration <= decision).all()
        following = h4.index[len(context)] if len(context) < len(h4) else None
        assert following is None or following + duration > decision


def test_a_closed_h4_bar_contains_no_minute_after_its_close(store):
    rows = minute_rows(0, 24 * 60)
    spike_minute = 4 * 60 - 2 * 60  # 02:00 UTC = 04:00 server: first minute of the next H4 bar
    seconds, open_, close, low, high, volume = rows[spike_minute]
    rows[spike_minute] = (seconds, open_, close, low, high + 500_000, volume)
    write_day(store, date(2024, 1, 9), rows)

    h4 = frames(store, ["H4"], "2024-01-01", "2024-02-01")["H4"]

    before = h4.loc[pd.Timestamp("2024-01-09 00:00", tz=UTC)]
    after = h4.loc[pd.Timestamp("2024-01-09 04:00", tz=UTC)]
    assert after["high"] > 2_000  # the spike lands in the bar that opens with it
    assert before["high"] < 2_000  # ...and never in the one that closed before it


# ---------------------------------------------------------------------------
# Warm-up, guards, argument parsing
# ---------------------------------------------------------------------------


def test_warmup_returns_exactly_the_requested_bars_before_start(store):
    for offset in range(5):
        write_day(store, date(2024, 1, 8 + offset), minute_rows(8 * 60, 8 * 60))

    start, end = pd.Timestamp("2024-01-11", tz=UTC), pd.Timestamp("2024-01-13", tz=UTC)
    h1 = frames(store, ["H1"], start, end, warmup_bars={"H1": 11})["H1"]
    plain = frames(store, ["H1"], start, end)["H1"]

    assert (h1.index < start).sum() == 11
    assert h1[h1.index >= start].equals(plain)
    assert h1.index.max() < end


def test_unverified_symbols_are_refused(store):
    write_day(store, date(2024, 1, 9), minute_rows(600, 60, base=110_000), symbol="NZDUSD")

    with pytest.raises(hs.HistorySourceError, match="VERIFIED_SYMBOLS"):
        hs.get_frame("NZDUSD", "H1", "2024-01-01", "2024-02-01", root=store.root, auto_compile=True)
    frame = hs.get_frame(
        "NZDUSD",
        "H1",
        "2024-01-01",
        "2024-02-01",
        root=store.root,
        auto_compile=True,
        allow_unverified=True,
    )
    assert len(frame) == 1


def test_read_only_by_default_refuses_stale_compiled_history(store):
    write_day(store, date(2024, 1, 9), minute_rows(600, 60))

    with pytest.raises(hs.HistorySourceError, match="compile"):
        hs.get_frame("XAUUSD", "H1", "2024-01-01", "2024-02-01", root=store.root)
    assert not (store.root / "compiled").exists()  # nothing was written

    hs.get_frame("XAUUSD", "H1", "2024-01-01", "2024-02-01", root=store.root, auto_compile=True)
    assert len(hs.get_frame("XAUUSD", "H1", "2024-01-01", "2024-02-01", root=store.root)) == 1


@pytest.mark.parametrize(
    "argv",
    [
        ["--source", "dukascopy", "--start", "2016-01-01", "--end", "2021-11-01"],
        ["--symbol=AUDJPY", "--source=dukascopy", "--start=2016-01-01", "--end=2021-11-01"],
    ],
)
def test_parse_source_args_accepts_both_flag_styles(argv):
    source, start, end = hs.parse_source_args(argv)
    assert source == "dukascopy"
    assert start == pd.Timestamp("2016-01-01", tz=UTC)
    assert end == pd.Timestamp("2021-11-01", tz=UTC)


def test_parse_source_args_defaults_to_mt5_and_requires_a_range_for_dukascopy():
    assert hs.parse_source_args(["--symbol=AUDJPY"]) == ("mt5", None, None)
    with pytest.raises(SystemExit):
        hs.parse_source_args(["--source", "dukascopy"])
    with pytest.raises(SystemExit):
        hs.parse_source_args(["--source", "csv"])
