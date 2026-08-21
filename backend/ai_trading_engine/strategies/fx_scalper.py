"""
Runner adapter for the FX-major scalper (backend/app/strategies/fx_ema_rsi_atr_scalper.py).

Same pattern as gold_scalp_video.py: the strategy module is a pure
research signal generator, this class just converts it into the common
Strategy contract. Stop/target are ATR-based (not gold's fixed-$ rule,
which only makes sense for one instrument's specific point-value
convention).
"""

from __future__ import annotations

import pandas as pd

from app.strategies.fx_ema_rsi_atr_scalper import build_signals

from .base import Direction, Signal, Strategy


class FxEmaRsiAtrScalper(Strategy):
    name = "fx_ema_rsi_atr_scalper"
    min_bars_required = 170
    suitable_regimes = ("trending", "ranging", "volatile", "quiet")

    def __init__(self, sl_atr_mult: float = 1.2, tp_atr_mult: float = 2.0):
        self.sl_atr_mult = sl_atr_mult
        self.tp_atr_mult = tp_atr_mult

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Signal | None:
        if not self.validate_data(df):
            return None

        signals = build_signals(df)
        latest = signals.iloc[-1]
        direction_value = int(latest["signal"])
        if direction_value not in {-1, 1}:
            return None

        entry = float(latest["close"])
        cur_atr = float(latest["atr"])
        if entry <= 0.0 or cur_atr <= 0.0:
            return None

        direction = Direction.LONG if direction_value == 1 else Direction.SHORT
        stop = entry - self.sl_atr_mult * cur_atr if direction is Direction.LONG else entry + self.sl_atr_mult * cur_atr
        target = entry + self.tp_atr_mult * cur_atr if direction is Direction.LONG else entry - self.tp_atr_mult * cur_atr

        return Signal(
            direction=direction,
            entry_price=entry,
            stop_loss=stop,
            take_profit=target,
            strategy_name=self.name,
            setup_reason="FX M5 EMA20/50 + RSI + ATR-vs-median scalp",
            raw_score=0.6,
            meta={
                "ema_fast": float(latest["ema_fast"]),
                "ema_slow": float(latest["ema_slow"]),
                "rsi": float(latest["rsi"]),
                "atr": cur_atr,
            },
        )
