"""
Mean-reversion strategy.

Standard range-trading approach documented widely in academic market
microstructure literature and retail/professional practice: fade
extended moves back toward the mean when RSI is at an extreme AND price
has pierced a Bollinger Band, but ONLY when ADX confirms the market is
NOT trending (mean reversion strategies bleed money in strong trends —
this filter is the single most important line in this file).
"""

from __future__ import annotations
from typing import Optional
import pandas as pd

from .base import Strategy, Signal, Direction
from ai_trading_engine.indicators.technical import rsi, bollinger_bands, adx, atr


class RsiBollingerMeanReversion(Strategy):
    name = "rsi_bollinger_mean_reversion"
    min_bars_required = 210
    suitable_regimes = ("ranging",)

    def __init__(self, rsi_period: int = 14, rsi_oversold: float = 30.0,
                 rsi_overbought: float = 70.0, bb_period: int = 20,
                 bb_std: float = 2.0, adx_period: int = 14,
                 adx_max_for_ranging: float = 20.0, atr_period: int = 14,
                 atr_stop_mult: float = 1.2, reward_risk: float = 1.5):
        self.rsi_period = rsi_period
        self.rsi_oversold = rsi_oversold
        self.rsi_overbought = rsi_overbought
        self.bb_period = bb_period
        self.bb_std = bb_std
        self.adx_period = adx_period
        self.adx_max_for_ranging = adx_max_for_ranging
        self.atr_period = atr_period
        self.atr_stop_mult = atr_stop_mult
        self.reward_risk = reward_risk

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        rsi_val = rsi(df["close"], self.rsi_period)
        upper, mid, lower, bandwidth = bollinger_bands(df["close"], self.bb_period, self.bb_std)
        adx_val = adx(df, self.adx_period)
        atr_val = atr(df, self.atr_period)

        price = df["close"].iloc[-1]
        cur_rsi = rsi_val.iloc[-1]
        cur_adx = adx_val.iloc[-1]
        cur_atr = atr_val.iloc[-1]
        if pd.isna(upper.iloc[-1]) or cur_atr <= 0:
            return None

        is_ranging = cur_adx <= self.adx_max_for_ranging
        meta = {
            "rsi": round(float(cur_rsi), 2),
            "bb_upper": round(float(upper.iloc[-1]), 6),
            "bb_lower": round(float(lower.iloc[-1]), 6),
            "adx": round(float(cur_adx), 2),
            "atr": round(float(cur_atr), 6),
        }

        if not is_ranging:
            return None

        # Oversold + pierced/touched lower band -> long reversion to mean
        if cur_rsi <= self.rsi_oversold and price <= lower.iloc[-1]:
            sl = price - self.atr_stop_mult * cur_atr
            tp = float(mid.iloc[-1])
            if tp <= price:  # target must make sense
                return None
            # The mean can sit close enough to price that the trip to it does
            # not pay for the ATR stop. Honour the declared reward:risk floor
            # instead of taking the setup at whatever ratio the band offers.
            if (tp - price) < self.reward_risk * (price - sl):
                return None
            score = min(1.0, (self.rsi_oversold - cur_rsi) / self.rsi_oversold + 0.3)
            return Signal(Direction.LONG, price, sl, tp, self.name,
                          f"RSI={cur_rsi:.1f} oversold at lower BB, ADX={cur_adx:.1f} (ranging)",
                          raw_score=min(score, 1.0), meta=meta)

        # Overbought + pierced/touched upper band -> short reversion to mean
        if cur_rsi >= self.rsi_overbought and price >= upper.iloc[-1]:
            sl = price + self.atr_stop_mult * cur_atr
            tp = float(mid.iloc[-1])
            if tp >= price:
                return None
            if (price - tp) < self.reward_risk * (sl - price):
                return None
            score = min(1.0, (cur_rsi - self.rsi_overbought) / (100 - self.rsi_overbought) + 0.3)
            return Signal(Direction.SHORT, price, sl, tp, self.name,
                          f"RSI={cur_rsi:.1f} overbought at upper BB, ADX={cur_adx:.1f} (ranging)",
                          raw_score=min(score, 1.0), meta=meta)

        return None
