"""carry_trade positions must run to their own stop-loss or take-profit.

The validated carry_trade backtest never moved a stop to break-even and
never closed early: every AUDJPY exit was the stop (99) or the target (59),
the median hold was about 4 days, and swap was a large part of the profit.
The live monitor used to hand every AI position to the generic trade
manager, which cut a profitable carry trade on the first M1 reversal. The
runner now tells the manager which positions hold to target.
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from app.services.ai_strategy_schedule import STRATEGY_SCHEDULES


@pytest.fixture
def runner():
    # The runner imports the Windows-only MetaTrader5 package.
    pytest.importorskip("MetaTrader5")
    from scripts import ai_demo_learning_runner

    return ai_demo_learning_runner


def test_only_carry_trade_holds_to_target(runner):
    assert runner.HOLD_TO_TARGET_STRATEGIES == {"carry_trade"}
    assert runner.holds_to_target("carry_trade") is True
    assert runner.holds_to_target(" Carry_Trade ") is True


@pytest.mark.parametrize(
    "strategy", ["gold_1", "gold_2_zero_reversal", "macd_momentum", "", None]
)
def test_other_or_unknown_strategies_keep_normal_management(runner, strategy):
    assert runner.holds_to_target(strategy) is False


# --------------------------------------------------------------------
# monitor_until_closed passes the flag to manage_demo_position.
# --------------------------------------------------------------------


class _Session:
    def __init__(self, decision):
        self._decision = decision

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        return self._decision


async def _first_manage_call(runner, monkeypatch, *, decision, strategy=None):
    calls: list[dict] = []

    async def fake_mt5_to_thread(func, **kwargs):
        assert func is runner.manage_demo_position
        calls.append(kwargs)
        # Stop the monitor after its first management poll.
        raise asyncio.CancelledError

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(runner, "AsyncSessionLocal", lambda: _Session(decision))
    monkeypatch.setattr(runner, "mt5_to_thread", fake_mt5_to_thread)
    monkeypatch.setattr(runner, "asyncio", SimpleNamespace(sleep=no_sleep))
    monkeypatch.setattr(runner, "load_trade_excursion_state", lambda **_: None)

    with pytest.raises(asyncio.CancelledError):
        await runner.monitor_until_closed(
            account_info={"account_id": uuid.uuid4(), "login": 1, "server": "Demo"},
            decision_id=uuid.uuid4(),
            position_ticket=123,
            strategy=strategy,
        )

    [call] = calls
    return call


async def test_monitor_holds_a_carry_position_to_target(runner, monkeypatch):
    call = await _first_manage_call(
        runner,
        monkeypatch,
        decision=SimpleNamespace(strategy="carry_trade", direction="long", stop_loss=99.0),
    )

    assert call["hold_to_target"] is True
    assert call["position_ticket"] == 123


async def test_monitor_still_manages_a_non_carry_position(runner, monkeypatch):
    call = await _first_manage_call(
        runner,
        monkeypatch,
        decision=SimpleNamespace(strategy="gold_1", direction="short", stop_loss=2403.0),
    )

    assert call["hold_to_target"] is False


async def test_monitor_without_any_known_strategy_keeps_normal_management(
    runner, monkeypatch
):
    call = await _first_manage_call(runner, monkeypatch, decision=None)

    assert call["hold_to_target"] is False


async def test_monitor_uses_the_callers_strategy_when_the_row_is_missing(
    runner, monkeypatch
):
    call = await _first_manage_call(
        runner, monkeypatch, decision=None, strategy="carry_trade"
    )

    assert call["hold_to_target"] is True


async def test_the_decision_row_outranks_the_callers_strategy(runner, monkeypatch):
    call = await _first_manage_call(
        runner,
        monkeypatch,
        decision=SimpleNamespace(strategy="gold_1", direction="short", stop_loss=2403.0),
        strategy="carry_trade",
    )

    assert call["hold_to_target"] is False


# --------------------------------------------------------------------
# The decision explanation says what will really happen to the levels.
# --------------------------------------------------------------------


def _audjpy_batch():
    candle = {"open": 100.0, "high": 100.1, "low": 99.9, "close": 100.0}
    return SimpleNamespace(
        symbol="AUDJPY",
        ask=100.02,
        bid=100.0,
        spread_price=0.02,
        spread_points=20,
        candles=[candle] * 3,
        context_candles={},
        equity=3000.0,
        balance=3000.0,
        tick_size=0.001,
        tick_value_per_lot=0.65,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
    )


def _gold_batch():
    candle = {"open": 2400.0, "high": 2401.0, "low": 2399.0, "close": 2400.2}
    return SimpleNamespace(
        symbol="XAUUSD",
        ask=2400.6,
        bid=2400.2,
        spread_price=0.4,
        spread_points=40,
        candles=[candle] * 3,
        context_candles={},
        equity=3000.0,
        balance=3000.0,
        tick_size=0.01,
        tick_value_per_lot=1.0,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
    )


def _analysis(*, direction, entry, stop_loss, take_profit):
    return {
        "signal_available": True,
        "direction": direction,
        "entry_price": entry,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "setup_reason": "test setup",
        "indicators": {},
    }


def test_carry_explanation_says_the_trade_is_held_to_its_levels(runner):
    sink: list[dict] = []
    candidate = runner.build_candidate(
        batch=_audjpy_batch(),
        analysis_data=_analysis(
            direction="long", entry=100.02, stop_loss=99.0, take_profit=102.06,
        ),
        schedule=STRATEGY_SCHEDULES["carry_trade"],
        max_risk_percent=0.25,
        evaluation_sink=sink,
    )

    assert candidate is not None, sink[-1] if sink else None
    explanation = candidate["decision_explanation"]
    assert explanation["reason_code"] == "STRATEGY_PLAN_OK"
    assert any("no break-even move and no early exit" in check for check in explanation["passed_checks"])
    assert "stays there until the trade closes" in explanation["sl_reason"]
    assert "until it reaches this target or its stop-loss" in explanation["tp_reason"]


def _approve_for_test(monkeypatch, name):
    # These tests cover own-plan mechanics, not approval: gold_1 and
    # gold_2_zero_reversal were retired 2026-11-07 (Gate A), so approve
    # them here only to reach the plan code.
    from app.services.subscription_entitlements import (
        STRATEGY_ENTITLEMENTS,
        StrategyEntitlement,
        SubscriptionPlan,
    )

    monkeypatch.setitem(
        STRATEGY_ENTITLEMENTS,
        name,
        StrategyEntitlement(SubscriptionPlan.STARTER, validation_status="APPROVED_FOR_DEMO"),
    )


def test_other_own_plan_explanations_mention_break_even_and_early_exit(runner, monkeypatch):
    _approve_for_test(monkeypatch, "gold_1")
    sink: list[dict] = []
    candidate = runner.build_candidate(
        batch=_gold_batch(),
        analysis_data=_analysis(
            direction="short", entry=2400.2, stop_loss=2403.2, take_profit=2394.2,
        ),
        schedule=STRATEGY_SCHEDULES["gold_1"],
        max_risk_percent=0.25,
        evaluation_sink=sink,
    )

    assert candidate is not None
    explanation = candidate["decision_explanation"]
    assert "break-even" in explanation["sl_reason"]
    assert "close the trade earlier" in explanation["tp_reason"]
    assert not any("no early exit" in check for check in explanation["passed_checks"])
