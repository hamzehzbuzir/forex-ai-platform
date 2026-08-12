"""
Momentum strategy.

Rooted in the academic momentum literature (Jegadeesh & Titman) applied
intraday via MACD histogram acceleration plus a rate-of-change filter,
so it only fires when momentum is both positive/negative AND
accelerating, not just crossing zero.
"""

from __future__ import annotations
from typing import Optional
import pandas as pd

from .base import Strategy, Signal, Direction
from ai_trading_engine.indicators.technical import macd, atr


class MacdMomentum(Strategy):
    name = "macd_momentum"
    min_bars_required = 210
    suitable_regimes = ("trending", "volatile")

    def __init__(self, fast: int = 12, slow: int = 26, signal: int = 9,
                 roc_period: int = 10, roc_threshold: float = 0.001,
                 atr_period: int = 14, atr_stop_mult: float = 1.6,
                 reward_risk: float = 2.0):
        self.fast = fast
        self.slow = slow
        self.signal = signal
        self.roc_period = roc_period
        self.roc_threshold = roc_threshold
        self.atr_period = atr_period
        self.atr_stop_mult = atr_stop_mult
        self.reward_risk = reward_risk

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        macd_line, signal_line, hist = macd(df["close"], self.fast, self.slow, self.signal)
        atr_val = atr(df, self.atr_period)
        roc = df["close"].pct_change(self.roc_period)

        if hist.isna().iloc[-3:].any():
            return None

        price = df["close"].iloc[-1]
        cur_atr = atr_val.iloc[-1]
        if cur_atr <= 0 or pd.isna(cur_atr):
            return None

        hist_accelerating_up = hist.iloc[-1] > hist.iloc[-2] > hist.iloc[-3] and hist.iloc[-1] > 0
        hist_accelerating_down = hist.iloc[-1] < hist.iloc[-2] < hist.iloc[-3] and hist.iloc[-1] < 0
        strong_up = roc.iloc[-1] >= self.roc_threshold
        strong_down = roc.iloc[-1] <= -self.roc_threshold

        meta = {
            "macd_hist": round(float(hist.iloc[-1]), 6),
            "roc": round(float(roc.iloc[-1]), 6),
            "atr": round(float(cur_atr), 6),
        }

        if hist_accelerating_up and strong_up:
            sl = price - self.atr_stop_mult * cur_atr
            tp = price + self.atr_stop_mult * cur_atr * self.reward_risk
            score = min(1.0, abs(roc.iloc[-1]) / (self.roc_threshold * 4))
            return Signal(Direction.LONG, price, sl, tp, self.name,
                          "MACD histogram accelerating up with confirming rate-of-change",
                          raw_score=score, meta=meta)

        if hist_accelerating_down and strong_down:
            sl = price + self.atr_stop_mult * cur_atr
            tp = price - self.atr_stop_mult * cur_atr * self.reward_risk
            score = min(1.0, abs(roc.iloc[-1]) / (self.roc_threshold * 4))
            return Signal(Direction.SHORT, price, sl, tp, self.name,
                          "MACD histogram accelerating down with confirming rate-of-change",
                          raw_score=score, meta=meta)

        return None
