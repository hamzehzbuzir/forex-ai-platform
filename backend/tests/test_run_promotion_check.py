from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from ai_trading_engine.backtest.metrics import PerformanceReport
from ai_trading_engine.backtest.monte_carlo import MonteCarloReport
from ai_trading_engine.strategies import STRATEGY_REGISTRY

from app.core.enums import TradingMode
from app.database.session import AsyncSessionLocal, create_tables
from app.models.ai_model_version import AIModelVersion
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_trade_decision import AITradeDecision
from app.models.mt5_account import MT5Account
from app.models.user import User
from scripts.run_promotion_check import (
    build_strategy,
    run_backtest_pipeline,
    run_promotion_check,
)


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


def _synthetic_ohlc(n: int = 700, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n, freq="h", tz="UTC")
    returns = rng.normal(0.00002, 0.0006, n)
    close = 1.10 * np.exp(np.cumsum(returns))
    high = close * (1 + np.abs(rng.normal(0, 0.0004, n)))
    low = close * (1 - np.abs(rng.normal(0, 0.0004, n)))
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    df = pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": 100}, index=idx
    )
    df["high"] = df[["open", "close", "high"]].max(axis=1)
    df["low"] = df[["open", "close", "low"]].min(axis=1)
    return df


def _passing_monte_carlo(scenario: str = "test") -> MonteCarloReport:
    return MonteCarloReport(
        scenario=scenario, n_trades=100, n_simulations=500,
        max_drawdown_pct_p50=5.0, max_drawdown_pct_p95=12.0, max_drawdown_pct_p99=18.0,
        final_balance_p5=9500.0, final_balance_p50=11000.0, final_balance_p95=13000.0,
        risk_of_ruin_pct=0.0, passed=True, reasons=[],
    )


def _failing_monte_carlo(scenario: str = "test") -> MonteCarloReport:
    return MonteCarloReport(
        scenario=scenario, n_trades=100, n_simulations=500,
        max_drawdown_pct_p50=40.0, max_drawdown_pct_p95=70.0, max_drawdown_pct_p99=90.0,
        final_balance_p5=2000.0, final_balance_p50=8000.0, final_balance_p95=13000.0,
        risk_of_ruin_pct=45.0, passed=False, reasons=["risk of ruin too high"],
    )


def _passing_report(n_trades: int = 150) -> PerformanceReport:
    return PerformanceReport(
        n_trades=n_trades, win_rate=0.55, profit_factor=1.8, avg_win=50.0, avg_loss=-30.0,
        expectancy=10.0, max_drawdown_pct=8.0, sharpe_ratio=1.2, sortino_ratio=1.5,
        calmar_ratio=2.0, avg_risk_reward=1.8, total_return_pct=25.0, consistency_score=0.8,
    )


async def _make_user_account(db) -> tuple[User, MT5Account]:
    user = User(
        full_name="Promotion Check Test",
        email=f"promo-check-{uuid.uuid4()}@example.com",
        password_hash="not-a-real-hash",
    )
    db.add(user)
    await db.flush()

    account = MT5Account(
        user_id=user.id,
        account_name="Promo Check Account",
        broker_name="Test Broker",
        server_name="Test-Server",
        encrypted_account_number="fake-blob",
        account_fingerprint=f"promo-check-fp-{uuid.uuid4()}",
        trading_mode=TradingMode.DEMO,
    )
    db.add(account)
    await db.flush()
    return user, account


async def _seed_passing_demo_evidence(db, *, user: User, account: MT5Account, model_version: str) -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(40):
        is_win = i < 25
        decision = AITradeDecision(
            user_id=user.id, account_id=account.id, symbol="EURUSD", timeframe="H1",
            strategy="ema_trend_following", direction="long", model_version=model_version,
            risk_reward=2.0, decision_at=start + timedelta(hours=i, days=(i * 20) // 40),
        )
        db.add(decision)
        await db.flush()
        db.add(
            AILearningSample(
                decision_id=decision.id, user_id=user.id, account_id=account.id,
                result="WIN" if is_win else "LOSS", net_profit=50.0 if is_win else -20.0,
                closed_at=decision.decision_at + timedelta(minutes=30),
            )
        )
    await db.flush()


def test_build_strategy_returns_a_real_strategy_instance():
    strategy = build_strategy("ema_trend_following")
    assert strategy.name


def test_build_strategy_raises_for_an_unknown_name():
    with pytest.raises(ValueError, match="Unknown strategy"):
        build_strategy("not_a_real_strategy")


@pytest.mark.parametrize("strategy_name", sorted(STRATEGY_REGISTRY.keys()))
def test_run_backtest_pipeline_produces_valid_reports_for_every_strategy(strategy_name):
    df = _synthetic_ohlc()
    strategy = build_strategy(strategy_name)

    backtest_report, walk_forward_reports, monte_carlo_report = run_backtest_pipeline(
        df, strategy=strategy, symbol="EURUSD"
    )

    assert isinstance(backtest_report, PerformanceReport)
    assert len(walk_forward_reports) == 1
    assert isinstance(monte_carlo_report, MonteCarloReport)
    assert monte_carlo_report.scenario == f"EURUSD_{strategy.name}"


async def test_run_promotion_check_refuses_when_monte_carlo_fails():
    result = await run_promotion_check(
        candidate_version_id="does-not-matter",
        backtest_report=_passing_report(),
        walk_forward_reports=[],
        monte_carlo_report=_failing_monte_carlo(),
    )
    assert result is None


async def test_run_promotion_check_approves_a_strong_candidate_when_monte_carlo_passes():
    from ai_trading_engine.backtest.walk_forward import WalkForwardReport, WindowResult

    async with AsyncSessionLocal() as db:
        user, account = await _make_user_account(db)
        model = AIModelVersion(
            version_id="promo-check-v1", status="candidate", promoted=False,
            trained_on_n_trades=150, feature_schema_version="v2",
            validation_report={"cv_auc_mean": 0.6, "cv_brier_mean": 0.2},
            artifact_path="/tmp/model.bin", artifact_sha256="a" * 64,
        )
        db.add(model)
        await _seed_passing_demo_evidence(
            db, user=user, account=account, model_version="promo-check-v1"
        )
        await db.commit()

    ts = pd.Timestamp("2026-01-01", tz="UTC")
    windows = [
        WindowResult(
            window_index=i, train_start=ts, train_end=ts, test_start=ts, test_end=ts,
            in_sample=_passing_report(), out_of_sample=_passing_report(),
        )
        for i in range(6)
    ]
    walk_forward_reports = [
        WalkForwardReport(strategy_name="ema_trend_following", symbol="EURUSD", windows=windows, passed=True, reasons=[])
    ]

    result = await run_promotion_check(
        candidate_version_id="promo-check-v1",
        backtest_report=_passing_report(),
        walk_forward_reports=walk_forward_reports,
        monte_carlo_report=_passing_monte_carlo(),
    )

    assert result is not None
    assert result.approved is True

    async with AsyncSessionLocal() as verify_db:
        promoted = await verify_db.get(AIModelVersion, "promo-check-v1")
        assert promoted.promoted is True
