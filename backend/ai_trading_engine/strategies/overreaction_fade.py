"""FX overreaction fade ("fx_overreaction_fade").

Source: Larson & Madura (2001), "Overreaction and underreaction in the
foreign exchange market", Global Finance Journal 12(1), and Parikakis &
Syriopoulos (2008), "Contrarian strategy and overreaction in foreign
exchange markets", Research in International Business and Finance 22(3).
Both measure exchange-rate behaviour after an extreme one-day move and
find a subsequent reversal for several currencies (the US dollar against
the euro among them), strongest when the move has no identifiable news
cause; the British pound was the notable underreactor in both samples.

Mechanic, evaluated on closed H1 candles with the runner's 320-candle
window (min_bars_required is sized to fit inside it):
  1. day_move = close - close[day_bars ago]
  2. adr      = mean of the rolling day_bars high-low range over the last
                adr_bars candles - the yardstick for "extreme"
  3. extreme  = |day_move| >= threshold_adr * adr on this bar and NOT on
                the previous one (first crossing only, so a stop-out is
                not followed by re-entering the same move every hour)
  4. fresh    = close sits within extreme_tolerance_atr * ATR of the
                day_bars high (short) / low (long) - the move is still at
                its extreme rather than already partly reversed
  5. fade it: stop beyond that extreme by atr_stop_mult * ATR, target at
     reward_risk * stop distance.

suitable_regimes is every regime on purpose: the setup IS a volatility
event, so "volatile"/"trending" is the norm rather than a reason to skip
it, and backtests never apply the regime gate - live must not either.

RESULT (2026-09-14) - FAILED, stays RESEARCH. scripts/backtest_
overreaction_fade.py on 60k H1 bars per symbol (2017-2026, the live
320-candle window, real spreads): 1,108 trades across 9 symbols, win rate
32.5%, PF 0.914, net -$499 on a $3,000 account; best symbol GBPUSD at PF
1.17, none clears the gate. scripts/event_study_extreme_day.py shows why
and why no retuning can help: the mean 24/48-bar return after a first
crossing of 1.5x ADR is 0 +/- 2 bps with ~50% of moves reversing - the
anomaly the papers measured in 1990s-2000s data is simply absent from
this broker's 2017-2026 majors. The continuation that shows up in the
pooled numbers at 2.0x ADR does not survive a 2017-21 / 2022-26 split
(per-symbol |t| < 2.5 everywhere, sign flips at 2.5x). Kept registered so
the negative result is not rediscovered the hard way.
"""

from __future__ import annotations

from typing import Optional

import pandas as pd

from ai_trading_engine.indicators.technical import atr

from .base import Direction, Signal, Strategy


class FxOverreactionFade(Strategy):
    name = "fx_overreaction_fade"
    min_bars_required = 270
    suitable_regimes = ("trending", "ranging", "volatile", "quiet")

    def __init__(self, day_bars: int = 24, adr_bars: int = 240,
                 threshold_adr: float = 1.5, atr_period: int = 14,
                 atr_stop_mult: float = 1.0, extreme_tolerance_atr: float = 0.25,
                 reward_risk: float = 2.0):
        self.day_bars = day_bars
        self.adr_bars = adr_bars
        self.threshold_adr = threshold_adr
        self.atr_period = atr_period
        self.atr_stop_mult = atr_stop_mult
        self.extreme_tolerance_atr = extreme_tolerance_atr
        self.reward_risk = reward_risk

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        if not self.validate_data(df):
            return None

        close = df["close"]
        high = df["high"]
        low = df["low"]

        day_move = close - close.shift(self.day_bars)
        day_range = high.rolling(self.day_bars).max() - low.rolling(self.day_bars).min()
        adr = day_range.rolling(self.adr_bars).mean()
        atr_val = atr(df, self.atr_period)

        cur_move = float(day_move.iloc[-1])
        prev_move = float(day_move.iloc[-2])
        cur_adr = float(adr.iloc[-1])
        cur_atr = float(atr_val.iloc[-1])
        if any(pd.isna(v) for v in (cur_move, prev_move, cur_adr, cur_atr)):
            return None
        if cur_adr <= 0 or cur_atr <= 0:
            return None

        threshold = self.threshold_adr * cur_adr
        if abs(cur_move) < threshold or abs(prev_move) >= threshold:
            return None

        price = float(close.iloc[-1])
        window_high = float(high.iloc[-self.day_bars:].max())
        window_low = float(low.iloc[-self.day_bars:].min())
        tolerance = self.extreme_tolerance_atr * cur_atr
        meta = {
            "day_move": round(cur_move, 6),
            "adr": round(cur_adr, 6),
            "move_over_adr": round(abs(cur_move) / cur_adr, 3),
            "atr": round(cur_atr, 6),
            "window_high": round(window_high, 6),
            "window_low": round(window_low, 6),
        }
        score = min(1.0, 0.5 + (abs(cur_move) / threshold - 1.0))

        if cur_move > 0:
            if window_high - price > tolerance:
                return None
            sl = window_high + self.atr_stop_mult * cur_atr
            tp = price - self.reward_risk * (sl - price)
            return Signal(Direction.SHORT, price, sl, tp, self.name,
                          f"1-day move +{abs(cur_move) / cur_adr:.2f}x ADR closing at its high; fading",
                          raw_score=score, meta=meta)

        if price - window_low > tolerance:
            return None
        sl = window_low - self.atr_stop_mult * cur_atr
        tp = price + self.reward_risk * (price - sl)
        return Signal(Direction.LONG, price, sl, tp, self.name,
                      f"1-day move -{abs(cur_move) / cur_adr:.2f}x ADR closing at its low; fading",
                      raw_score=score, meta=meta)
