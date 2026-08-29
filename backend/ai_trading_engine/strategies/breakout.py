"""
Volatility breakout strategy.

Based on the classic "volatility contraction precedes expansion"
principle used across professional breakout methodologies (Bollinger's
own "the squeeze", Donchian channel breakouts). Trades a break of a
recent price channel only after a period of unusually low bandwidth,
which filters out most false breakouts that plague naive channel
breakout systems.
"""

from __future__ import annotations
from typing import Optional
import pandas as pd

from .base import Strategy, Signal, Direction
from ai_trading_engine.indicators.technical import bollinger_bands, atr


class VolatilitySqueezeBreakout(Strategy):
    name = "volatility_squeeze_breakout"
    min_bars_required = 220
    suitable_regimes = ("volatile", "trending")

    def __init__(self, bb_period: int = 20, bb_std: float = 2.0,
                 squeeze_lookback: int = 100, squeeze_percentile: float = 0.15,
                 channel_period: int = 20, atr_period: int = 14,
                 atr_stop_mult: float = 1.5, reward_risk: float = 2.5,
                 squeeze_recency_bars: int = 5):
        self.bb_period = bb_period
        self.bb_std = bb_std
        self.squeeze_lookback = squeeze_lookback
        self.squeeze_percentile = squeeze_percentile
        self.channel_period = channel_period
        self.atr_period = atr_period
        self.atr_stop_mult = atr_stop_mult
        self.reward_risk = reward_risk
        self.squeeze_recency_bars = squeeze_recency_bars

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        upper, mid, lower, bandwidth = bollinger_bands(df["close"], self.bb_period, self.bb_std)
        atr_val = atr(df, self.atr_period)
        recent_bw = bandwidth.tail(self.squeeze_lookback)
        if recent_bw.isna().any():
            return None

        bw_threshold = recent_bw.quantile(self.squeeze_percentile)
        # Diagnosed 2026-08-26 from real production data: this strategy
        # logged zero live trades in 7+ days while its regime-matched,
        # same-timeframe sibling (macd_momentum) fired twice in the
        # same window. Checking only bandwidth.iloc[-2] (the single bar
        # immediately before the breakout bar) requires the squeeze and
        # the breakout to land on consecutive bars - real compressions
        # build over several bars before price actually breaks out one
        # or two bars later, which this discarded. Widened to "was
        # squeezed at any point in the last squeeze_recency_bars bars
        # before the breakout bar" (excludes the breakout bar itself,
        # which is expected to be expanding, not squeezed).
        recency_window = bandwidth.iloc[-(self.squeeze_recency_bars + 1):-1]
        was_squeezed = bool((recency_window <= bw_threshold).any())

        channel_high = df["high"].rolling(self.channel_period).max()
        channel_low = df["low"].rolling(self.channel_period).min()
        price = df["close"].iloc[-1]
        cur_atr = atr_val.iloc[-1]
        if cur_atr <= 0 or pd.isna(cur_atr):
            return None

        broke_up = price > channel_high.iloc[-2]
        broke_down = price < channel_low.iloc[-2]

        meta = {
            "bandwidth": round(float(bandwidth.iloc[-1]), 6),
            "bandwidth_threshold": round(float(bw_threshold), 6),
            "channel_high": round(float(channel_high.iloc[-2]), 6),
            "channel_low": round(float(channel_low.iloc[-2]), 6),
            "atr": round(float(cur_atr), 6),
        }

        if not was_squeezed:
            return None

        if broke_up:
            sl = price - self.atr_stop_mult * cur_atr
            tp = price + self.atr_stop_mult * cur_atr * self.reward_risk
            return Signal(Direction.LONG, price, sl, tp, self.name,
                          f"Breakout above {self.channel_period}-bar high after volatility squeeze",
                          raw_score=0.7, meta=meta)

        if broke_down:
            sl = price + self.atr_stop_mult * cur_atr
            tp = price - self.atr_stop_mult * cur_atr * self.reward_risk
            return Signal(Direction.SHORT, price, sl, tp, self.name,
                          f"Breakdown below {self.channel_period}-bar low after volatility squeeze",
                          raw_score=0.7, meta=meta)

        return None
