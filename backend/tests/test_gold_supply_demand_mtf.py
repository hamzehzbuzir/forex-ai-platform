"""Real tests for Gold1SupplyDemand's opt-in _mtf_aligned() (added
2026-08-26) - the one piece of gold_1 genuinely new here, not
previously covered by any unit test (gold_1 has otherwise only ever
been validated via real MT5 backtests, per this repo's established
pattern). Confirms the M5/M15 momentum-alignment gate actually blocks
misaligned directions and passes aligned ones, and that it's off by
default so the live-approved short config is unaffected."""

from __future__ import annotations

import pandas as pd

from ai_trading_engine.strategies.gold_supply_demand import Gold1SupplyDemand


def _rising_m1(periods: int, start_price: float = 100.0, step: float = 0.01) -> pd.DataFrame:
    index = pd.date_range("2026-01-01", periods=periods, freq="min", tz="UTC")
    closes = [start_price + step * i for i in range(periods)]
    rows = [(c, c + 0.005, c - 0.005, c) for c in closes]
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def test_mtf_alignment_is_off_by_default():
    strategy = Gold1SupplyDemand()
    assert strategy.require_mtf_alignment is False


def test_rising_m1_series_aligns_with_up_direction():
    strategy = Gold1SupplyDemand(mtf_m5_lookback_bars=3, mtf_m15_lookback_bars=2)
    df = _rising_m1(periods=120)  # 120 M1 bars -> 24 M5 bars, 8 M15 bars

    assert strategy._mtf_aligned(df, "up") is True
    assert strategy._mtf_aligned(df, "down") is False


def test_falling_m1_series_aligns_with_down_direction():
    strategy = Gold1SupplyDemand(mtf_m5_lookback_bars=3, mtf_m15_lookback_bars=2)
    df = _rising_m1(periods=120, start_price=200.0, step=-0.01)

    assert strategy._mtf_aligned(df, "down") is True
    assert strategy._mtf_aligned(df, "up") is False


def test_insufficient_resampled_history_fails_closed():
    # Too few M1 bars to build mtf_m15_lookback_bars+1 M15 candles -
    # must reject rather than silently pass with no real confirmation.
    strategy = Gold1SupplyDemand(mtf_m5_lookback_bars=3, mtf_m15_lookback_bars=8)
    df = _rising_m1(periods=20)

    assert strategy._mtf_aligned(df, "up") is False
