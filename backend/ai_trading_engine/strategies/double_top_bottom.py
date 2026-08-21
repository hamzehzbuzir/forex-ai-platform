"""
Double Top / Double Bottom reversal strategy.

Sourced from the "SIMPLE TRADING BOOK" (Horus Trading Academy /
Mohamed Nagy) - most of that book is freehand trendline patterns
(triangles, wedges, flags) that are more art than codeable rule, but
Double Top/Bottom is the one pattern in it with a genuinely precise,
well-established definition: two swing extremes at roughly the same
price, a real pullback between them (the "neckline"), confirmed by a
close through the neckline. Target is the textbook measured move -
the pattern's own height, projected from the neckline.

Fractal swing points (indicators.technical.swing_highs_lows) are only
confirmed `window` bars after they form, so the pattern search is
restricted to bars old enough to already be confirmed - only the
entry trigger itself (the neckline break) ever looks at the current,
unconfirmed bar, which is how a live signal is possible at all.
"""

from __future__ import annotations
from typing import Optional
import pandas as pd

from .base import Strategy, Signal, Direction
from ai_trading_engine.indicators.technical import atr, swing_highs_lows


class DoubleTopBottomReversal(Strategy):
    name = "double_top_bottom_reversal"
    min_bars_required = 170

    def __init__(self, swing_window: int = 5, lookback: int = 150,
                 peak_tolerance_pct: float = 0.0015, min_pullback_atr_mult: float = 1.5,
                 min_bar_gap: int = 10, atr_period: int = 14,
                 min_pattern_height_atr_mult: float = 1.0, stop_buffer_atr_mult: float = 0.25,
                 min_reward_risk: float = 0.7, breakout_size_atr_mult: float = 0.5):
        # The book's own convention - stop beyond the *opposite* peak,
        # target at the measured move from the neckline - gives roughly
        # 1:1 R:R by construction (entry sits only just past the
        # neckline, so risk-to-stop and reward-to-target are both about
        # one pattern height). An RR floor near 2 would reject nearly
        # every real signal; this only screens out truly degenerate
        # geometry.
        self.swing_window = swing_window
        self.lookback = lookback
        self.peak_tolerance_pct = peak_tolerance_pct
        self.min_pullback_atr_mult = min_pullback_atr_mult
        self.min_bar_gap = min_bar_gap
        self.atr_period = atr_period
        self.min_pattern_height_atr_mult = min_pattern_height_atr_mult
        self.stop_buffer_atr_mult = stop_buffer_atr_mult
        self.min_reward_risk = min_reward_risk
        self.breakout_size_atr_mult = breakout_size_atr_mult

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        window = self.swing_window
        confirmed_len = len(df) - window
        if confirmed_len < self.lookback:
            return None

        atr_val = atr(df, self.atr_period)
        cur_atr = atr_val.iloc[-1]
        if pd.isna(cur_atr) or cur_atr <= 0:
            return None

        is_high, is_low = swing_highs_lows(df, window=window)
        search_start = confirmed_len - self.lookback

        prev_close = df["close"].iloc[-2]
        cur_close = df["close"].iloc[-1]
        cur_range = df["high"].iloc[-1] - df["low"].iloc[-1]
        if cur_range <= 0:
            return None
        big_enough = cur_range >= self.breakout_size_atr_mult * cur_atr

        high_idx = [i for i in range(search_start, confirmed_len) if is_high.iloc[i]]
        low_idx = [i for i in range(search_start, confirmed_len) if is_low.iloc[i]]

        # Double top: two comparable swing highs with a genuine pullback
        # (the neckline low) between them - most recent candidate pair
        # first, backing off to slightly older peaks only if the newest
        # one turns out to be a stray bump with no real partner.
        for a in range(len(high_idx) - 1, 0, -1):
            i2 = high_idx[a]
            for b in range(a - 1, -1, -1):
                i1 = high_idx[b]
                if i2 - i1 < self.min_bar_gap:
                    continue
                peak1, peak2 = df["high"].iloc[i1], df["high"].iloc[i2]
                if abs(peak1 - peak2) / peak2 > self.peak_tolerance_pct:
                    continue
                neckline = df["low"].iloc[i1:i2 + 1].min()
                peak_avg = (peak1 + peak2) / 2
                if peak_avg - neckline < self.min_pullback_atr_mult * cur_atr:
                    continue

                if prev_close >= neckline and cur_close < neckline and big_enough:
                    pattern_height = peak_avg - neckline
                    if pattern_height >= self.min_pattern_height_atr_mult * cur_atr:
                        sl = max(peak1, peak2) + self.stop_buffer_atr_mult * cur_atr
                        tp = neckline - pattern_height
                        if sl > cur_close and tp < cur_close:
                            signal = Signal(
                                Direction.SHORT, cur_close, sl, tp, self.name,
                                f"Double top: peaks {peak1:.6f}/{peak2:.6f}, "
                                f"neckline {neckline:.6f} broken",
                                raw_score=0.6,
                                meta={"peak1": round(float(peak1), 6), "peak2": round(float(peak2), 6),
                                      "neckline": round(float(neckline), 6), "atr": round(float(cur_atr), 6)},
                            )
                            if signal.risk_reward >= self.min_reward_risk:
                                return signal
                break  # only ever test the most recent qualifying pair per outer peak

        # Double bottom: mirror image.
        for a in range(len(low_idx) - 1, 0, -1):
            i2 = low_idx[a]
            for b in range(a - 1, -1, -1):
                i1 = low_idx[b]
                if i2 - i1 < self.min_bar_gap:
                    continue
                trough1, trough2 = df["low"].iloc[i1], df["low"].iloc[i2]
                if abs(trough1 - trough2) / trough2 > self.peak_tolerance_pct:
                    continue
                neckline = df["high"].iloc[i1:i2 + 1].max()
                trough_avg = (trough1 + trough2) / 2
                if neckline - trough_avg < self.min_pullback_atr_mult * cur_atr:
                    continue

                if prev_close <= neckline and cur_close > neckline and big_enough:
                    pattern_height = neckline - trough_avg
                    if pattern_height >= self.min_pattern_height_atr_mult * cur_atr:
                        sl = min(trough1, trough2) - self.stop_buffer_atr_mult * cur_atr
                        tp = neckline + pattern_height
                        if sl < cur_close and tp > cur_close:
                            signal = Signal(
                                Direction.LONG, cur_close, sl, tp, self.name,
                                f"Double bottom: troughs {trough1:.6f}/{trough2:.6f}, "
                                f"neckline {neckline:.6f} broken",
                                raw_score=0.6,
                                meta={"trough1": round(float(trough1), 6), "trough2": round(float(trough2), 6),
                                      "neckline": round(float(neckline), 6), "atr": round(float(cur_atr), 6)},
                            )
                            if signal.risk_reward >= self.min_reward_risk:
                                return signal
                break

        return None
