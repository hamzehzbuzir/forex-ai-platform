from __future__ import annotations
import numpy as np
import pandas as pd

from ai_trading_engine.strategies import build_default_strategies
from ai_trading_engine.backtest.engine import BacktestEngine, BacktestConfig
from ai_trading_engine.market_condition.regime_classifier import RegimeClassifier


def make_synthetic_ohlc(n=700, seed=7):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n, freq="h", tz="UTC")
    returns = rng.normal(0.00002, 0.0006, n)
    close = 1.10 * np.exp(np.cumsum(returns))
    high = close * (1 + np.abs(rng.normal(0, 0.0004, n)))
    low = close * (1 - np.abs(rng.normal(0, 0.0004, n)))
    open_ = np.roll(close, 1); open_[0] = close[0]
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": 100}, index=idx)
    df["high"] = df[["open", "close", "high"]].max(axis=1)
    df["low"] = df[["open", "close", "low"]].min(axis=1)
    return df


def test_all_strategies_and_regime_execute():
    df = make_synthetic_ohlc()
    regime = RegimeClassifier().classify(df)
    assert regime.regime in {"trending", "ranging", "volatile", "quiet"}
    engine = BacktestEngine(BacktestConfig())
    for strategy in build_default_strategies():
        result = engine.run(df, strategy, "EURUSD")
        assert "trades" in result and "equity_curve" in result and "final_balance" in result
