"""Strategies validated on their own SL/TP must reach execution on those levels.

Before this, build_candidate() handed every strategy to
build_precision_sl_tp_plan(), which rejects anything outside its
SUPPORTED_STRATEGIES set as UNSUPPORTED_STRATEGY - so gold_1,
gold_2_zero_reversal and carry_trade (the three with the strongest
backtest evidence) could never place a live trade.
"""

import inspect
import re
from types import SimpleNamespace

import pytest

from app.services.ai_strategy_schedule import STRATEGY_SCHEDULES
from app.services.precision_sl_tp import (
    SUPPORTED_STRATEGIES,
    build_strategy_own_plan,
    uses_precision_plan,
)
from scripts.ai_demo_learning_runner import (
    MIN_RISK_REWARD,
    STRATEGY_MIN_RISK_REWARD,
    build_candidate,
    execute_candidate,
    min_risk_reward_for,
)


@pytest.mark.parametrize("strategy", ["gold_1", "gold_2_zero_reversal", "carry_trade"])
def test_backtest_validated_strategies_bypass_the_precision_engine(strategy):
    assert strategy not in SUPPORTED_STRATEGIES
    assert not uses_precision_plan(strategy)


@pytest.mark.parametrize("strategy", sorted(SUPPORTED_STRATEGIES))
def test_precision_strategies_still_use_it(strategy):
    assert uses_precision_plan(strategy)


def test_own_plan_keeps_the_strategy_levels_verbatim():
    plan = build_strategy_own_plan(
        strategy="gold_2_zero_reversal",
        direction="short",
        entry=2400.0,
        stop_loss=2403.0,
        take_profit=2396.1,
    )
    assert plan.accepted
    assert plan.reason == "STRATEGY_OWN_PLAN_OK"
    assert plan.stop_loss == 2403.0
    assert plan.take_profit == 2396.1
    assert plan.risk_reward == pytest.approx(1.3)
    assert plan.invalidation == 2403.0
    assert plan.target_basis == "STRATEGY_VALIDATED_PLAN"


def test_own_plan_rejects_missing_levels():
    plan = build_strategy_own_plan(
        strategy="carry_trade", direction="long", entry=1.0,
        stop_loss=None, take_profit=1.02,
    )
    assert not plan.accepted
    assert plan.reason == "STRATEGY_PLAN_MISSING_LEVELS"


@pytest.mark.parametrize(
    ("direction", "stop", "target"),
    [
        ("long", 1.01, 1.02),   # stop above a long entry
        ("long", 0.99, 0.995),  # target below a long entry
        ("short", 0.99, 0.98),  # stop below a short entry
        ("short", 1.01, 1.005), # target above a short entry
    ],
)
def test_own_plan_rejects_wrong_geometry(direction, stop, target):
    plan = build_strategy_own_plan(
        strategy="carry_trade", direction=direction, entry=1.0,
        stop_loss=stop, take_profit=target,
    )
    assert not plan.accepted
    assert plan.reason == "STRATEGY_PLAN_INVALID_GEOMETRY"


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


def test_gold_1_now_reaches_a_candidate_on_its_own_levels():
    sink = []
    candidate = build_candidate(
        batch=_gold_batch(),
        analysis_data=_analysis(
            direction="short", entry=2400.2, stop_loss=2403.2, take_profit=2394.2,
        ),
        schedule=STRATEGY_SCHEDULES["gold_1"],
        max_risk_percent=0.25,
        evaluation_sink=sink,
    )
    assert candidate is not None
    assert candidate["stop_loss"] == 2403.2
    assert candidate["take_profit"] == 2394.2
    assert candidate["precision"]["reason"] == "STRATEGY_OWN_PLAN_OK"
    assert candidate["decision_explanation"]["reason_code"] == "STRATEGY_PLAN_OK"
    assert sink[-1]["outcome"] == "ACCEPTED"


def test_gold_2_scalp_target_clears_its_own_rr_floor():
    # 1.3:1 is the ratio gold_2 was validated at; the global 1.5 floor
    # would have silently rejected every one of its signals.
    assert STRATEGY_MIN_RISK_REWARD["gold_2_zero_reversal"] < 1.3 < MIN_RISK_REWARD
    sink = []
    candidate = build_candidate(
        batch=_gold_batch(),
        analysis_data=_analysis(
            direction="short", entry=2400.2, stop_loss=2403.2, take_profit=2396.3,
        ),
        schedule=STRATEGY_SCHEDULES["gold_2_zero_reversal"],
        max_risk_percent=0.25,
        evaluation_sink=sink,
    )
    assert candidate is not None
    assert candidate["risk_reward"] == pytest.approx(1.3)
    assert sink[-1]["outcome"] == "ACCEPTED"


def test_rr_floor_is_per_strategy_with_a_global_default():
    assert min_risk_reward_for("gold_2_zero_reversal") == 1.25
    assert min_risk_reward_for("gold_1") == MIN_RISK_REWARD
    assert min_risk_reward_for("carry_trade") == MIN_RISK_REWARD
    assert min_risk_reward_for(None) == MIN_RISK_REWARD


def test_order_time_recheck_uses_the_strategy_floor():
    # gold_2 cleared build_candidate at 1.25, then execute_candidate
    # rechecked the fresh quote against a flat MIN_RISK_REWARD (1.5) and
    # rejected every order. execute_candidate needs MT5 and the database to
    # run, so this guards the call site structurally.
    source = inspect.getsource(execute_candidate)
    assert "min_risk_reward_for(" in source
    assert not re.search(r"min_risk_reward=\(\s*MIN_RISK_REWARD\s*\)", source)


def test_global_rr_floor_still_applies_to_everything_else():
    sink = []
    candidate = build_candidate(
        batch=_gold_batch(),
        analysis_data=_analysis(
            direction="short", entry=2400.2, stop_loss=2403.2, take_profit=2396.3,
        ),
        schedule=STRATEGY_SCHEDULES["gold_1"],
        max_risk_percent=0.25,
        evaluation_sink=sink,
    )
    assert candidate is None
    assert sink[-1]["outcome"] == "RR_TOO_LOW"


@pytest.mark.parametrize("strategy", ["smc_hazam", "quick_scalp"])
def test_research_strategies_do_not_trade_on_their_own_levels(strategy):
    # Even with ALLOW_RESEARCH_DEMO_STRATEGIES=true (which waives the
    # governance gate), a research strategy must not trade on its own levels.
    sink = []
    candidate = build_candidate(
        batch=_gold_batch(),
        analysis_data=_analysis(
            direction="short", entry=2400.2, stop_loss=2403.2, take_profit=2394.2,
        ),
        schedule=STRATEGY_SCHEDULES[strategy],
        max_risk_percent=0.25,
        evaluation_sink=sink,
    )
    assert candidate is None
    assert sink[-1]["outcome"] == "NOT_VALIDATED"


def test_precision_strategies_are_untouched():
    sink = []
    candidate = build_candidate(
        batch=_gold_batch(),
        analysis_data=_analysis(
            direction="short", entry=2400.2, stop_loss=2403.2, take_profit=2394.2,
        ),
        schedule=STRATEGY_SCHEDULES["macd_momentum"],
        max_risk_percent=0.25,
        evaluation_sink=sink,
    )
    # Three candles are not enough for a structural plan - the precision
    # engine, not the strategy's own levels, still decides for macd.
    assert candidate is None
    assert sink[-1]["outcome"] == "PRECISION_PLAN"
    assert sink[-1]["reject_reason"] != "UNSUPPORTED_STRATEGY"
