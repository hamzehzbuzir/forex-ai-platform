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

torch.set_num_threads(int(os.getenv("KRONOS_THREADS", str(os.cpu_count() or 2))))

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


def first_touch(highs: np.ndarray, lows: np.ndarray, direction: str, stop_loss: float, take_profit: float) -> int:
    """1 = take-profit first, 0 = stop-loss first (or both in one bar), -1 = neither."""
    for high, low in zip(highs, lows):
        if direction == "BUY":
            hit_sl, hit_tp = low <= stop_loss, high >= take_profit
        else:
            hit_sl, hit_tp = high >= stop_loss, low <= take_profit
        if hit_sl:
            return 0
        if hit_tp:
            return 1
    return -1


def _check_key(key: str | None) -> None:
    if API_KEY and not (key and secrets.compare_digest(key, API_KEY)):
        raise HTTPException(status_code=401, detail="invalid api key")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": MODEL_ID, "loaded": _predictor is not None}


@app.post("/forecast", response_model=ForecastResponse)
def forecast(req: ForecastRequest, x_kronos_key: str | None = Header(default=None)) -> ForecastResponse:
    _check_key(x_kronos_key)
    started = time.perf_counter()

    candles = sorted(req.candles, key=lambda c: c.time)[-MAX_CONTEXT:]
    hist = pd.DataFrame([c.model_dump() for c in candles])
    ts = pd.to_datetime(hist["time"], unit="s")
    step = pd.Timedelta(seconds=float(np.median(np.diff(hist["time"].values))))
    future_ts = pd.Series(pd.date_range(ts.iloc[-1] + step, periods=req.horizon, freq=step))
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
            [first_touch(p["high"].values, p["low"].values, req.direction, req.stop_loss, req.take_profit) for p in preds]
        )
        response.p_take_profit_first = float((outcomes == 1).mean())
        response.p_stop_loss_first = float((outcomes == 0).mean())
        response.p_unresolved = float((outcomes == -1).mean())
    response.elapsed_seconds = round(time.perf_counter() - started, 3)
    return response
