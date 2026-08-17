from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from ai_trading_engine.backtest.metrics import PerformanceReport
from ai_trading_engine.backtest.walk_forward import WalkForwardReport, WindowResult

from app.core.enums import TradingMode
from app.database.session import AsyncSessionLocal, create_tables
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_model_version import AIModelVersion
from app.models.ai_trade_decision import AITradeDecision
from app.models.mt5_account import MT5Account
from app.models.user import User
from app.services.promotion_service import (
    ModelVersionRowMissingError,
    _upsert_model_version,
    evaluate_candidate_for_promotion,
)


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


def _passing_report(n_trades: int = 150) -> PerformanceReport:
    return PerformanceReport(
        n_trades=n_trades, win_rate=0.55, profit_factor=1.8, avg_win=50.0, avg_loss=-30.0,
        expectancy=10.0, max_drawdown_pct=8.0, sharpe_ratio=1.2, sortino_ratio=1.5,
        calmar_ratio=2.0, avg_risk_reward=1.8, total_return_pct=25.0, consistency_score=0.8,
    )


def _passing_walk_forward(strategy_name: str = "trend", symbol: str = "EURUSD") -> WalkForwardReport:
    ts = pd.Timestamp("2026-01-01", tz="UTC")
    windows = [
        WindowResult(
            window_index=i, train_start=ts, train_end=ts, test_start=ts, test_end=ts,
            in_sample=_passing_report(), out_of_sample=_passing_report(),
        )
        for i in range(6)
    ]
    return WalkForwardReport(strategy_name=strategy_name, symbol=symbol, windows=windows, passed=True, reasons=[])


async def _make_user(db) -> User:
    user = User(
        full_name="Promotion Test User",
        email=f"promo-{uuid.uuid4()}@example.com",
        password_hash="not-a-real-hash",
    )
    db.add(user)
    await db.flush()
    return user


async def _make_account(db, user: User, *, mode: TradingMode) -> MT5Account:
    account = MT5Account(
        user_id=user.id,
        account_name="Test Account",
        broker_name="Test Broker",
        server_name="Test-Server",
        encrypted_account_number="encrypted-blob",
        account_fingerprint=f"fp-{uuid.uuid4()}",
        trading_mode=mode,
    )
    db.add(account)
    await db.flush()
    return account


async def _make_model_version(
    db, *, version_id: str, cv_auc: float = 0.6, cv_brier: float = 0.2
) -> AIModelVersion:
    model = AIModelVersion(
        version_id=version_id,
        status="candidate",
        promoted=False,
        trained_on_n_trades=150,
        feature_schema_version="v2",
        validation_report={"cv_auc_mean": cv_auc, "cv_brier_mean": cv_brier},
        artifact_path="/tmp/model.bin",
        artifact_sha256="a" * 64,
    )
    db.add(model)
    await db.flush()
    return model


async def _seed_trades(
    db, *, user: User, account: MT5Account, model_version: str, n_wins: int, n_losses: int, days_span: int
) -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    total = n_wins + n_losses
    for i in range(total):
        is_win = i < n_wins
        decision = AITradeDecision(
            user_id=user.id,
            account_id=account.id,
            symbol="EURUSD",
            timeframe="H1",
            strategy="trend_following",
            direction="long",
            model_version=model_version,
            risk_reward=2.0,
            decision_at=start + timedelta(hours=i, days=(i * days_span) // max(total, 1)),
        )
        db.add(decision)
        await db.flush()
        db.add(
            AILearningSample(
                decision_id=decision.id,
                user_id=user.id,
                account_id=account.id,
                result="WIN" if is_win else "LOSS",
                net_profit=50.0 if is_win else -20.0,
                closed_at=decision.decision_at + timedelta(minutes=30),
            )
        )
    await db.flush()


async def test_candidate_with_strong_evidence_and_no_live_model_is_promoted():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        account = await _make_account(db, user, mode=TradingMode.DEMO)
        await _make_model_version(db, version_id="candidate-v1")
        await _seed_trades(
            db, user=user, account=account, model_version="candidate-v1",
            n_wins=25, n_losses=15, days_span=20,
        )
        await db.commit()

        result = await evaluate_candidate_for_promotion(
            db,
            candidate_version_id="candidate-v1",
            backtest_report=_passing_report(),
            walk_forward_reports=[_passing_walk_forward()],
        )
        await db.commit()

        assert result.approved is True, result.reasons
        assert result.stage_results["demo_trading"] is True
        assert result.stage_results["beats_production"] is True

    async with AsyncSessionLocal() as verify_db:
        promoted = await verify_db.get(AIModelVersion, "candidate-v1")
        assert promoted.promoted is True
        assert promoted.status == "production"


async def test_candidate_with_too_few_demo_trades_is_rejected_and_not_promoted():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        account = await _make_account(db, user, mode=TradingMode.DEMO)
        await _make_model_version(db, version_id="candidate-thin")
        await _seed_trades(
            db, user=user, account=account, model_version="candidate-thin",
            n_wins=5, n_losses=3, days_span=20,
        )
        await db.commit()

        result = await evaluate_candidate_for_promotion(
            db,
            candidate_version_id="candidate-thin",
            backtest_report=_passing_report(),
            walk_forward_reports=[_passing_walk_forward()],
        )
        await db.commit()

        assert result.approved is False
        assert result.stage_results["demo_trading"] is False

    async with AsyncSessionLocal() as verify_db:
        rejected = await verify_db.get(AIModelVersion, "candidate-thin")
        assert rejected.promoted is False
        assert rejected.status == "rejected"


async def test_live_accounts_trades_are_never_counted_as_demo_evidence():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        demo_account = await _make_account(db, user, mode=TradingMode.DEMO)
        live_account = await _make_account(db, user, mode=TradingMode.LIVE)
        await _make_model_version(db, version_id="candidate-isolation")
        # Plenty of "trades" on a LIVE account for this model_version - must
        # not leak into the candidate's demo evidence.
        await _seed_trades(
            db, user=user, account=live_account, model_version="candidate-isolation",
            n_wins=25, n_losses=15, days_span=20,
        )
        # Only a handful on the demo account - not enough to pass the gate.
        await _seed_trades(
            db, user=user, account=demo_account, model_version="candidate-isolation",
            n_wins=3, n_losses=2, days_span=20,
        )
        await db.commit()

        result = await evaluate_candidate_for_promotion(
            db,
            candidate_version_id="candidate-isolation",
            backtest_report=_passing_report(),
            walk_forward_reports=[_passing_walk_forward()],
        )
        await db.commit()

        assert result.approved is False
        assert result.stage_results["demo_trading"] is False


async def test_weak_backtest_blocks_promotion_even_with_strong_demo_evidence():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        account = await _make_account(db, user, mode=TradingMode.DEMO)
        await _make_model_version(db, version_id="candidate-weak-backtest")
        await _seed_trades(
            db, user=user, account=account, model_version="candidate-weak-backtest",
            n_wins=25, n_losses=15, days_span=20,
        )
        await db.commit()

        weak_backtest = PerformanceReport(
            n_trades=150, win_rate=0.55, profit_factor=1.8, avg_win=50.0, avg_loss=-30.0,
            expectancy=10.0, max_drawdown_pct=45.0, sharpe_ratio=1.2, sortino_ratio=1.5,
            calmar_ratio=2.0, avg_risk_reward=1.8, total_return_pct=25.0, consistency_score=0.8,
        )  # max_drawdown_pct=45% breaches the 20% ceiling

        result = await evaluate_candidate_for_promotion(
            db,
            candidate_version_id="candidate-weak-backtest",
            backtest_report=weak_backtest,
            walk_forward_reports=[_passing_walk_forward()],
        )
        await db.commit()

        assert result.approved is False
        assert result.stage_results["backtest"] is False


async def test_upsert_model_version_raises_when_row_is_missing():
    async with AsyncSessionLocal() as db:
        with pytest.raises(ModelVersionRowMissingError):
            await _upsert_model_version(db, version_id="does-not-exist", status="production")


async def test_unregistered_candidate_fails_ml_validation_and_is_not_registered():
    async with AsyncSessionLocal() as db:
        user = await _make_user(db)
        account = await _make_account(db, user, mode=TradingMode.DEMO)
        await _seed_trades(
            db, user=user, account=account, model_version="never-registered",
            n_wins=25, n_losses=15, days_span=20,
        )
        await db.commit()

        result = await evaluate_candidate_for_promotion(
            db,
            candidate_version_id="never-registered",
            backtest_report=_passing_report(),
            walk_forward_reports=[_passing_walk_forward()],
        )
        await db.commit()

        assert result.approved is False
        assert result.stage_results["ml_validation"] is False
