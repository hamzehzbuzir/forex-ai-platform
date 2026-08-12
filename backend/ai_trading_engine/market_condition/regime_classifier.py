"""
Market condition / regime classifier.

This is the "market understanding" layer: before asking any strategy
for a signal, the engine classifies the current market into a regime.
Only strategies whose `suitable_regimes` includes the current regime
are even queried (see orchestrator/decision_engine.py). This is a
deterministic, explainable rule-based classifier by design — the
ML layer (ml/strategy_selector.py) later learns a *soft* weighting on
top of this hard filter, but the hard filter itself stays rule-based
so behaviour never becomes a black box the team can't reason about.
"""

from __future__ import annotations
from dataclasses import dataclass
import pandas as pd

from ai_trading_engine.indicators.technical import adx, atr, bollinger_bands, ema


@dataclass
class RegimeSnapshot:
    regime: str                 # "trending" | "ranging" | "volatile" | "quiet"
    adx: float
    atr_percentile: float       # current ATR vs its own trailing distribution
    bandwidth_percentile: float
    trend_direction: str        # "up" | "down" | "flat"
    session: str


class RegimeClassifier:
    def __init__(self, adx_period: int = 14, atr_period: int = 14,
                 lookback: int = 250, trend_ema_period: int = 100,
                 adx_trend_threshold: float = 22.0,
                 volatility_high_percentile: float = 0.8,
                 volatility_low_percentile: float = 0.2):
        self.adx_period = adx_period
        self.atr_period = atr_period
        self.lookback = lookback
        self.trend_ema_period = trend_ema_period
        self.adx_trend_threshold = adx_trend_threshold
        self.volatility_high_percentile = volatility_high_percentile
        self.volatility_low_percentile = volatility_low_percentile

    def classify(self, df: pd.DataFrame) -> RegimeSnapshot:
        adx_series = adx(df, self.adx_period)
        atr_series = atr(df, self.atr_period)
        _, _, _, bandwidth = bollinger_bands(df["close"])
        trend_ema = ema(df["close"], self.trend_ema_period)

        cur_adx = float(adx_series.iloc[-1])
        recent_atr = atr_series.tail(self.lookback).dropna()
        recent_bw = bandwidth.tail(self.lookback).dropna()

        atr_pct = float((recent_atr <= recent_atr.iloc[-1]).mean()) if len(recent_atr) else 0.5
        bw_pct = float((recent_bw <= recent_bw.iloc[-1]).mean()) if len(recent_bw) else 0.5

        price = df["close"].iloc[-1]
        ema_val = trend_ema.iloc[-1]
        if pd.isna(ema_val):
            trend_dir = "flat"
        elif price > ema_val * 1.0005:
            trend_dir = "up"
        elif price < ema_val * 0.9995:
            trend_dir = "down"
        else:
            trend_dir = "flat"

        if atr_pct >= self.volatility_high_percentile:
            regime = "volatile"
        elif cur_adx >= self.adx_trend_threshold:
            regime = "trending"
        elif atr_pct <= self.volatility_low_percentile:
            regime = "quiet"
        else:
            regime = "ranging"

        from ai_trading_engine.indicators.technical import session_of
        session = session_of(df.index[-1])

        return RegimeSnapshot(
            regime=regime, adx=cur_adx, atr_percentile=atr_pct,
            bandwidth_percentile=bw_pct, trend_direction=trend_dir, session=session,
        )
