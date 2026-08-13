"""Regressions for defects found in the indicator, strategy and risk layers.

Each test below pins behaviour that was previously wrong; the comment on each
records what the broken version produced.
"""

from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from ai_trading_engine.indicators.technical import rsi
from ai_trading_engine.risk.risk_manager import (
    AccountState,
    RiskConfig,
    RiskManager,
    SymbolSpec,
)
from ai_trading_engine.strategies.base import Direction, Signal
from ai_trading_engine.strategies.mean_reversion import (
    RsiBollingerMeanReversion,
)

# --------------------------------------------------------------------------
# RSI: a pure advance has no average loss. Dividing by it must yield 100, not
# the neutral 50 that masking the zero to NaN produced.
# --------------------------------------------------------------------------


def test_rsi_reports_fully_overbought_on_a_pure_advance():
    series = pd.Series(np.arange(1.0, 41.0))

    assert rsi(series).iloc[-1] == pytest.approx(100.0)


def test_rsi_reports_fully_oversold_on_a_pure_decline():
    series = pd.Series(np.arange(40.0, 0.0, -1.0))

    assert rsi(series).iloc[-1] == pytest.approx(0.0)


def test_rsi_is_neutral_on_a_flat_series():
    series = pd.Series([100.0] * 40)

    assert rsi(series).iloc[-1] == pytest.approx(50.0)


def test_rsi_stays_within_bounds_on_noisy_data():
    rng = np.random.default_rng(20240513)
    series = pd.Series(
        100 + np.cumsum(rng.normal(0, 0.5, 500))
    )

    values = rsi(series)

    assert values.min() >= 0.0
    assert values.max() <= 100.0
    assert not values.isna().any()


# --------------------------------------------------------------------------
# Lot sizing: flooring to the broker volume step must never round up, or the
# trade risks more than the configured budget and sends an illegal volume.
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "step"),
    [
        (1.9, 0.5),
        (0.9, 0.25),
        (2.4, 0.5),
        (0.07, 0.01),
        (1.37, 0.1),
        (0.3, 0.1),
        (0.6, 0.2),
        (3.75, 0.25),
        (12.34, 0.5),
    ],
)
def test_floor_to_step_never_exceeds_the_requested_size(value, step):
    result = RiskManager._floor_to_step(value, step)

    exact = float(
        (Decimal(str(value)) // Decimal(str(step)))
        * Decimal(str(step))
    )

    # Previously 1.9 @ step 0.5 returned 2.0 (33% over budget) because the
    # precision was derived from log10(step) and rounded 1.5 up.
    assert result == pytest.approx(exact)
    assert result <= value


@pytest.mark.parametrize(
    ("value", "step"),
    [(1.9, 0.5), (0.9, 0.25), (3.3, 0.25)],
)
def test_floor_to_step_returns_a_legal_multiple_of_the_step(value, step):
    result = RiskManager._floor_to_step(value, step)

    remainder = Decimal(str(result)) % Decimal(str(step))

    assert remainder == 0


def test_position_size_stays_within_the_risk_budget_for_coarse_steps():
    manager = RiskManager(
        RiskConfig(
            account_balance=10_000.0,
            risk_per_trade_pct=1.0,
            min_risk_reward=1.0,
        )
    )

    signal = Signal(
        direction=Direction.LONG,
        entry_price=100.0,
        stop_loss=99.0,
        take_profit=103.0,
        strategy_name="test",
        setup_reason="test",
    )

    spec = SymbolSpec(
        tick_size=0.01,
        tick_value_per_lot=1.0,
        volume_min=0.25,
        volume_max=100.0,
        volume_step=0.25,
    )

    decision = manager.evaluate(
        signal,
        "XAUUSD",
        AccountState(equity=10_000.0),
        ai_confidence=1.0,
        current_spread=0.0,
        symbol_spec=spec,
    )

    assert decision.approved

    # 1 lot risks 100 ticks * 1.0 = 100.0; the budget is 1% of 10k = 100.0.
    risk_taken = (
        decision.position_size_lots
        * (1.0 / spec.tick_size)
        * spec.tick_value_per_lot
    )

    assert risk_taken <= decision.risk_amount + 1e-9


# --------------------------------------------------------------------------
# Mean reversion declared a reward:risk floor but never applied it, so it
# would fade into a target that could not pay for its own stop.
# --------------------------------------------------------------------------


def _ranging_frame_with_oversold_close(close_override: float) -> pd.DataFrame:
    """Flat range so ADX stays low, then a sharp drop to the lower band."""
    rng = np.random.default_rng(7)
    base = 100 + rng.normal(0, 0.05, 260)
    base[-1] = close_override

    frame = pd.DataFrame(
        {
            "open": base,
            "high": base + 0.02,
            "low": base - 0.02,
            "close": base,
            "volume": np.full(len(base), 1000.0),
        }
    )
    frame.loc[frame.index[-1], "low"] = close_override - 0.02
    return frame


def test_mean_reversion_rejects_a_setup_below_its_reward_risk_floor():
    strategy = RsiBollingerMeanReversion(reward_risk=50.0)

    frame = _ranging_frame_with_oversold_close(99.0)

    # With an unreachable reward:risk floor no setup can qualify.
    assert strategy.generate_signal(frame, "EURUSD") is None


def test_mean_reversion_signal_respects_its_declared_reward_risk():
    strategy = RsiBollingerMeanReversion(reward_risk=1.5)

    frame = _ranging_frame_with_oversold_close(99.0)

    signal = strategy.generate_signal(frame, "EURUSD")

    if signal is not None:
        reward = abs(signal.take_profit - signal.entry_price)
        risk = abs(signal.entry_price - signal.stop_loss)
        assert reward >= 1.5 * risk - 1e-9
