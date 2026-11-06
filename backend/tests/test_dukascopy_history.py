"""Offline tests for the Dukascopy history layer - no network anywhere.

Payloads are built here with struct + lzma in the exact on-wire layout
(">5if": seconds, open, CLOSE, low, high, volume), and the fetcher, clock
and sleep are fakes, so backoff is checked without waiting for it.
"""

from __future__ import annotations

import json
import lzma
import os
import struct
from datetime import date
from uuid import uuid4

import httpx
import numpy as np
import pandas as pd
import pytest

from app.services import dukascopy_history as dh
from app.services.dukascopy_history import (
    BackoffPolicy,
    DukascopyDecodeError,
    DukascopyDownloader,
    DukascopyHistoryError,
    DukascopyRetryExhausted,
    DukascopyUnexpectedStatus,
    FetchResponse,
    HistoryStore,
    KnownEmptyDays,
    atomic_write_bytes,
    compile_year,
    compiled_is_current,
    day_url,
    decode_bi5,
    load_bars,
    point_divisor_for,
)
from app.services.windows_named_mutex import WindowsNamedMutex
from scripts import download_dukascopy_history as cli

TODAY = date(2026, 11, 6)


def bi5(rows: list[tuple[int, int, int, int, int, float]]) -> bytes:
    """rows: (seconds, open, close, low, high, volume) - the feed's own order."""
    raw = b"".join(struct.pack(">5if", *row) for row in rows)
    return lzma.compress(raw, format=lzma.FORMAT_ALONE)


def minutes(
    first_minute: int, count: int, *, base: int = 110_000, volume: float | None = None
) -> list[tuple[int, int, int, int, int, float]]:
    """count consecutive minutes from first_minute (minute-of-day) with known prices."""
    rows = []
    for i in range(count):
        open_ = base + i
        rows.append(
            (
                (first_minute + i) * 60,
                open_,
                open_ + 5,
                open_ - 10,
                open_ + 10,
                float(i + 1) if volume is None else volume,
            )
        )
    return rows


def write_day(store: HistoryStore, symbol: str, day: date, rows, side: str = "BID") -> None:
    atomic_write_bytes(store.raw_path(symbol, side, day), bi5(rows))


def ok(rows=None) -> FetchResponse:
    return FetchResponse(200, bi5(rows if rows is not None else minutes(0, 3)))


class FakeTime:
    def __init__(self) -> None:
        self.now = 1_000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeFetcher:
    """Answers from a list in order, or from a callable(url)."""

    def __init__(self, script) -> None:
        self.script = script
        self.urls: list[str] = []

    def fetch(self, url: str) -> FetchResponse:
        self.urls.append(url)
        item = self.script(url) if callable(self.script) else self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class NoNetwork:
    def fetch(self, url: str) -> FetchResponse:
        raise AssertionError(f"unexpected request for {url}")


@pytest.fixture
def store(tmp_path) -> HistoryStore:
    return HistoryStore(tmp_path / "dukascopy")


def make_downloader(store, fetcher, timer=None, logs=None, **kwargs) -> DukascopyDownloader:
    timer = timer or FakeTime()
    return DukascopyDownloader(
        store,
        fetcher,
        min_delay_seconds=kwargs.pop("min_delay_seconds", 1.5),
        sleep=timer.sleep,
        clock=timer.clock,
        rng=lambda: 0.5,  # jitter factor exactly 1.0
        today=lambda: TODAY,
        log=(logs if logs is not None else []).append,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# URL, decoder, divisors
# ---------------------------------------------------------------------------


def test_day_url_uses_zero_based_month():
    assert day_url("EURUSD", date(2024, 1, 2)) == (
        "http://datafeed.dukascopy.com/datafeed/EURUSD/2024/00/02/BID_candles_min_1.bi5"
    )
    assert day_url("xauusd", date(2023, 12, 31), "ask").endswith(
        "/XAUUSD/2023/11/31/ASK_candles_min_1.bi5"
    )


def test_decoder_reads_open_close_low_high_order():
    payload = bi5(
        [
            (0, 110366, 110370, 110350, 110380, 12.5),
            (60, 110370, 110360, 110355, 110375, 0.0),
        ]
    )

    records = decode_bi5(payload)

    assert len(records) == 2
    assert records.dtype == dh.MINUTE_RECORD_DTYPE
    first = records[0]
    assert (int(first["seconds"]), int(first["open"]), int(first["close"])) == (0, 110366, 110370)
    assert (int(first["low"]), int(first["high"])) == (110350, 110380)
    assert float(first["volume"]) == pytest.approx(12.5)
    assert int(records[1]["seconds"]) == 60
    assert float(records[1]["volume"]) == 0.0


def test_decoder_rejects_garbage_and_truncated_payloads():
    assert len(decode_bi5(b"")) == 0
    with pytest.raises(DukascopyDecodeError):
        decode_bi5(b"<html>blocked</html>")
    with pytest.raises(DukascopyDecodeError):
        decode_bi5(lzma.compress(b"x" * 25, format=lzma.FORMAT_ALONE))
    with pytest.raises(DukascopyDecodeError):
        decode_bi5(bi5([(86_400, 1, 1, 1, 1, 1.0)]))


def test_point_divisors_table_rule_and_overrides():
    for symbol in ("EURUSD", "GBPUSD", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD"):
        assert point_divisor_for(symbol) == 100_000.0
    for symbol in ("USDJPY", "EURJPY", "GBPJPY", "AUDJPY", "XAUUSD"):
        assert dh.POINT_DIVISORS[symbol] == 1_000.0
        assert point_divisor_for(symbol) == 1_000.0
    assert point_divisor_for("sgdjpy") == 1_000.0  # any JPY quote, even off-table
    assert point_divisor_for("XAGUSD", {"xagusd": 1_000}) == 1_000.0
    assert point_divisor_for("EURUSD", {"EURUSD": 10_000}) == 10_000.0


# ---------------------------------------------------------------------------
# Download: resume, known-empty memory, politeness, backoff
# ---------------------------------------------------------------------------


def test_resume_skips_cached_days_and_saturdays(store):
    write_day(store, "EURUSD", date(2024, 1, 2), minutes(0, 3))
    fetcher = FakeFetcher(lambda url: ok())

    stats = make_downloader(store, fetcher).download_range(
        "EURUSD", "BID", date(2024, 1, 1), date(2024, 1, 7)
    )

    fetched_days = [url.split("/EURUSD/")[1][:10] for url in fetcher.urls]
    assert fetched_days == ["2024/00/01", "2024/00/03", "2024/00/04", "2024/00/05", "2024/00/07"]
    assert (stats.total, stats.to_fetch, stats.fetched, stats.cached) == (6, 5, 5, 1)
    assert not store.raw_path("EURUSD", "BID", date(2024, 1, 6)).exists()  # Saturday

    rerun = make_downloader(store, NoNetwork()).download_range(
        "EURUSD", "BID", date(2024, 1, 1), date(2024, 1, 7)
    )
    assert (rerun.to_fetch, rerun.cached, rerun.fetched) == (0, 6, 0)


def test_known_empty_days_are_remembered_across_restarts(store):
    responses = {
        "2024/11/25": FetchResponse(404, b""),
        "2024/11/26": FetchResponse(200, b""),
        "2024/11/27": FetchResponse(200, bi5(minutes(0, 5, volume=0.0))),
    }
    fetcher = FakeFetcher(lambda url: responses[url.split("/EURUSD/")[1][:10]])

    stats = make_downloader(store, fetcher).download_range(
        "EURUSD", "BID", date(2024, 12, 25), date(2024, 12, 27)
    )

    assert (stats.fetched, stats.empty) == (0, 3)
    state = json.loads(store.state_path("EURUSD").read_text(encoding="utf-8"))
    assert state["known_empty"]["BID"] == {
        "2024-12-25": "http_404",
        "2024-12-26": "empty_body",
        "2024-12-27": "all_zero_volume",
    }
    assert store.raw_days("EURUSD", "BID", 2024) == []  # empties never pose as cached data

    rerun = make_downloader(store, NoNetwork()).download_range(
        "EURUSD", "BID", date(2024, 12, 25), date(2024, 12, 27)
    )
    assert (rerun.to_fetch, rerun.empty) == (0, 3)
    assert KnownEmptyDays(store, "EURUSD").count("ASK") == 0


def test_recent_empty_day_is_not_remembered(store):
    fetcher = FakeFetcher([FetchResponse(404, b"")])

    result = make_downloader(store, fetcher).download_day("EURUSD", "BID", date(2026, 11, 5))

    assert result.outcome == "empty" and not result.remembered
    assert make_downloader(store, NoNetwork()).needs_fetch("EURUSD", "BID", date(2026, 11, 5))


def test_min_delay_between_requests(store):
    timer = FakeTime()
    downloader = make_downloader(store, FakeFetcher(lambda url: ok()), timer, min_delay_seconds=1.5)

    downloader.download_range("EURUSD", "BID", date(2024, 1, 1), date(2024, 1, 3))

    assert timer.sleeps == [1.5, 1.5]


def test_backoff_on_429_then_200(store):
    timer, logs = FakeTime(), []
    fetcher = FakeFetcher([FetchResponse(429, b"slow down"), ok()])

    result = make_downloader(store, fetcher, timer, logs).download_day(
        "EURUSD", "BID", date(2024, 1, 2)
    )

    assert result.outcome == "fetched" and result.retries == 1
    assert timer.sleeps == [30.0]  # backoff only; it already exceeds the min delay
    assert len(fetcher.urls) == 2
    assert "HTTP 429" in logs[0] and "backing off 30s" in logs[0]
    assert store.raw_path("EURUSD", "BID", date(2024, 1, 2)).exists()


def test_transient_errors_back_off_exponentially_then_continue(store):
    timer = FakeTime()
    fetcher = FakeFetcher(
        [
            httpx.ConnectTimeout("connect timed out"),
            httpx.ConnectError("connection refused"),
            FetchResponse(503, b""),
            FetchResponse(200, b"<html>not lzma</html>"),
            ok(),
        ]
    )

    result = make_downloader(store, fetcher, timer).download_day("EURUSD", "BID", date(2024, 1, 2))

    assert result.outcome == "fetched" and result.retries == 4
    assert timer.sleeps == [30.0, 60.0, 120.0, 240.0]


def test_backoff_policy_jitter_and_cap():
    policy = BackoffPolicy()
    assert [policy.delay(i, lambda: 0.5) for i in range(7)] == [30, 60, 120, 240, 480, 600, 600]
    assert policy.delay(0, lambda: 0.0) == pytest.approx(24.0)
    assert policy.delay(0, lambda: 1.0) == pytest.approx(36.0)
    assert policy.delay(9, lambda: 1.0) == 600.0  # jitter never breaks the cap


def test_retry_after_header_is_honoured(store):
    timer = FakeTime()
    fetcher = FakeFetcher([FetchResponse(429, b"", {"Retry-After": "120"}), ok()])

    make_downloader(store, fetcher, timer).download_day("EURUSD", "BID", date(2024, 1, 2))

    assert timer.sleeps == [120.0]


def test_retry_exhaustion_stops_instead_of_hammering(store):
    timer = FakeTime()
    fetcher = FakeFetcher(lambda url: FetchResponse(429, b""))
    downloader = make_downloader(store, fetcher, timer, backoff=BackoffPolicy(max_retries=3))

    with pytest.raises(DukascopyRetryExhausted, match="after 3 retries"):
        downloader.download_day("EURUSD", "BID", date(2024, 1, 2))

    assert len(fetcher.urls) == 4
    assert timer.sleeps == [30.0, 60.0, 120.0]
    # A refused day is neither cached nor remembered as empty: the next run retries it.
    assert downloader.needs_fetch("EURUSD", "BID", date(2024, 1, 2))


def test_total_backoff_budget(store):
    timer = FakeTime()
    fetcher = FakeFetcher(lambda url: FetchResponse(429, b""))
    downloader = make_downloader(
        store, fetcher, timer, backoff=BackoffPolicy(max_total_seconds=100.0)
    )

    with pytest.raises(DukascopyRetryExhausted, match="90s of backoff"):
        downloader.download_day("EURUSD", "BID", date(2024, 1, 2))

    assert timer.sleeps == [30.0, 60.0]
    assert len(fetcher.urls) == 3


def test_unexpected_status_raises(store):
    fetcher = FakeFetcher([FetchResponse(400, b"bad request")])
    with pytest.raises(DukascopyUnexpectedStatus):
        make_downloader(store, fetcher).download_day("EURUSD", "BID", date(2024, 1, 2))


# ---------------------------------------------------------------------------
# Atomic writes
# ---------------------------------------------------------------------------


def test_atomic_write_keeps_old_file_when_rename_fails(tmp_path, monkeypatch):
    target = tmp_path / "day.bi5"
    atomic_write_bytes(target, b"old")

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(dh.os, "replace", broken_replace)
    with pytest.raises(OSError, match="disk full"):
        atomic_write_bytes(target, b"new")

    assert target.read_bytes() == b"old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["day.bi5"]


def test_interrupted_write_leaves_no_file(tmp_path):
    target = tmp_path / "2024.npz"

    def interrupted(handle):
        handle.write(b"partial")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        dh._atomic_write(target, interrupted)

    assert list(tmp_path.iterdir()) == []


def test_failed_raw_write_is_refetched_next_run(store, monkeypatch):
    day = date(2024, 1, 2)

    def broken_replace(src, dst):
        raise OSError("boom")

    monkeypatch.setattr(dh.os, "replace", broken_replace)
    with pytest.raises(OSError, match="boom"):
        make_downloader(store, FakeFetcher([ok()])).download_day("EURUSD", "BID", day)
    monkeypatch.undo()

    folder = store.raw_path("EURUSD", "BID", day).parent
    assert list(folder.iterdir()) == []
    assert make_downloader(store, NoNetwork()).needs_fetch("EURUSD", "BID", day)


def test_temp_files_never_count_as_cached_days(store):
    folder = store.raw_path("EURUSD", "BID", date(2024, 1, 3)).parent
    folder.mkdir(parents=True)
    (folder / ".2024-01-03.bi5.4242.tmp").write_bytes(b"half")

    assert store.raw_days("EURUSD", "BID", 2024) == []
    assert make_downloader(store, NoNetwork()).needs_fetch("EURUSD", "BID", date(2024, 1, 3))


# ---------------------------------------------------------------------------
# Compile + loader
# ---------------------------------------------------------------------------


def mt5_style_frame(rates) -> pd.DataFrame:
    """Copy of scripts/backtest_fx_scalper.py rates_to_frame (MetaTrader5 not imported)."""
    frame = pd.DataFrame(rates)
    frame["timestamp"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    frame["volume"] = frame["tick_volume"].astype(float)
    frame = frame.set_index("timestamp").sort_index()
    return frame[["open", "high", "low", "close", "volume"]].astype(float)


def test_frame_matches_mt5_backtest_frame_shape(store):
    write_day(store, "EURUSD", date(2024, 1, 2), minutes(600, 120))
    rates = np.zeros(
        2,
        dtype=[
            ("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"), ("close", "<f8"),
            ("tick_volume", "<u8"), ("spread", "<i4"), ("real_volume", "<u8"),
        ],
    )
    rates["time"] = [1_704_189_600, 1_704_193_200]
    reference = mt5_style_frame(rates)

    frame = load_bars("EURUSD", "H1", root=store.root)

    assert list(frame.columns) == list(reference.columns)
    assert frame.dtypes.to_dict() == reference.dtypes.to_dict()
    assert frame.index.dtype == reference.index.dtype == "datetime64[ns, UTC]"
    assert frame.index.name == reference.index.name == "timestamp"
    assert frame.index.is_monotonic_increasing and frame.index.is_unique
    assert list(frame.index) == list(reference.index)


def test_zero_volume_minutes_are_dropped(store):
    rows = [
        (0, 110000, 110001, 109990, 110010, 3.0),
        (60, 110001, 110001, 110001, 110001, 0.0),  # flat filler
        (120, 110002, 110003, 109995, 110020, 4.0),
        (180, 110003, 110003, 110003, 110003, 0.0),  # flat filler
    ]
    write_day(store, "EURUSD", date(2024, 1, 2), rows)

    m1 = load_bars("EURUSD", "M1", root=store.root)
    m5 = load_bars("EURUSD", "M5", root=store.root)

    assert list(m1.index.strftime("%H:%M")) == ["00:00", "00:02"]
    assert (m1["volume"] > 0).all()
    assert m5["volume"].iloc[0] == pytest.approx(7.0)
    assert m5["close"].iloc[0] == pytest.approx(1.10003)  # last TRADED minute's close


def test_resampling_ohlc_volume_and_open_time_labels(store):
    write_day(store, "EURUSD", date(2024, 1, 2), minutes(600, 120))  # 10:00-11:59 UTC

    h1 = load_bars("EURUSD", "H1", root=store.root)

    assert list(h1.index.strftime("%Y-%m-%d %H:%M")) == ["2024-01-02 10:00", "2024-01-02 11:00"]
    first = h1.iloc[0]
    assert first["open"] == pytest.approx(110000 / 1e5)
    assert first["high"] == pytest.approx((110000 + 59 + 10) / 1e5)
    assert first["low"] == pytest.approx((110000 - 10) / 1e5)
    assert first["close"] == pytest.approx((110000 + 59 + 5) / 1e5)
    assert first["volume"] == pytest.approx(sum(range(1, 61)))
    assert h1.iloc[1]["open"] == pytest.approx(110060 / 1e5)

    m5 = load_bars("EURUSD", "M5", root=store.root)
    assert len(m5) == 24 and m5.index[1] == pd.Timestamp("2024-01-02 10:05", tz="UTC")
    assert len(load_bars("EURUSD", "M15", root=store.root)) == 8
    assert len(load_bars("EURUSD", "M30", root=store.root)) == 4
    h4 = load_bars("EURUSD", "H4", root=store.root)
    assert list(h4.index) == [pd.Timestamp("2024-01-02 08:00", tz="UTC")]
    assert h4["volume"].iloc[0] == pytest.approx(sum(range(1, 121)))
    d1 = load_bars("EURUSD", "D1", root=store.root)
    assert list(d1.index) == [pd.Timestamp("2024-01-02", tz="UTC")]
    assert d1["high"].iloc[0] == pytest.approx((110000 + 119 + 10) / 1e5)


def test_tz_offset_moves_h4_and_d1_boundaries(store):
    write_day(store, "EURUSD", date(2024, 1, 2), minutes(22 * 60, 120))  # 22:00-23:59 UTC
    write_day(store, "EURUSD", date(2024, 1, 3), minutes(0, 60, base=110200))  # 00:00-00:59 UTC

    utc_d1 = load_bars("EURUSD", "D1", root=store.root)
    server_d1 = load_bars("EURUSD", "D1", tz_offset_hours=2, root=store.root)
    server_h4 = load_bars("EURUSD", "H4", tz_offset_hours=2, root=store.root)
    server_m1 = load_bars("EURUSD", "M1", tz_offset_hours=2, root=store.root)

    assert len(utc_d1) == 2
    assert list(server_d1.index) == [pd.Timestamp("2024-01-03", tz="UTC")]
    assert server_d1["open"].iloc[0] == pytest.approx(1.10000)
    assert server_d1["close"].iloc[0] == pytest.approx((110200 + 59 + 5) / 1e5)
    assert list(server_h4.index) == [pd.Timestamp("2024-01-03 00:00", tz="UTC")]
    assert server_m1.index[0] == pd.Timestamp("2024-01-03 00:00", tz="UTC")


def test_server_timezone_follows_dst(store):
    write_day(store, "EURUSD", date(2024, 1, 3), minutes(12 * 60, 1))
    write_day(store, "EURUSD", date(2024, 7, 3), minutes(12 * 60, 1))

    m1 = load_bars("EURUSD", "M1", server_timezone="Europe/Athens", root=store.root)

    assert list(m1.index.strftime("%m-%d %H:%M")) == ["01-03 14:00", "07-03 15:00"]
    with pytest.raises(ValueError):
        load_bars(
            "EURUSD", "M1", tz_offset_hours=2, server_timezone="Europe/Athens", root=store.root
        )


def test_start_end_are_half_open_and_edge_bars_complete(store):
    write_day(store, "EURUSD", date(2024, 1, 2), minutes(600, 120))

    only_11 = load_bars("EURUSD", "H1", "2024-01-02 11:00", "2024-01-02 12:00", root=store.root)
    mid_bar = load_bars("EURUSD", "H1", "2024-01-02 10:30", "2024-01-02 11:30", root=store.root)

    assert list(only_11.index) == [pd.Timestamp("2024-01-02 11:00", tz="UTC")]
    assert list(mid_bar.index) == [pd.Timestamp("2024-01-02 11:00", tz="UTC")]
    assert mid_bar["volume"].iloc[0] == pytest.approx(sum(range(61, 121)))  # whole hour, not 30 min
    empty = load_bars("EURUSD", "H1", "2025-01-01", "2025-02-01", root=store.root)
    assert empty.empty and list(empty.columns) == dh.BAR_COLUMNS
    assert empty.index.dtype == "datetime64[ns, UTC]"


def test_point_divisor_applied_for_jpy_and_gold(store):
    write_day(store, "USDJPY", date(2024, 1, 2), [(0, 141_000, 141_123, 140_900, 141_200, 5.0)])
    gold_row = (0, 2_062_000, 2_078_825, 2_055_818, 2_078_825, 5.0)
    write_day(store, "XAUUSD", date(2024, 1, 2), [gold_row])

    jpy = load_bars("USDJPY", "M1", root=store.root).iloc[0]
    gold = load_bars("XAUUSD", "M1", root=store.root).iloc[0]

    assert (jpy["open"], jpy["close"]) == pytest.approx((141.0, 141.123))
    assert (gold["low"], gold["high"]) == pytest.approx((2055.818, 2078.825))


def test_compiled_year_rebuilds_when_new_raw_days_arrive(store):
    write_day(store, "EURUSD", date(2024, 1, 2), minutes(0, 10))
    assert len(load_bars("EURUSD", "M1", root=store.root)) == 10
    assert compiled_is_current(store, "EURUSD", "BID", 2024)

    write_day(store, "EURUSD", date(2024, 1, 3), minutes(0, 5))
    assert not compiled_is_current(store, "EURUSD", "BID", 2024)
    assert len(load_bars("EURUSD", "M1", root=store.root)) == 15

    # Deleting raw files to save space must not shrink the compiled history.
    store.raw_path("EURUSD", "BID", date(2024, 1, 2)).unlink()
    assert compiled_is_current(store, "EURUSD", "BID", 2024)
    assert len(load_bars("EURUSD", "M1", root=store.root)) == 15


def test_compiled_file_is_compact_integer_columns(store):
    write_day(store, "EURUSD", date(2024, 1, 2), minutes(0, 10) + [(900, 1, 1, 1, 1, 0.0)])

    result = compile_year(store, "EURUSD", "BID", 2024)

    assert result.rows == 10 and result.days == 1
    with np.load(result.path, allow_pickle=False) as data:
        assert data["time"].dtype == np.int64
        assert data["open"].dtype == np.int32 and data["volume"].dtype == np.float32
        assert data["source_days"].tolist() == [20240102]


def test_load_without_history_raises(store):
    with pytest.raises(DukascopyHistoryError, match="download_dukascopy_history"):
        load_bars("EURUSD", "H1", root=store.root)
    with pytest.raises(ValueError):
        load_bars("EURUSD", "W1", root=store.root)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def private_cli_mutex(monkeypatch):
    # A real download running on this machine holds the production mutex name;
    # tests must neither collide with it nor block it.
    name = rf"Local\ForexAIDukascopyTest-{uuid4()}"
    monkeypatch.setattr(cli, "MUTEX_NAME", name)
    return name


@pytest.mark.skipif(os.name != "nt", reason="the single-instance guard is a Windows mutex")
def test_cli_refuses_a_second_concurrent_download(store, capsys, private_cli_mutex):
    argv = ["--symbols", "EURUSD", "--start", "2024-01-02", "--end", "2024-01-02",
            "--root", str(store.root)]

    with WindowsNamedMutex(private_cli_mutex):
        assert cli.main(argv, fetcher=NoNetwork()) == 2

    assert "already running" in capsys.readouterr().out


def test_cli_downloads_resumes_and_compiles(store, capsys):
    argv = [
        "--symbols", "EURUSD",
        "--start", "2024-01-01",
        "--end", "2024-01-02",
        "--root", str(store.root),
        "--min-delay", "0.5",
    ]
    fetcher = FakeFetcher(lambda url: ok(minutes(0, 4)))

    assert cli.main(argv, fetcher=fetcher) == 0
    first = capsys.readouterr().out
    assert len(fetcher.urls) == 2
    assert "[EURUSD BID] 2024-01-01 fetched (4 min) | 1/2 (50.0%)" in first
    assert "retries 0 | ETA" in first
    assert "compiled 2024: 2 days, 8 minutes" in first

    assert cli.main(argv, fetcher=NoNetwork()) == 0
    second = capsys.readouterr().out
    assert "fetched 0 cached 2 empty 0" in second
    assert "0 rebuilt, 1 already current" in second

    assert cli.main([*argv, "--compile-only"]) == 0
    assert len(load_bars("EURUSD", "M1", root=store.root)) == 8


def test_cli_reports_exhausted_retries(store, capsys, monkeypatch):
    monkeypatch.setattr(cli, "BackoffPolicy", lambda **kw: BackoffPolicy(max_retries=0, **kw))
    argv = ["--symbols", "EURUSD", "--start", "2024-01-02", "--end", "2024-01-02",
            "--root", str(store.root)]

    assert cli.main(argv, fetcher=FakeFetcher(lambda url: FetchResponse(429, b""))) == 1
    assert "Stopped:" in capsys.readouterr().out


def test_cli_guards_its_arguments(store, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--min-delay", "0.1", "--root", str(store.root)])
    assert exc.value.code == 2

    assert cli.main(["--compile-only", "--end", "2999-01-01", "--root", str(store.root)]) == 0
    assert "not a finished UTC day yet" in capsys.readouterr().out
