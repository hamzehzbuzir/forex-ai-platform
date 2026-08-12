from __future__ import annotations
import json
import tempfile
from pathlib import Path
import numpy as np
import pandas as pd

from ai_trading_engine.analysis.feature_engineering import build_feature_matrix, build_live_feature_row, align_features
from ai_trading_engine.database.trade_store import TradeStore, TradeRecord
from ai_trading_engine.risk.risk_manager import RiskManager, RiskConfig, AccountState, SymbolSpec
from ai_trading_engine.strategies.base import Signal, Direction
from ai_trading_engine.indicators.technical import session_of


def _record(model_version="m1", source="demo", pnl=10.0):
    return TradeRecord(
        source=source, model_version=model_version, symbol="EURUSD", strategy="ema_trend_following",
        direction="long", entry_time="2026-01-01T08:00:00+00:00", entry_price=1.1,
        stop_loss=1.099, take_profit=1.102, risk_reward=2.0, ai_confidence=0.8,
        setup_reason="test", market_regime="trending", trend_direction="up", adx=30,
        atr=0.001, atr_percentile=0.6, session="london", day_of_week="Thursday",
        hour_of_day=8, spread=0.0001, indicators={"ema_fast": 1.1}, pnl=pnl,
        outcome_label="win" if pnl > 0 else "loss",
    )


def test_live_categorical_encoding_matches_training_schema():
    rows = []
    for i in range(4):
        r = vars(_record())
        r["indicators_json"] = json.dumps(r.pop("indicators"))
        r["outcome_label"] = "win" if i % 2 == 0 else "loss"
        rows.append(r)
    X, _ = build_feature_matrix(pd.DataFrame(rows))
    live = build_live_feature_row({
        "strategy": "ema_trend_following", "direction": "long", "market_regime": "trending",
        "trend_direction": "up", "session": "london", "day_of_week": "Thursday",
        "risk_reward": 2.0, "ai_confidence": 0.8, "adx": 30, "atr": 0.001,
        "atr_percentile": 0.6, "hour_of_day": 8, "spread": 0.0001,
        "indicators": {"ema_fast": 1.1},
    })
    aligned = align_features(live, list(X.columns))
    assert aligned["strategy_ema_trend_following"].iloc[0] == 1.0
    assert aligned["direction_long"].iloc[0] == 1.0
    assert aligned["session_london"].iloc[0] == 1.0


def test_trade_store_filters_candidate_model_version():
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "trade_store_test.db"

        store = TradeStore(str(db_path))
        store.insert_trade(_record("candidate_a"))
        store.insert_trade(_record("candidate_b"))

        a = store.fetch_trades_df(
            source="demo",
            model_version="candidate_a",
        )

        assert len(a) == 1
        assert a.iloc[0]["model_version"] == "candidate_a"


def test_symbol_spec_position_sizing_returns_lots():
    rm = RiskManager(RiskConfig(account_balance=10_000))
    sig = Signal(Direction.LONG, 1.1000, 1.0990, 1.1020, "test", "test", raw_score=0.8)
    spec = SymbolSpec(tick_size=0.00001, tick_value_per_lot=1.0, contract_size=100_000,
                      volume_min=0.01, volume_max=100, volume_step=0.01)
    result = rm.evaluate(sig, "EURUSD", AccountState(equity=10_000), 0.8, 0.00005, symbol_spec=spec)
    assert result.approved
    assert result.position_size_lots > 0
    assert result.position_size_units > 0


def test_dst_aware_session_function_accepts_utc():
    name = session_of(pd.Timestamp("2026-07-01T13:00:00Z"))
    assert name in {"london", "new_york", "london_ny_overlap", "tokyo", "sydney", "sydney_tokyo", "off_session"}
