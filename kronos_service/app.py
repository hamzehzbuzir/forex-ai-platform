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


def future_timestamps(times: np.ndarray, horizon: int) -> pd.Series:
    """Timestamps for the next `horizon` bars, skipping the market's closed hours.

    Kronos is conditioned on calendar features, so forecasting into a
    weekend would feed it bars that never exist. With a week or more of
    history the open slots (weekday, time of day) are learned from the
    candles themselves, which works whatever clock the broker uses; with
    less, only Saturdays - closed in every broker clock - are skipped.
    """

    step = int(np.median(np.diff(times)))
    seen = pd.to_datetime(times, unit="s")
    slot_of = lambda stamp: (stamp.weekday(), (stamp.hour * 3600 + stamp.minute * 60) // step)  # noqa: E731
    learned = times[-1] - times[0] >= 7 * 86400
    open_slots = {slot_of(stamp) for stamp in seen} if learned else set()

    stamps: list[pd.Timestamp] = []
    candidate = seen[-1]
    for _ in range(horizon * 400):
        candidate = candidate + pd.Timedelta(seconds=step)
        if (learned and slot_of(candidate) in open_slots) or (not learned and candidate.weekday() != 5):
            stamps.append(candidate)
            if len(stamps) == horizon:
                break
    if len(stamps) < horizon:  # irregular history: fall back to a plain grid
        stamps = list(pd.date_range(seen[-1] + pd.Timedelta(seconds=step), periods=horizon, freq=pd.Timedelta(seconds=step)))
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
    with _inference_lock:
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
