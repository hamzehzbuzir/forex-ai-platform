from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from app.services.ai_model_training import build_learning_dataframe


def row(*, result: str, offset: int = 0):
    opened = datetime(2026, 8, 1, 8, 0, tzinfo=UTC) + timedelta(hours=offset)
    decision = SimpleNamespace(
        id=uuid4(),
        symbol="EURUSD",
        timeframe="M15",
        strategy="macd_momentum",
        direction="long",
        market_regime="trending",
        session="london",
        risk_reward=Decimal("2.0"),
        final_confidence=Decimal("0.72"),
        model_confidence=None,
        strategy_raw_score=Decimal("0.80"),
        spread_price=Decimal("0.0001"),
        model_version="cold_start",
        decision_at=opened,
        feature_snapshot={
            "indicators": {
                "adx": 28.0,
                "atr": 0.0012,
                "atr_percentile": 0.61,
            }
        },
    )
    sample = SimpleNamespace(
        result=result,
        net_profit=Decimal("8.5") if result == "WIN" else Decimal("-4.2"),
        closed_at=opened + timedelta(minutes=45),
    )
    return decision, sample


def test_learning_dataframe_uses_entry_snapshot_and_closed_result_label():
    frame = build_learning_dataframe([row(result="WIN"), row(result="LOSS", offset=1)])

    assert list(frame["outcome_label"]) == ["win", "loss"]
    assert list(frame["pnl"]) == [8.5, -4.2]
    assert frame.iloc[0]["adx"] == 28.0
    assert frame.iloc[0]["hour_of_day"] == 8
    assert "exit_price" not in frame.columns


def test_breakeven_is_not_mislabeled_as_a_loss():
    frame = build_learning_dataframe([row(result="BREAKEVEN")])
    assert frame.empty
