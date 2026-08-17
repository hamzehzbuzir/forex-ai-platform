"""Bridges the sync, duck-typed PromotionGate (ai_trading_engine.ml.promotion_gate)
to the app's real async Postgres schema.

Deliberately does NOT use ai_trading_engine.database.sqlalchemy_trade_store
.SQLAlchemyTradeStore: that store's Core `model_versions` table targets
the same "ai_model_versions" table name as the app's real, Alembic-migrated
AIModelVersion model but with an incompatible column set (a text
"validation_report_json" instead of the real JSON "validation_report", and
no "artifact_sha256" - which is NOT NULL on the real table). Pointing that
store at the app's actual database would either silently skip creating the
table (SQLAlchemy's create_all no-ops on existing tables) and then fail on
every insert/update referencing the wrong column, or - on a fresh database -
create a table shape Alembic's own migration would conflict with.

Instead, this module reads/writes the app's real tables directly:
  - trade evidence: ai_trade_decisions JOIN ai_learning_samples, scoped to
    demo/live via mt5_accounts.trading_mode
  - model version bookkeeping: the real AIModelVersion row

PromotionGate.evaluate() calls store methods synchronously and performs
writes as a side effect mid-call. Since the app's DB access is async-only
(no sync Postgres driver is installed), the split here is: fetch everything
PromotionGate needs to *read* with real async queries first, hand it a
lightweight sync shim that just returns that already-fetched data, let
PromotionGate run its (pure, in-memory) decision logic against the shim,
then apply whatever writes the shim recorded as actual async DB writes
afterward. PromotionGate itself never touches the database.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import TradingMode
from app.database.base import utc_now
from app.models.ai_model_version import AIModelVersion
from app.models.ai_trade_decision import AITradeDecision
from app.models.ai_learning_sample import AILearningSample
from app.models.mt5_account import MT5Account

from ai_trading_engine.backtest.metrics import PerformanceReport
from ai_trading_engine.backtest.walk_forward import WalkForwardReport
from ai_trading_engine.ml.promotion_gate import (
    PromotionCriteria,
    PromotionGate,
    PromotionResult,
)

_TRADE_COLUMNS = ["entry_time", "pnl", "outcome_label", "risk_reward"]


class ModelVersionRowMissingError(ValueError):
    """Raised when PromotionGate tries to write a model version row that the
    training pipeline was expected to have created first (with its
    artifact_path/artifact_sha256 already set)."""


@dataclass
class _PreloadedStore:
    """Synchronous PromotionGate.store shim. Reads return data fetched
    ahead of time; writes are recorded, not performed - see module docstring.
    """

    model_info: dict[str, Any] | None
    live_version: str | None
    demo_trades: pd.DataFrame
    production_trades: pd.DataFrame
    recorded_actions: list[tuple] = field(default_factory=list)

    def get_model_version_info(self, version_id: str) -> dict[str, Any] | None:
        if self.model_info and self.model_info["version_id"] == version_id:
            return self.model_info
        return None

    def get_live_model_version(self) -> str | None:
        return self.live_version

    def fetch_trades_df(
        self, source: str | None = None, model_version: str | None = None, **_ignored: Any
    ) -> pd.DataFrame:
        if source == "demo":
            return self.demo_trades
        if source == "live":
            return self.production_trades
        return pd.DataFrame(columns=_TRADE_COLUMNS)

    def register_model_version(self, **kwargs: Any) -> None:
        self.recorded_actions.append(("register", kwargs))

    def promote_model_version(self, version_id: str) -> None:
        self.recorded_actions.append(("promote", version_id))

    def reject_model_version(self, version_id: str, notes: str = "") -> None:
        self.recorded_actions.append(("reject", version_id, notes))


async def _fetch_model_info(db: AsyncSession, version_id: str) -> dict[str, Any] | None:
    model = await db.get(AIModelVersion, version_id)
    if model is None:
        return None
    return {
        "version_id": model.version_id,
        "trained_on_n_trades": model.trained_on_n_trades,
        "validation_report_json": json.dumps(model.validation_report or {}),
        "feature_schema_version": model.feature_schema_version,
        "artifact_path": model.artifact_path,
        "status": model.status,
    }


async def _fetch_live_model_version(db: AsyncSession) -> str | None:
    result = await db.execute(
        select(AIModelVersion.version_id).where(AIModelVersion.promoted.is_(True))
    )
    return result.scalars().first()


async def _fetch_trade_evidence(
    db: AsyncSession, *, mode: TradingMode, model_version: str | None
) -> pd.DataFrame:
    query = (
        select(
            AITradeDecision.decision_at.label("entry_time"),
            AILearningSample.net_profit.label("pnl"),
            AILearningSample.result.label("outcome_label"),
            AITradeDecision.risk_reward.label("risk_reward"),
        )
        .join(AILearningSample, AILearningSample.decision_id == AITradeDecision.id)
        .join(MT5Account, MT5Account.id == AITradeDecision.account_id)
        .where(MT5Account.trading_mode == mode)
    )
    if model_version is not None:
        query = query.where(AITradeDecision.model_version == model_version)

    result = await db.execute(query)
    rows = result.all()
    return pd.DataFrame(rows, columns=_TRADE_COLUMNS)


async def _upsert_model_version(db: AsyncSession, **kwargs: Any) -> None:
    version_id = kwargs["version_id"]
    model = await db.get(AIModelVersion, version_id)
    if model is None:
        raise ModelVersionRowMissingError(
            f"register_model_version was called for {version_id!r} but no AIModelVersion "
            "row exists. The training pipeline must create it (with artifact_path and "
            "artifact_sha256 already set) before a promotion evaluation can run."
        )
    model.trained_on_n_trades = kwargs.get("trained_on_n_trades", model.trained_on_n_trades)
    model.validation_report = kwargs.get("validation_report", model.validation_report)
    model.notes = kwargs.get("notes", model.notes)
    if kwargs.get("feature_schema_version"):
        model.feature_schema_version = kwargs["feature_schema_version"]
    if kwargs.get("artifact_path"):
        model.artifact_path = kwargs["artifact_path"]
    if kwargs.get("status"):
        model.status = kwargs["status"]


async def _promote(db: AsyncSession, version_id: str) -> None:
    await db.execute(
        update(AIModelVersion)
        .where(AIModelVersion.promoted.is_(True), AIModelVersion.version_id != version_id)
        .values(promoted=False, status="retired")
    )
    result = await db.execute(
        update(AIModelVersion)
        .where(AIModelVersion.version_id == version_id)
        .values(promoted=True, status="production", promoted_at=utc_now())
    )
    if result.rowcount == 0:
        raise ModelVersionRowMissingError(
            f"promote_model_version: no AIModelVersion row for {version_id!r}"
        )


async def _reject(db: AsyncSession, version_id: str, notes: str) -> None:
    await db.execute(
        update(AIModelVersion)
        .where(AIModelVersion.version_id == version_id)
        .values(status="rejected", promoted=False, notes=notes)
    )


async def _apply_recorded_actions(db: AsyncSession, actions: list[tuple]) -> None:
    for action in actions:
        kind = action[0]
        if kind == "register":
            await _upsert_model_version(db, **action[1])
        elif kind == "promote":
            await _promote(db, action[1])
        elif kind == "reject":
            await _reject(db, action[1], action[2])


async def evaluate_candidate_for_promotion(
    db: AsyncSession,
    *,
    candidate_version_id: str,
    backtest_report: PerformanceReport,
    walk_forward_reports: list[WalkForwardReport],
    criteria: PromotionCriteria | None = None,
) -> PromotionResult:
    """Run the full candidate-vs-production promotion gate against real
    trade evidence, then persist whatever the gate decided (register/
    promote/reject) for real. Does not train or backtest anything itself -
    the caller supplies backtest_report/walk_forward_reports from an
    already-run BacktestEngine/walk_forward_validate pass.
    """
    model_info = await _fetch_model_info(db, candidate_version_id)
    live_version = await _fetch_live_model_version(db)
    demo_trades = await _fetch_trade_evidence(
        db, mode=TradingMode.DEMO, model_version=candidate_version_id
    )
    production_trades = (
        await _fetch_trade_evidence(db, mode=TradingMode.LIVE, model_version=live_version)
        if live_version is not None
        else pd.DataFrame(columns=_TRADE_COLUMNS)
    )

    shim = _PreloadedStore(
        model_info=model_info,
        live_version=live_version,
        demo_trades=demo_trades,
        production_trades=production_trades,
    )
    gate = PromotionGate(shim, criteria)
    result = gate.evaluate(candidate_version_id, backtest_report, walk_forward_reports)

    await _apply_recorded_actions(db, shim.recorded_actions)
    return result
