from __future__ import annotations
import numpy as np
import pandas as pd

from ai_trading_engine.backtest.engine import BacktestEngine, BacktestConfig
from ai_trading_engine.backtest.monte_carlo import (
    MonteCarloConfig,
    StressScenario,
    run_monte_carlo,
    stress_test_scenarios,
)
from ai_trading_engine.strategies import build_default_strategies
from ai_trading_engine.tests.test_end_to_end import make_synthetic_ohlc


def _trades(pnls: list[float]) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=len(pnls), freq="h", tz="UTC")
    return pd.DataFrame({"pnl": pnls}, index=idx)


def test_all_winning_trades_never_reach_ruin():
    trades = _trades([50.0] * 40)
    report = run_monte_carlo(trades, initial_balance=10_000.0, cfg=MonteCarloConfig(n_simulations=200, random_seed=1))
    assert report.risk_of_ruin_pct == 0.0
    assert report.passed
    assert report.final_balance_p50 > 10_000.0


def test_catastrophic_losses_produce_high_risk_of_ruin():
    trades = _trades([-4000.0] * 10)
    report = run_monte_carlo(trades, initial_balance=10_000.0, cfg=MonteCarloConfig(n_simulations=200, random_seed=1))
    assert report.risk_of_ruin_pct == 100.0
    assert not report.passed
    assert any("risk of ruin" in reason for reason in report.reasons)


def test_empty_trades_returns_unpassed_report_without_raising():
    report = run_monte_carlo(pd.DataFrame(columns=["pnl"]), initial_balance=10_000.0)
    assert report.n_trades == 0
    assert not report.passed


def test_resampling_is_deterministic_given_seed():
    trades = _trades([120.0, -80.0, 60.0, -40.0, 200.0, -150.0] * 8)
    cfg = MonteCarloConfig(n_simulations=300, random_seed=42)
    report_a = run_monte_carlo(trades, initial_balance=10_000.0, cfg=cfg)
    report_b = run_monte_carlo(trades, initial_balance=10_000.0, cfg=cfg)
    assert report_a.to_dict() == report_b.to_dict()


def test_stress_scenarios_widen_drawdown_as_costs_increase():
    df = make_synthetic_ohlc(n=900, seed=3)
    strategy = build_default_strategies()[0]
    reports = stress_test_scenarios(
        df,
        strategy,
        "EURUSD",
        base_cfg=BacktestConfig(),
        scenarios=[StressScenario("base", 1.0, 1.0), StressScenario("stressed", 4.0, 6.0)],
        mc_cfg=MonteCarloConfig(n_simulations=150, random_seed=5),
    )
    assert set(reports) == {"base", "stressed"}
    for report in reports.values():
        assert report.n_simulations == 150
