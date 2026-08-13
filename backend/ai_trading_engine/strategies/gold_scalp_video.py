"""Runner adapter for the research-only Gold Scalp candidate.

The runner remains responsible for execution and risk controls.  This class
only converts the existing XAU EMA/RSI/ATR research signal into the common
strategy contract so it can be recorded and evaluated on DEMO.
"""

from __future__ import annotations

import pandas as pd

from app.strategies.xau_ema_rsi_atr_scalper import build_signals

from .base import Direction, Signal, Strategy


class GoldScalpVideoStrategy(Strategy):
    name = "gold_scalp_video_strategy"
    min_bars_required = 50
    suitable_regimes = ("trending", "ranging", "volatile", "quiet")

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Signal | None:
        # Broker suffixes such as XAUUSD.a are accepted, but other instruments
        # can never produce a Gold Scalp signal.
        if not str(symbol).strip().upper().startswith("XAUUSD"):
            return None

        if not self.validate_data(df):
            return None

        signals = build_signals(df)
        latest = signals.iloc[-1]
        direction_value = int(latest["signal"])

        if direction_value not in {-1, 1}:
            return None

        entry = float(latest["close"])
        atr = float(latest["atr"])
        if entry <= 0.0 or atr <= 0.0:
            return None

        direction = Direction.LONG if direction_value == 1 else Direction.SHORT
        stop = entry - atr if direction is Direction.LONG else entry + atr
        target = entry + (1.5 * atr) if direction is Direction.LONG else entry - (1.5 * atr)

        return Signal(
            direction=direction,
            entry_price=entry,
            stop_loss=stop,
            take_profit=target,
            strategy_name=self.name,
            setup_reason="XAU M5 EMA/RSI/ATR research setup",
            raw_score=0.65,
            meta={
                "ema_fast": float(latest["ema_fast"]),
                "ema_slow": float(latest["ema_slow"]),
                "rsi": float(latest["rsi"]),
                "atr": atr,
                "validation_status": "RESEARCH_DEMO_ONLY",
            },
        )
