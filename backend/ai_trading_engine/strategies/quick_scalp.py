"""
Quick Scalp strategy ("quick_scalp").

Purpose is different from every other strategy in this codebase: this
one is not chasing the best possible profit factor, it exists because
real production data (queried 2026-08-26) showed the account's other
approved strategies combined logged only 6 real trade decisions in
30 days (excluding gold_scalp_video_strategy, since retired) - too
quiet for a monthly-subscription product where the subscriber needs
to actually SEE the AI working. Built at the account owner's explicit
request for something "more creative" / higher-frequency, deliberately
risk-controlled (small stop, modest fixed target, no complex
multi-condition gating) so more trades doesn't mean more exposure.

Mechanism: classic RSI mean-reversion recovery cross, not zone/
structure-based like gold_1/smc_hazam - a genuinely different,
simpler trigger chosen specifically because it fires far more often
(RSI crosses oversold/overbought thresholds many times a week on most
majors at M5), not because it's a stronger edge. No H4/H1 context
requirement, no liquidity-sweep gate, no session filter by default -
every one of those was a deliberate frequency-reducing choice in the
zone-based strategies; this strategy deliberately omits them.

Entry: RSI(14) recovering back above `oversold` (long) or back below
`overbought` (short) - the crossing bar, not merely being oversold/
overbought (avoids catching a falling knife mid-plunge).
Stop: stop_atr_mult (default 1.0) * ATR(14) from entry.
Target: reward_risk (default 1.2) multiple of the stop distance -
deliberately close to 1:1, since the point is trade frequency and
controlled risk, not chasing a large asymmetric payoff.

No backtest evidence yet as of writing this file - registered at
default RESEARCH validation status. Given the differing goal (real
trade frequency matters here, not just profit factor), the account
owner and I should look at BOTH trade count and downside (max
drawdown, consistency) before approving, not hold this to the exact
same profit-factor bar as the quality-focused strategies - but it
still needs a real, honest backtest, not a guess.
"""

from __future__ import annotations

from typing import Optional
import pandas as pd

from ai_trading_engine.indicators.technical import atr, rsi, session_of

from .base import Direction, Signal, Strategy

HIGH_LIQUIDITY_SESSIONS = frozenset({"london", "new_york", "london_ny_overlap"})


class QuickScalp(Strategy):
    name = "quick_scalp"
    min_bars_required = 30

    def __init__(self, rsi_period: int = 14, oversold: float = 30.0, overbought: float = 70.0,
                 atr_period: int = 14, stop_atr_mult: float = 1.0, reward_risk: float = 1.2,
                 allow_long: bool = True, allow_short: bool = True,
                 require_high_liquidity_session: bool = False):
        self.rsi_period = rsi_period
        self.oversold = oversold
        self.overbought = overbought
        self.atr_period = atr_period
        self.stop_atr_mult = stop_atr_mult
        self.reward_risk = reward_risk
        self.allow_long = allow_long
        self.allow_short = allow_short
        self.require_high_liquidity_session = require_high_liquidity_session

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None
        if self.require_high_liquidity_session:
            if session_of(pd.Timestamp(df.index[-1])) not in HIGH_LIQUIDITY_SESSIONS:
                return None

        rsi_series = rsi(df["close"], self.rsi_period)
        if len(rsi_series) < 2:
            return None
        prev_rsi = rsi_series.iloc[-2]
        cur_rsi = rsi_series.iloc[-1]
        if pd.isna(prev_rsi) or pd.isna(cur_rsi):
            return None

        cur_atr = atr(df, self.atr_period).iloc[-1]
        if pd.isna(cur_atr) or cur_atr <= 0:
            return None

        entry = float(df["close"].iloc[-1])
        meta = {"rsi": round(float(cur_rsi), 2), "prev_rsi": round(float(prev_rsi), 2)}

        if self.allow_long and prev_rsi <= self.oversold and cur_rsi > self.oversold:
            sl = entry - self.stop_atr_mult * cur_atr
            if sl >= entry:
                return None
            tp = entry + self.reward_risk * (entry - sl)
            return Signal(
                Direction.LONG, entry, sl, tp, self.name,
                f"RSI recovery cross above {self.oversold:.0f} ({prev_rsi:.1f} -> {cur_rsi:.1f})",
                raw_score=0.5, meta=meta,
            )

        if self.allow_short and prev_rsi >= self.overbought and cur_rsi < self.overbought:
            sl = entry + self.stop_atr_mult * cur_atr
            if sl <= entry:
                return None
            tp = entry - self.reward_risk * (sl - entry)
            return Signal(
                Direction.SHORT, entry, sl, tp, self.name,
                f"RSI recovery cross below {self.overbought:.0f} ({prev_rsi:.1f} -> {cur_rsi:.1f})",
                raw_score=0.5, meta=meta,
            )

        return None
