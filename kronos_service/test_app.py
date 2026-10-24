"""Tests for the pure helpers and the HTTP contract of the Kronos service.

Run with the Kronos model code on PYTHONPATH, e.g.
    PYTHONPATH=/path/to/Kronos python -m pytest -q test_app.py
The forecast test downloads Kronos-mini from Hugging Face on first run.
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("torch")

import app as svc  # noqa: E402

HOUR = 3600
GOLD_DIR = os.getenv("GOLD_H1_DIR", "")


def _fx_week_hours(start: pd.Timestamp, weeks: int) -> np.ndarray:
    """Hourly bars Sun 22:00 -> Fri 20:00 (UTC), like OANDA gold."""

    stamps = []
    t = start
    end = start + pd.Timedelta(weeks=weeks)
    while t < end:
        closed = t.weekday() == 5 or (t.weekday() == 6 and t.hour < 22) or (t.weekday() == 4 and t.hour > 20)
        if not closed:
            stamps.append(int(t.timestamp()))
        t += pd.Timedelta(hours=1)
    return np.array(stamps, dtype=np.int64)


def test_future_timestamps_skip_the_weekend_when_history_covers_a_week():
    times = _fx_week_hours(pd.Timestamp("2026-09-27 22:00"), weeks=3)
    # cut the history on a Friday afternoon
    friday = pd.to_datetime(times, unit="s")
    last = np.where((friday.day_of_week == 4) & (friday.hour == 14))[0][-1]
    future = svc.future_timestamps(times[: last + 1], horizon=24)

    assert len(future) == 24
    assert not any(stamp.weekday() == 5 for stamp in future)
    # Fri 15:00..20:00 is 6 bars, then the market reopens Sun 22:00.
    assert future.iloc[5] == pd.Timestamp("2026-10-16 20:00")
    assert future.iloc[6] == pd.Timestamp("2026-10-18 22:00")


def test_future_timestamps_short_history_still_skips_saturday():
    times = np.arange(0, 100) * 900 + int(pd.Timestamp("2026-10-16 00:00").timestamp())  # Fri M15
    future = svc.future_timestamps(times, horizon=48)
    assert len(future) == 48
    assert not any(stamp.weekday() == 5 for stamp in future)


def test_short_broker_clock_history_jumps_from_friday_to_monday():
    # M15 in a UTC+2 broker clock: no Sunday session, trading resumes Monday.
    end = pd.Timestamp("2026-10-16 23:45")  # Friday
    times = np.array([int((end - pd.Timedelta(minutes=15 * i)).timestamp()) for i in range(255, -1, -1)])
    future = svc.future_timestamps(times, horizon=24)
    assert future.iloc[0] == pd.Timestamp("2026-10-19 00:00")  # Monday
    assert all(stamp.dayofweek < 5 for stamp in future)


def test_short_utc_history_keeps_the_sunday_evening_session():
    stamps = [pd.Timestamp("2026-10-18 22:00") + pd.Timedelta(minutes=15 * i) for i in range(200)]
    times = np.array([int(t.timestamp()) for t in stamps if t.dayofweek != 5])
    # 20 bars starting Sunday 22:00: the history itself shows a Sunday session.
    future = svc.future_timestamps(times[:20], horizon=4)
    assert all(stamp.dayofweek in (6, 0) for stamp in future)


def test_learned_calendar_keeps_a_weekday_that_followed_two_holidays():
    # Hourly bars Mon-Fri with Dec 25 and Jan 1 (both Thursdays) closed.
    times = _fx_week_hours(pd.Timestamp("2025-12-14 22:00"), weeks=4)
    stamps = pd.to_datetime(times, unit="s")
    keep = ~(((stamps.month == 12) & (stamps.day == 25)) | ((stamps.month == 1) & (stamps.day == 1)))
    times = times[keep]
    history = times[pd.to_datetime(times, unit="s") <= pd.Timestamp("2026-01-07 12:00")]
    future = svc.future_timestamps(history, horizon=24)
    # Thursday 2026-01-08 is a normal trading day and must be forecast.
    assert pd.Timestamp("2026-01-08 05:00") in set(future)


def test_learned_calendar_skips_a_daily_break():
    stamps = [pd.Timestamp("2026-09-27 22:00") + pd.Timedelta(hours=i) for i in range(24 * 21)]
    open_hours = [
        t for t in stamps
        if not (t.dayofweek == 5 or (t.dayofweek == 6 and t.hour < 22) or (t.dayofweek == 4 and t.hour > 20))
        and t.hour != 21  # one-hour daily break, like gold
    ]
    times = np.array([int(t.timestamp()) for t in open_hours])
    future = svc.future_timestamps(times[times <= int(pd.Timestamp("2026-10-13 18:00").timestamp())], horizon=10)
    assert pd.Timestamp("2026-10-13 21:00") not in set(future)
    assert pd.Timestamp("2026-10-13 22:00") in set(future)


def _broker_gold_bars(start: pd.Timestamp, end: pd.Timestamp, step_minutes: int, holidays=()) -> np.ndarray:
    """Gold in a UTC+2 MT5 clock: Mon 01:00 - Fri 23:55, daily break 00:00-01:00."""

    stamps = pd.date_range(start, end, freq=f"{step_minutes}min")
    keep = (stamps.dayofweek < 5) & (stamps.hour != 0) & ~stamps.normalize().isin(pd.DatetimeIndex(holidays))
    return np.array([int(t.timestamp()) for t in stamps[keep]], dtype=np.int64)


def test_two_friday_holidays_do_not_swallow_the_next_friday():
    # Dec 25 2026 and Jan 1 2027 are both Fridays.
    times = _broker_gold_bars(
        pd.Timestamp("2026-12-21 01:00"), pd.Timestamp("2027-01-07 13:00"), 60,
        holidays=["2026-12-25", "2027-01-01"],
    )
    future = svc.future_timestamps(times[-256:], horizon=24)
    assert pd.Timestamp("2027-01-08 05:00") in set(future)  # Friday is a trading day
    assert pd.Timestamp("2027-01-08 00:00") not in set(future)  # daily break


def test_short_m15_history_learns_the_daily_break():
    times = _broker_gold_bars(pd.Timestamp("2026-10-12 01:00"), pd.Timestamp("2026-10-14 21:00"), 15)
    future = svc.future_timestamps(times[-256:], horizon=24)
    assert all(stamp.hour != 0 for stamp in future)
    assert future.iloc[0] == pd.Timestamp("2026-10-14 21:15")
    assert pd.Timestamp("2026-10-15 01:00") in set(future)


@pytest.mark.parametrize("step_minutes", [5, 15])
def test_short_history_calendar_matches_synthetic_broker_gold(step_minutes):
    times = _broker_gold_bars(pd.Timestamp("2026-08-03 01:00"), pd.Timestamp("2026-10-30 23:55"), step_minutes)
    exact = total = 0
    for origin in range(300, len(times) - 30, 53):
        future = svc.future_timestamps(times[origin - 255 : origin + 1], horizon=24)
        actual = pd.to_datetime(times[origin + 1 : origin + 25], unit="s")
        exact += int((future.values == actual.values).all())
        total += 1
    # 256 M5 bars are ~21 h: a history that sits entirely inside one session
    # never shows the daily break, so it cannot be learned from the candles.
    minimum = 0.90 if step_minutes == 5 else 0.97
    assert exact / total >= minimum, f"{exact}/{total}"


def test_learned_calendar_matches_real_gold_bars():
    import glob

    files = sorted(glob.glob(os.path.join(GOLD_DIR, "*.parquet")))
    if not files:
        pytest.skip("OANDA gold data not available")
    times = pd.concat([pd.read_parquet(f) for f in files])["time"].drop_duplicates().sort_values().to_numpy()
    exact = total = wrong_bars = grid_wrong_bars = 0
    for origin in range(400, len(times) - 30, 37):
        history = times[origin - 255 : origin + 1]
        future = svc.future_timestamps(history, horizon=24)
        actual = pd.to_datetime(times[origin + 1 : origin + 25], unit="s")
        grid = pd.date_range(pd.to_datetime(history[-1], unit="s") + pd.Timedelta(hours=1), periods=24, freq="h")
        exact += int((future.values == actual.values).all())
        wrong_bars += int((future.values != actual.values).sum())
        grid_wrong_bars += int((grid.values != actual.values).sum())
        total += 1
    # What is left are holidays and the days right after a daylight-saving
    # change, which the candles alone cannot predict.
    assert exact / total >= 0.90, f"{exact}/{total} origins forecast the exact next 24 bar times"
    assert wrong_bars / (24 * total) <= 0.05
    assert wrong_bars * 5 < grid_wrong_bars  # far better than a plain hourly grid


def test_anchor_paths_moves_each_path_to_the_last_close():
    path = pd.DataFrame({"open": [101.0, 102.0], "high": [103.0, 104.0], "low": [100.0, 101.0], "close": [102.0, 103.0]})
    svc.anchor_paths([path], last_close=100.0)
    assert path["open"].tolist() == [100.0, 101.0]
    assert path["high"].tolist() == [102.0, 103.0]
    assert path["low"].tolist() == [99.0, 100.0]


def test_first_touch_buy_and_sell_with_spread():
    highs, lows = np.array([100.5, 100.6]), np.array([99.5, 100.2])
    assert svc.first_touch(highs, lows, "BUY", stop_loss=99.0, take_profit=100.55) == 1
    assert svc.first_touch(highs, lows, "BUY", stop_loss=99.6, take_profit=100.55) == 0
    # SELL stop at 100.7: bid high 100.5 alone does not reach it, the ask does.
    assert svc.first_touch(highs, lows, "SELL", stop_loss=100.7, take_profit=98.0) == -1
    assert svc.first_touch(highs, lows, "SELL", stop_loss=100.7, take_profit=98.0, spread=0.3) == 0
    # SELL target at 99.6: bid low 99.5 reaches it, the ask (99.8) does not.
    assert svc.first_touch(highs, lows, "SELL", stop_loss=105.0, take_profit=99.6) == 1
    assert svc.first_touch(highs, lows, "SELL", stop_loss=105.0, take_profit=99.6, spread=0.3) == -1


def test_auth_rejects_missing_wrong_and_non_ascii_keys(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(svc, "API_KEY", "secret")
    for key in (None, "nope", "sécret"):
        with pytest.raises(HTTPException) as error:
            svc._check_key(key)
        assert error.value.status_code == 401
    svc._check_key("secret")


def test_forecast_endpoint_end_to_end(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(svc, "API_KEY", "")
    times = _fx_week_hours(pd.Timestamp("2026-09-27 22:00"), weeks=2)[-200:]
    rng = np.random.default_rng(0)
    close = 4000 + np.cumsum(rng.normal(0, 3, len(times)))
    candles = [
        {"time": int(t), "open": float(c - 1), "high": float(c + 4), "low": float(c - 4), "close": float(c), "volume": 1000.0}
        for t, c in zip(times, close)
    ]
    body = {
        "candles": candles + candles[-3:],  # duplicates are collapsed
        "horizon": 4,
        "paths": 2,
        "direction": "SELL",
        "stop_loss": float(close[-1] + 20),
        "take_profit": float(close[-1] - 30),
        "spread": 0.3,
        "seed": 1,
    }
    response = TestClient(svc.app).post("/forecast", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["paths"] == 2
    assert data["last_close"] == pytest.approx(close[-1])
    total = data["p_take_profit_first"] + data["p_stop_loss_first"] + data["p_unresolved"]
    assert total == pytest.approx(1.0)


def test_forecast_rejects_partial_levels():
    from fastapi.testclient import TestClient

    candles = [{"time": i * HOUR, "open": 1, "high": 1, "low": 1, "close": 1} for i in range(64)]
    response = TestClient(svc.app).post("/forecast", json={"candles": candles, "direction": "BUY", "stop_loss": 0.9})
    assert response.status_code == 422


def test_busy_service_answers_503(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(svc, "BUSY_WAIT_SECONDS", 0.01)
    monkeypatch.setattr(svc, "API_KEY", "")
    candles = [{"time": i * HOUR, "open": 1, "high": 1.1, "low": 0.9, "close": 1} for i in range(64)]
    assert svc._inference_lock.acquire(timeout=1)
    try:
        response = TestClient(svc.app).post("/forecast", json={"candles": candles, "horizon": 2, "paths": 2})
    finally:
        svc._inference_lock.release()
    assert response.status_code == 503
