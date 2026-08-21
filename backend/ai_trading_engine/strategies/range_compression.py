"""
Range-compression breakout strategy (v2 — confirmed breakout, not anticipation).

v1 tried to anticipate the breakout direction from inside the coil using an
EMA slope bias and lost money in backtest (~30% win rate against a 2:1
target — worse than chance). Redesigned around established
compression-breakout practice instead of guessing a direction:

  - TTM Squeeze (John Carter): the standard trigger is the squeeze
    *firing* (volatility expanding back out of the coil), not the coil
    itself — trade the release, not the anticipation.
  - False-breakout filtering: require the close (not just a wick) beyond
    the compressed range on TWO consecutive bars, plus a breakout bar
    that is notably larger than normal (>= ~1 ATR) with a strong close
    near its extreme (little opposing wick). Single-bar/wick-only breaks
    are the single biggest source of false signals in naive breakout
    systems.
  - NR7 / narrow-range breakout practice: the stop sits at the OPPOSITE
    edge of the broken range, not a tight buffer just past entry — a
    stop that close only invites the exact whipsaw the compression
    filter was meant to avoid.

Still fills the one regime the rest of the roster barely touches ("quiet"
— see market_condition/regime_classifier.py); "ranging" is included too
because by the second confirmation bar the smoothed ATR the regime
classifier uses has often already ticked the reading up out of "quiet".

v3: backtest across pairs showed the edge only held on EURUSD, and only
during active-session breakouts — a compression release during a dead
session (thin liquidity) is more often noise than the start of a real
move. Added a session filter and tightened the breakout-size/close
-strength thresholds to trade fewer, higher-conviction setups.
"""

from __future__ import annotations
from typing import Optional
import pandas as pd

from .base import Strategy, Signal, Direction
from ai_trading_engine.indicators.technical import atr, session_of


class RangeCompressionBreakout(Strategy):
    name = "range_compression_breakout"
    min_bars_required = 170
    suitable_regimes = ("quiet", "ranging")

    def __init__(self, range_window: int = 20, compression_lookback: int = 100,
                 compression_percentile: float = 0.25, atr_period: int = 14,
                 breakout_atr_mult: float = 1.2, close_position_min: float = 0.7,
                 stop_buffer_atr_mult: float = 0.25, reward_risk: float = 1.8,
                 active_sessions: tuple[str, ...] = ("london", "new_york", "london_ny_overlap")):
        self.range_window = range_window
        self.compression_lookback = compression_lookback
        self.compression_percentile = compression_percentile
        self.atr_period = atr_period
        self.breakout_atr_mult = breakout_atr_mult
        self.close_position_min = close_position_min
        self.stop_buffer_atr_mult = stop_buffer_atr_mult
        self.reward_risk = reward_risk
        self.active_sessions = active_sessions

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        # Compression during a dead session (e.g. late Asia for EURUSD) is
        # more often just low participation than a genuine coil, and its
        # "breakout" is more often noise than the start of a real move.
        if session_of(df.index[-1]) not in self.active_sessions:
            return None

        # "Mother range": the compressed channel BEFORE the two candles
        # that must confirm the breakout — never includes them, or the
        # range would chase the very breakout it's supposed to be
        # measured against.
        channel_high = df["high"].rolling(self.range_window).max()
        channel_low = df["low"].rolling(self.range_window).min()
        channel_width = channel_high - channel_low

        mother_idx = -3  # last bar strictly before the 2 confirmation bars
        trailing = channel_width.iloc[mother_idx - self.compression_lookback: mother_idx]
        if trailing.isna().any() or len(trailing) < self.compression_lookback:
            return None
        width_threshold = trailing.quantile(self.compression_percentile)

        mother_width = channel_width.iloc[mother_idx]
        if pd.isna(mother_width) or width_threshold <= 0 or mother_width > width_threshold:
            return None

        range_high = channel_high.iloc[mother_idx]
        range_low = channel_low.iloc[mother_idx]

        atr_val = atr(df, self.atr_period)
        cur_atr = atr_val.iloc[-1]
        if pd.isna(cur_atr) or cur_atr <= 0:
            return None

        prev_close = df["close"].iloc[-2]
        cur_high = df["high"].iloc[-1]
        cur_low = df["low"].iloc[-1]
        cur_close = df["close"].iloc[-1]
        cur_range = cur_high - cur_low
        if cur_range <= 0:
            return None

        meta = {
            "range_high": round(float(range_high), 6),
            "range_low": round(float(range_low), 6),
            "mother_width": round(float(mother_width), 6),
            "width_threshold": round(float(width_threshold), 6),
            "atr": round(float(cur_atr), 6),
        }

        big_enough = cur_range >= self.breakout_atr_mult * cur_atr

        broke_up = (prev_close > range_high and cur_close > range_high and big_enough
                    and (cur_close - cur_low) / cur_range >= self.close_position_min)
        broke_down = (prev_close < range_low and cur_close < range_low and big_enough
                      and (cur_high - cur_close) / cur_range >= self.close_position_min)

        if broke_up:
            sl = range_low - self.stop_buffer_atr_mult * cur_atr
            if sl >= cur_close:
                return None
            tp = cur_close + self.reward_risk * (cur_close - sl)
            return Signal(Direction.LONG, cur_close, sl, tp, self.name,
                          f"2-bar confirmed break above {self.range_window}-bar compressed range "
                          f"({mother_width:.6f} vs threshold {width_threshold:.6f}), strong close",
                          raw_score=0.65, meta=meta)

        if broke_down:
            sl = range_high + self.stop_buffer_atr_mult * cur_atr
            if sl <= cur_close:
                return None
            tp = cur_close - self.reward_risk * (sl - cur_close)
            return Signal(Direction.SHORT, cur_close, sl, tp, self.name,
                          f"2-bar confirmed break below {self.range_window}-bar compressed range "
                          f"({mother_width:.6f} vs threshold {width_threshold:.6f}), strong close",
                          raw_score=0.65, meta=meta)

        return None
