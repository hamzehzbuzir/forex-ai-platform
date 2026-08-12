"""PostgreSQL/SQLAlchemy trade store for FastAPI integration.

Uses the same method names as `database.trade_store.TradeStore`, so the ML
trainer and promotion gate can work with either backend by duck typing.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from typing import Optional

import pandas as pd
from sqlalchemy import (
    create_engine, MetaData, Table, Column, Integer, Float, Text, Index,
    select, update, insert, and_, desc,
)
from sqlalchemy.engine import Engine

from ai_trading_engine.database.trade_store import TradeRecord


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


metadata = MetaData()

trades = Table(
    "ai_trades", metadata,
    Column("trade_id", Integer, primary_key=True, autoincrement=True),
    Column("source", Text, nullable=False),
    Column("user_id", Text), Column("account_id", Text),
    Column("model_version", Text), Column("strategy_version", Text), Column("run_id", Text),
    Column("timeframe", Text), Column("broker_server", Text),
    Column("symbol", Text, nullable=False), Column("strategy", Text, nullable=False),
    Column("direction", Text, nullable=False), Column("entry_time", Text, nullable=False), Column("exit_time", Text),
    Column("entry_price", Float, nullable=False), Column("stop_loss", Float, nullable=False),
    Column("take_profit", Float, nullable=False), Column("exit_price", Float), Column("lots", Float),
    Column("pnl", Float), Column("risk_reward", Float), Column("ai_confidence", Float),
    Column("exit_reason", Text), Column("setup_reason", Text), Column("market_regime", Text),
    Column("trend_direction", Text), Column("adx", Float), Column("atr", Float),
    Column("atr_percentile", Float), Column("session", Text), Column("day_of_week", Text),
    Column("hour_of_day", Integer), Column("spread", Float),
    Column("indicators_json", Text), Column("market_structure_json", Text),
    Column("outcome_label", Text), Column("post_trade_analysis_json", Text), Column("created_at", Text, nullable=False),
)
Index("ix_ai_trades_source", trades.c.source)
Index("ix_ai_trades_model_version", trades.c.model_version)
Index("ix_ai_trades_user_account", trades.c.user_id, trades.c.account_id)
Index("ix_ai_trades_symbol_strategy", trades.c.symbol, trades.c.strategy)

model_versions = Table(
    "ai_model_versions", metadata,
    Column("version_id", Text, primary_key=True),
    Column("created_at", Text, nullable=False),
    Column("trained_on_n_trades", Integer),
    Column("validation_report_json", Text),
    Column("feature_schema_version", Text),
    Column("artifact_path", Text),
    Column("status", Text, default="candidate"),
    Column("promoted", Integer, default=0),
    Column("promoted_at", Text),
    Column("notes", Text),
)


class SQLAlchemyTradeStore:
    def __init__(self, database_url: str | None = None, engine: Engine | None = None, create_tables: bool = True):
        if engine is None and not database_url:
            raise ValueError("Provide either database_url or an existing SQLAlchemy Engine")
        self.engine = engine or create_engine(database_url, future=True, pool_pre_ping=True)
        if create_tables:
            metadata.create_all(self.engine)

    def insert_trade(self, record: TradeRecord) -> int:
        payload = {
            "source": record.source, "user_id": record.user_id, "account_id": record.account_id,
            "model_version": record.model_version, "strategy_version": record.strategy_version,
            "run_id": record.run_id, "timeframe": record.timeframe, "broker_server": record.broker_server,
            "symbol": record.symbol, "strategy": record.strategy, "direction": record.direction,
            "entry_time": record.entry_time, "exit_time": record.exit_time, "entry_price": record.entry_price,
            "stop_loss": record.stop_loss, "take_profit": record.take_profit, "exit_price": record.exit_price,
            "lots": record.lots, "pnl": record.pnl, "risk_reward": record.risk_reward,
            "ai_confidence": record.ai_confidence, "exit_reason": record.exit_reason,
            "setup_reason": record.setup_reason, "market_regime": record.market_regime,
            "trend_direction": record.trend_direction, "adx": record.adx, "atr": record.atr,
            "atr_percentile": record.atr_percentile, "session": record.session,
            "day_of_week": record.day_of_week, "hour_of_day": record.hour_of_day, "spread": record.spread,
            "indicators_json": json.dumps(record.indicators),
            "market_structure_json": json.dumps(record.market_structure),
            "outcome_label": record.outcome_label,
            "post_trade_analysis_json": json.dumps(record.post_trade_analysis) if record.post_trade_analysis else None,
            "created_at": _utcnow(),
        }
        with self.engine.begin() as conn:
            result = conn.execute(insert(trades).values(**payload))
            try:
                return int(result.inserted_primary_key[0])
            except Exception:
                # PostgreSQL normally returns the inserted key; this is a safe fallback.
                row = conn.execute(select(trades.c.trade_id).order_by(desc(trades.c.trade_id)).limit(1)).first()
                return int(row[0])

    def update_post_trade_analysis(self, trade_id: int, analysis: dict, outcome_label: str):
        with self.engine.begin() as conn:
            conn.execute(update(trades).where(trades.c.trade_id == trade_id).values(
                post_trade_analysis_json=json.dumps(analysis), outcome_label=outcome_label
            ))

    def close_trade(self, trade_id: int, exit_time: str, exit_price: float, pnl: float, exit_reason: str):
        outcome = "win" if pnl > 0 else ("loss" if pnl < 0 else "breakeven")
        with self.engine.begin() as conn:
            conn.execute(update(trades).where(trades.c.trade_id == trade_id).values(
                exit_time=exit_time, exit_price=exit_price, pnl=pnl, exit_reason=exit_reason, outcome_label=outcome
            ))

    def fetch_trades_df(
        self, source: Optional[str] = None, strategy: Optional[str] = None, since: Optional[str] = None,
        model_version: Optional[str] = None, user_id: Optional[str] = None,
        account_id: Optional[str] = None, run_id: Optional[str] = None,
    ):
        stmt = select(trades)
        clauses = []
        mapping = {
            "source": source, "strategy": strategy, "model_version": model_version,
            "user_id": user_id, "account_id": account_id, "run_id": run_id,
        }
        for name, value in mapping.items():
            if value is not None:
                clauses.append(getattr(trades.c, name) == value)
        if since is not None:
            clauses.append(trades.c.entry_time >= since)
        if clauses:
            stmt = stmt.where(and_(*clauses))
        stmt = stmt.order_by(trades.c.entry_time.asc(), trades.c.trade_id.asc())
        with self.engine.connect() as conn:
            return pd.read_sql(stmt, conn)

    def register_model_version(
        self, version_id: str, trained_on_n_trades: int, validation_report: dict, notes: str = "",
        feature_schema_version: str | None = None, artifact_path: str | None = None, status: str = "candidate",
    ):
        with self.engine.begin() as conn:
            existing = conn.execute(select(model_versions).where(model_versions.c.version_id == version_id)).mappings().first()
            payload = {
                "version_id": version_id,
                "created_at": existing["created_at"] if existing else _utcnow(),
                "trained_on_n_trades": trained_on_n_trades,
                "validation_report_json": json.dumps(validation_report),
                "feature_schema_version": feature_schema_version,
                "artifact_path": artifact_path,
                "status": status,
                "promoted": int(existing["promoted"]) if existing else 0,
                "promoted_at": existing["promoted_at"] if existing else None,
                "notes": notes,
            }
            if existing:
                conn.execute(update(model_versions).where(model_versions.c.version_id == version_id).values(**payload))
            else:
                conn.execute(insert(model_versions).values(**payload))

    def promote_model_version(self, version_id: str):
        with self.engine.begin() as conn:
            conn.execute(update(model_versions).where(model_versions.c.promoted == 1).values(promoted=0))
            conn.execute(update(model_versions).where(and_(
                model_versions.c.status == "production", model_versions.c.version_id != version_id
            )).values(status="retired"))
            conn.execute(update(model_versions).where(model_versions.c.version_id == version_id).values(
                promoted=1, status="production", promoted_at=_utcnow()
            ))

    def reject_model_version(self, version_id: str, notes: str = ""):
        with self.engine.begin() as conn:
            conn.execute(update(model_versions).where(model_versions.c.version_id == version_id).values(
                status="rejected", promoted=0, notes=notes
            ))

    def get_live_model_version(self) -> Optional[str]:
        with self.engine.connect() as conn:
            row = conn.execute(select(model_versions.c.version_id).where(model_versions.c.promoted == 1).limit(1)).first()
            return row[0] if row else None

    def get_model_version_info(self, version_id: str) -> Optional[dict]:
        with self.engine.connect() as conn:
            row = conn.execute(select(model_versions).where(model_versions.c.version_id == version_id)).mappings().first()
            return dict(row) if row else None

    def get_latest_model_version_info(self) -> Optional[dict]:
        with self.engine.connect() as conn:
            row = conn.execute(select(model_versions).order_by(desc(model_versions.c.created_at)).limit(1)).mappings().first()
            return dict(row) if row else None
