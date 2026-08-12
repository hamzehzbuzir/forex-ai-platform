"""
Base strategy contract.

Every strategy is a pure function of historical data -> Signal. Strategies
never place trades or hold live state; that is the orchestrator's job.
This keeps every strategy independently backtestable and unit-testable.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
import pandas as pd


class Direction(str, Enum):
    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


@dataclass
class Signal:
    direction: Direction
    entry_price: float
    stop_loss: float
    take_profit: float
    strategy_name: str
    setup_reason: str
    raw_score: float = 0.0          # strategy's own confidence, 0-1
    meta: dict = field(default_factory=dict)  # indicator snapshot for logging/ML

    @property
    def risk_reward(self) -> float:
        risk = abs(self.entry_price - self.stop_loss)
        reward = abs(self.take_profit - self.entry_price)
        return round(reward / risk, 3) if risk > 0 else 0.0


class Strategy:
    """Subclass and implement `generate_signal`. `name` must be unique —
    it is the primary key used to tag trades in the database and to look
    strategies up in the strategy-selector model."""

    name: str = "base_strategy"
    min_bars_required: int = 200
    # Market regimes this strategy is designed for; used by the
    # market-condition router to decide whether to even ask this
    # strategy for a signal. See market_condition/regime_classifier.py
    suitable_regimes: tuple[str, ...] = ("trending", "ranging", "volatile", "quiet")

    def generate_signal(self, df: pd.DataFrame, symbol: str) -> Optional[Signal]:
        """df: OHLC(V) dataframe up to and including the current bar's close.
        Must only use df.iloc[-1] and earlier — never future bars.
        Returns None if no valid setup exists right now."""
        raise NotImplementedError

    def validate_data(self, df: pd.DataFrame) -> bool:
        return len(df) >= self.min_bars_required and not df[["open", "high", "low", "close"]].isna().any().any()
