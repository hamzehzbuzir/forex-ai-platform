"""
Trend-following strategy.

Classical, well-documented approach (Covel, "Trend Following"; standard
CTA methodology): trade in the direction of a fast/slow EMA cross,
filtered by ADX to avoid choppy/ranging markets, with ATR-based stops
and a fixed risk/reward target. This is deliberately simple and
transparent — simplicity backtests more reliably and overfits less
than a strategy with a dozen free parameters.
"""

from __future__ import annotations
from typing import Optional
import pandas as pd

from .base import Strategy, Signal, Direction
from ai_trading_engine.indicators.technical import ema, adx, atr


class EmaTrendFollowing(Strategy):
    name = "ema_trend_following"
    min_bars_required = 210
    suitable_regimes = ("trending",)

    def __init__(self, fast: int = 20, slow: int = 50, adx_period: int = 14,
                 adx_threshold: float = 22.0, atr_period: int = 14,
                 atr_stop_mult: float = 1.8, reward_risk: float = 2.0):
        self.fast = fast
        self.slow = slow
        self.adx_period = adx_period
        self.adx_threshold = adx_threshold
        self.atr_period = atr_period
        self.atr_stop_mult = atr_stop_mult
        self.reward_risk = reward_risk

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        fast_ema = ema(df["close"], self.fast)
        slow_ema = ema(df["close"], self.slow)
        adx_val = adx(df, self.adx_period)
        atr_val = atr(df, self.atr_period)

        if fast_ema.isna().iloc[-2] or slow_ema.isna().iloc[-2]:
            return None

        price = df["close"].iloc[-1]
        cur_atr = atr_val.iloc[-1]
        cur_adx = adx_val.iloc[-1]
        if cur_atr <= 0 or pd.isna(cur_atr):
            return None

        crossed_up = fast_ema.iloc[-2] <= slow_ema.iloc[-2] and fast_ema.iloc[-1] > slow_ema.iloc[-1]
        crossed_down = fast_ema.iloc[-2] >= slow_ema.iloc[-2] and fast_ema.iloc[-1] < slow_ema.iloc[-1]
        trending = cur_adx >= self.adx_threshold

        meta = {
            "fast_ema": round(float(fast_ema.iloc[-1]), 6),
            "slow_ema": round(float(slow_ema.iloc[-1]), 6),
            "adx": round(float(cur_adx), 2),
            "atr": round(float(cur_atr), 6),
        }

        if crossed_up and trending:
            sl = price - self.atr_stop_mult * cur_atr
            tp = price + self.atr_stop_mult * cur_atr * self.reward_risk
            score = min(1.0, cur_adx / 50)
            return Signal(Direction.LONG, price, sl, tp, self.name,
                          f"EMA{self.fast}/{self.slow} bullish cross, ADX={cur_adx:.1f} (trending)",
                          raw_score=score, meta=meta)

        if crossed_down and trending:
            sl = price + self.atr_stop_mult * cur_atr
            tp = price - self.atr_stop_mult * cur_atr * self.reward_risk
            score = min(1.0, cur_adx / 50)
            return Signal(Direction.SHORT, price, sl, tp, self.name,
                          f"EMA{self.fast}/{self.slow} bearish cross, ADX={cur_adx:.1f} (trending)",
                          raw_score=score, meta=meta)

        return None
