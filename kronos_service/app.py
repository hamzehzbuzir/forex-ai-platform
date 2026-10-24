"""Kronos forecast service.

A small HTTP wrapper around the open-source Kronos candlestick foundation model
(https://github.com/shiyu-coder/Kronos, MIT). It samples several possible
future paths from the recent candles and turns them into probabilities the
ForexAI backend can use as an advisor opinion:

    POST /forecast   -> P(up), P(take-profit before stop-loss), price quantiles
    GET  /health     -> model status

Designed to run on a free Hugging Face Docker Space (CPU only).
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from typing import Literal

import numpy as np
import pandas as pd
import torch
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, model_validator

from model import Kronos, KronosPredictor, KronosTokenizer

MODEL_ID = os.getenv("KRONOS_MODEL", "NeoQuasar/Kronos-mini")
TOKENIZER_ID = os.getenv("KRONOS_TOKENIZER", "NeoQuasar/Kronos-Tokenizer-2k")
API_KEY = os.getenv("KRONOS_API_KEY", "")
MAX_CONTEXT = int(os.getenv("KRONOS_MAX_CONTEXT", "512"))
MAX_PATHS = int(os.getenv("KRONOS_MAX_PATHS", "32"))
MAX_HORIZON = int(os.getenv("KRONOS_MAX_HORIZON", "48"))
BUSY_WAIT_SECONDS = float(os.getenv("KRONOS_BUSY_WAIT_SECONDS", "2"))

# A free Space gets 2 vCPUs, but os.cpu_count() reports the whole host;
# more threads than cores makes every forecast slower.
torch.set_num_threads(int(os.getenv("KRONOS_THREADS", "2")))

app = FastAPI(title="Kronos forecast service", version="1.0.0")
_predictor: KronosPredictor | None = None
_predictor_lock = threading.Lock()
_inference_lock = threading.Lock()


def get_predictor() -> KronosPredictor:
    global _predictor
    with _predictor_lock:
        if _predictor is None:
            tokenizer = KronosTokenizer.from_pretrained(TOKENIZER_ID)
            model = Kronos.from_pretrained(MODEL_ID)
            _predictor = KronosPredictor(model, tokenizer, device="cpu", max_context=MAX_CONTEXT)
        return _predictor


class Candle(BaseModel):
    time: int = Field(description="Bar open time, unix seconds")
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class ForecastRequest(BaseModel):
    candles: list[Candle] = Field(min_length=64)
    horizon: int = Field(default=24, ge=1)
    paths: int = Field(default=16, ge=2)
    direction: Literal["BUY", "SELL"] | None = None
    entry: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    # Candles are bid prices (as MT5 reports them). A SELL is closed at the
    # ask, so its stop and target are tested against bid + spread.
    spread: float = Field(default=0.0, ge=0)
    seed: int | None = None

    @model_validator(mode="after")
    def _check(self) -> "ForecastRequest":
        if self.horizon > MAX_HORIZON:
            raise ValueError(f"horizon must be <= {MAX_HORIZON}")
        if self.paths > MAX_PATHS:
            raise ValueError(f"paths must be <= {MAX_PATHS}")
        levels = (self.direction, self.stop_loss, self.take_profit)
        if any(v is not None for v in levels) and not all(v is not None for v in levels):
            raise ValueError("direction, stop_loss and take_profit must be given together")
        return self


class ForecastResponse(BaseModel):
    model: str
    horizon: int
    paths: int
    last_close: float
    p_up: float
    median_return: float
    close_quantiles: dict[str, float]
    p_take_profit_first: float | None = None
    p_stop_loss_first: float | None = None
    p_unresolved: float | None = None
    elapsed_seconds: float


def first_touch(
    highs: np.ndarray,
    lows: np.ndarray,
    direction: str,
    stop_loss: float,
    take_profit: float,
    spread: float = 0.0,
) -> int:
    """1 = take-profit first, 0 = stop-loss first (or both in one bar), -1 = neither."""
    for high, low in zip(highs, lows):
        if direction == "BUY":
            hit_sl, hit_tp = low <= stop_loss, high >= take_profit
        else:
            hit_sl, hit_tp = high + spread >= stop_loss, low + spread <= take_profit
        if hit_sl:
            return 0
        if hit_tp:
            return 1
    return -1


# A run of closed slots at least this long is the weekend. Holidays (about a
# day) and daily breaks (about an hour) are shorter.
WEEKEND_MIN_SECONDS = 36 * 3600
DAILY_BREAK_DAYS = 3


def _week_slot(stamp: pd.Timestamp, step: int) -> int:
    return (stamp.dayofweek * 86400 + stamp.hour * 3600 + stamp.minute * 60 + stamp.second) // step


def _closed_week_slots(seen: pd.DatetimeIndex, step: int) -> np.ndarray:
    """Weekly slots the market is closed in, learned from >= 7 days of bars.

    Closed means part of the long weekend gap, or a time of day missing on
    each of the last few full weekdays (a daily break). A slot missing only
    because of a one-off holiday stays open.
    """

    week_slots = max(1, 7 * 86400 // step)
    day_slots = max(1, 86400 // step)
    present = np.zeros(week_slots, dtype=bool)
    present[[_week_slot(stamp, step) % week_slots for stamp in seen]] = True
    closed = np.zeros(week_slots, dtype=bool)
    if present.all() or not present.any():
        return closed

    # circular runs of missing slots, scanned from a present slot
    first = int(np.argmax(present))
    run: list[int] = []
    for offset in range(1, week_slots + 1):
        index = (first + offset) % week_slots
        if not present[index]:
            run.append(index)
            continue
        if len(run) * step >= WEEKEND_MIN_SECONDS:
            closed[run] = True
        run = []

    # Daily break: a time of day missing on each of the last few full
    # weekdays. Recent days only, because the break moves by an hour when
    # daylight saving starts or ends; the last (possibly partial) day and
    # days without bars (holidays) are left out.
    stamps = pd.Series(seen)
    days = stamps.dt.normalize()
    recent = [day for day in days.unique()[:-1] if day.dayofweek < 5][-DAILY_BREAK_DAYS:]
    if len(recent) == DAILY_BREAK_DAYS:
        seen_times = [
            {(s.hour * 3600 + s.minute * 60 + s.second) // step for s in stamps[days == day]}
            for day in recent
        ]
        for time_of_day in range(day_slots):
            if not any(time_of_day in times for times in seen_times):
                for d in range(5):
                    closed[(d * day_slots + time_of_day) % week_slots] = True
    return closed


def future_timestamps(times: np.ndarray, horizon: int) -> pd.Series:
    """Timestamps for the next `horizon` bars, skipping the market's closed hours.

    Kronos is conditioned on calendar features, so forecasting into a
    weekend would feed it bars that never exist. Candles may be in UTC or in
    a broker clock (MT5 servers usually run UTC+2/+3), so closed hours are
    learned from the candles: with a week or more of history from the gaps
    in it; with less, Saturday is treated as closed and Sunday as open only
    from the earliest Sunday time the history shows (broker clocks have no
    Sunday session; UTC ones reopen Sunday evening).
    """

    step = int(np.median(np.diff(times)))
    if step <= 0:
        raise ValueError("candle times must increase")
    seen = pd.to_datetime(times, unit="s")
    week_slots = max(1, 7 * 86400 // step)

    if times[-1] - times[0] >= 7 * 86400:
        closed = _closed_week_slots(seen, step)

        def is_open(stamp: pd.Timestamp) -> bool:
            return not closed[_week_slot(stamp, step) % week_slots]
    else:
        sunday_seconds = [s.hour * 3600 + s.minute * 60 for s in seen if s.dayofweek == 6]
        sunday_opens = min(sunday_seconds) if sunday_seconds else None

        def is_open(stamp: pd.Timestamp) -> bool:
            if stamp.dayofweek == 5:
                return False
            if stamp.dayofweek == 6:
                return sunday_opens is not None and stamp.hour * 3600 + stamp.minute * 60 >= sunday_opens
            return True

    stamps: list[pd.Timestamp] = []
    candidate = seen[-1]
    for _ in range(horizon * 400):
        candidate = candidate + pd.Timedelta(seconds=step)
        if is_open(candidate):
            stamps.append(candidate)
            if len(stamps) == horizon:
                break
    if len(stamps) < horizon:  # nothing looked open: fall back to a plain grid
        stamps = list(
            pd.date_range(seen[-1] + pd.Timedelta(seconds=step), periods=horizon, freq=pd.Timedelta(seconds=step))
        )
    return pd.Series(stamps)


def anchor_paths(preds: list[pd.DataFrame], last_close: float) -> None:
    """Shift each sampled path so it starts at the last real close.

    The tokenizer reconstructs prices with an error of up to a sizeable
    fraction of an ATR, so an unanchored path can begin past a nearby stop
    and "hit" it in the first bar. FX bars open at the previous close, so
    each path's first open is moved onto the last close.
    """

    for path in preds:
        shift = float(path["open"].iloc[0]) - last_close
        path[["open", "high", "low", "close"]] -= shift


def _check_key(key: str | None) -> None:
    if API_KEY and not (key and secrets.compare_digest(key.encode("utf-8"), API_KEY.encode("utf-8"))):
        raise HTTPException(status_code=401, detail="invalid api key")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": MODEL_ID, "loaded": _predictor is not None}


@app.post("/forecast", response_model=ForecastResponse)
def forecast(req: ForecastRequest, x_kronos_key: str | None = Header(default=None)) -> ForecastResponse:
    _check_key(x_kronos_key)
    started = time.perf_counter()

    by_time = {c.time: c for c in req.candles}  # last write wins on duplicate bars
    candles = [by_time[t] for t in sorted(by_time)][-MAX_CONTEXT:]
    if len(candles) < 64:
        raise HTTPException(status_code=422, detail="need at least 64 distinct candles")
    hist = pd.DataFrame([c.model_dump() for c in candles])
    ts = pd.to_datetime(hist["time"], unit="s")
    future_ts = future_timestamps(hist["time"].to_numpy(dtype=np.int64), req.horizon)
    frame = hist[["open", "high", "low", "close", "volume"]].reset_index(drop=True)
    ts = ts.reset_index(drop=True)

    predictor = get_predictor()
    # One inference at a time. A request that cannot start soon is told the
    # service is busy (the backend retries) instead of queueing behind
    # others and timing out after the server has already done the work.
    if not _inference_lock.acquire(timeout=BUSY_WAIT_SECONDS):
        raise HTTPException(status_code=503, detail="busy", headers={"Retry-After": "2"})
    try:
        if req.seed is not None:
            torch.manual_seed(req.seed)
        # sample_count=1 per batch row keeps each sampled path separate
        # (sample_count>1 would average them into a single path).
        preds = predictor.predict_batch(
            [frame] * req.paths,
            [ts] * req.paths,
            [future_ts] * req.paths,
            pred_len=req.horizon,
            T=1.0,
            top_p=0.9,
            sample_count=1,
            verbose=False,
        )
    finally:
        _inference_lock.release()

    last_close = float(frame["close"].iloc[-1])
    anchor_paths(preds, last_close)
    finals = np.array([float(p["close"].iloc[-1]) for p in preds])
    quantiles = {f"p{q}": float(np.percentile(finals, q)) for q in (5, 25, 50, 75, 95)}

    response = ForecastResponse(
        model=MODEL_ID,
        horizon=req.horizon,
        paths=req.paths,
        last_close=last_close,
        p_up=float((finals > last_close).mean()),
        median_return=float(np.median(finals) / last_close - 1),
        close_quantiles=quantiles,
        elapsed_seconds=0.0,
    )
    if req.direction is not None:
        outcomes = np.array(
            [
                first_touch(
                    p["high"].values,
                    p["low"].values,
                    req.direction,
                    req.stop_loss,
                    req.take_profit,
                    req.spread,
                )
                for p in preds
            ]
        )
        response.p_take_profit_first = float((outcomes == 1).mean())
        response.p_stop_loss_first = float((outcomes == 0).mean())
        response.p_unresolved = float((outcomes == -1).mean())
    response.elapsed_seconds = round(time.perf_counter() - started, 3)
    return response
