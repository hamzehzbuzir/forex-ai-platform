"""
FX-major scalper - same "trend + momentum + volatility" template as the
gold scalper (backend/app/strategies/xau_ema_rsi_atr_scalper.py), but
tuned for forex majors instead of reusing gold's numbers as-is. Earlier
backtesting this session proved gold's exact 9/21-EMA parameters do NOT
transfer to FX (profit factor 0.6-0.82 on EURUSD/GBPUSD/AUDUSD/USDJPY) -
this is deliberately a separate, independently-tuned strategy, not a
copy-paste.

Tuning grounded in widely-documented FX scalping practice:
  - EMA 20/50 for direction, not gold's faster 9/21 - majors are less
    prone to the sharp micro-swings gold shows, a slower filter avoids
    getting whipsawed on every small pullback.
  - ATR gated against its OWN rolling median (not a fixed percentage
    like gold's min_atr_pct) - only trade when volatility is genuinely
    above its normal range for that pair right now.
  - Session-restricted to London/New York/the overlap specifically
    (stricter than gold's "just avoid the dead Asian gap") - majors
    scalp best when spreads are tightest and fills are cleanest.
  - Stop/target sized off ATR, never a fixed price distance - unlike
    gold, FX majors don't share one contract/point-value convention a
    fixed dollar amount could be calibrated against.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from ai_trading_engine.indicators.technical import session_of

STRATEGY_ID = "fx_ema_rsi_atr_scalper"


@lru_cache(maxsize=None)
def _cached_session_of(hour_timestamp: pd.Timestamp) -> str:
    return session_of(hour_timestamp)


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / length, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / length, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    return tr.ewm(alpha=1 / length, adjust=False).mean()


def validate_ohlc(df: pd.DataFrame) -> None:
    missing = {"open", "high", "low", "close"} - set(df.columns)
    if missing:
        raise ValueError(f"Missing OHLC columns: {', '.join(sorted(missing))}")
    if df.empty:
        raise ValueError("OHLC dataframe is empty.")


def build_signals(
    df: pd.DataFrame,
    ema_fast: int = 20,
    ema_slow: int = 50,
    rsi_len: int = 14,
    atr_len: int = 14,
    atr_median_lookback: int = 100,
    rsi_long_zone: tuple = (40, 70),
    rsi_short_zone: tuple = (30, 60),
    active_sessions: tuple = ("london", "new_york", "london_ny_overlap"),
) -> pd.DataFrame:
    """
    signal:  1 = LONG, -1 = SHORT, 0 = FLAT
    Intended timeframe: M5

    Required columns: open, high, low, close
    """
    validate_ohlc(df)
    out = df.copy()

    out["ema_fast"] = ema(out["close"], ema_fast)
    out["ema_slow"] = ema(out["close"], ema_slow)
    out["rsi"] = rsi(out["close"], rsi_len)
    out["atr"] = atr(out, atr_len)

    uptrend = out["ema_fast"] > out["ema_slow"]
    downtrend = out["ema_fast"] < out["ema_slow"]

    rsi_ok_long = out["rsi"].between(*rsi_long_zone)
    rsi_ok_short = out["rsi"].between(*rsi_short_zone)

    # Volatility gate: trade only when the current ATR is genuinely
    # elevated relative to its OWN recent history for this pair, rather
    # than a fixed threshold that would need re-tuning per instrument.
    atr_median = out["atr"].rolling(atr_median_lookback).median()
    vol_ok = out["atr"] > atr_median

    hours = out.index.floor("h")
    session_labels = hours.map(_cached_session_of)
    session_ok = pd.Series(
        session_labels.isin(active_sessions),
        index=out.index,
    )

    long_signal = uptrend & rsi_ok_long & vol_ok & session_ok
    short_signal = downtrend & rsi_ok_short & vol_ok & session_ok

    raw_signal = pd.Series(0, index=out.index, dtype=int)
    raw_signal.loc[long_signal] = 1
    raw_signal.loc[short_signal] = -1

    # Trade only when the signal FIRST appears (no repeat entries while
    # the same signal stays true bar after bar).
    out["signal"] = (
        raw_signal.where(raw_signal != raw_signal.shift(1), 0).fillna(0).astype(int)
    )

    return out
