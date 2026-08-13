from __future__ import annotations

import numpy as np
import pandas as pd

from ai_trading_engine.strategies.gold_scalp_video import GoldScalpVideoStrategy


def _candles() -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=80, freq="5min", tz="UTC")
    close = np.linspace(4300.0, 4340.0, len(index))
    return pd.DataFrame(
        {
            "open": close - 0.2,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 100.0,
        },
        index=index,
    )


def test_gold_scalp_never_signals_for_non_gold_symbol():
    strategy = GoldScalpVideoStrategy()

    assert strategy.generate_signal(_candles(), "EURUSD") is None


def test_gold_scalp_runner_adapter_returns_well_formed_signal_or_wait():
    strategy = GoldScalpVideoStrategy()
    signal = strategy.generate_signal(_candles(), "XAUUSD")

    if signal is not None:
        assert signal.strategy_name == "gold_scalp_video_strategy"
        assert signal.risk_reward == 1.5
        assert signal.meta["validation_status"] == "RESEARCH_DEMO_ONLY"
