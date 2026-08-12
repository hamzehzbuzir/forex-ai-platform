from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_trading_engine.analysis.feature_engineering import FEATURE_SCHEMA_VERSION
from ai_trading_engine.ml.confidence_model import train_confidence_model
from ai_trading_engine.ml.model_bundle import ModelBundle
from ai_trading_engine.ml.strategy_selector import StrategySelector
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_model_version import AIModelVersion
from app.models.ai_trade_decision import AITradeDecision


@dataclass(frozen=True)
class CandidateTrainingPolicy:
    minimum_total_trades: int = 100
    minimum_new_trades: int = 50
    minimum_days_between_candidates: int = 7


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def build_learning_dataframe(
    rows: list[tuple[AITradeDecision, AILearningSample]],
) -> pd.DataFrame:
    """Build leakage-safe ML rows from durable runtime decisions/results.

    Feature columns come only from the pre-entry decision snapshot. The closed
    trade contributes only the label, PnL, and exit timestamp.
    """

    records: list[dict[str, Any]] = []

    for decision, sample in rows:
        normalized_result = str(sample.result).strip().upper()
        if normalized_result not in {"WIN", "LOSS"}:
            continue

        snapshot = decision.feature_snapshot or {}
        indicators = snapshot.get("indicators") or {}
        if not isinstance(indicators, dict):
            indicators = {}

        decision_at = _utc(decision.decision_at)
        confidence = (
            decision.final_confidence
            if decision.final_confidence is not None
            else decision.model_confidence
        )
        if confidence is None:
            confidence = decision.strategy_raw_score

        records.append(
            {
                "decision_id": str(decision.id),
                "source": "demo",
                "model_version": decision.model_version or "rule_based_cold_start",
                "symbol": decision.symbol,
                "timeframe": decision.timeframe,
                "strategy": decision.strategy,
                "direction": decision.direction,
                "market_regime": decision.market_regime or "unknown",
                "trend_direction": indicators.get("trend_direction", "unknown"),
                "session": decision.session or "unknown",
                "day_of_week": decision_at.strftime("%A"),
                "hour_of_day": decision_at.hour,
                "risk_reward": _number(decision.risk_reward),
                "ai_confidence": _number(confidence, 0.5),
                "adx": _number(indicators.get("adx")),
                "atr": _number(indicators.get("atr")),
                "atr_percentile": _number(indicators.get("atr_percentile")),
                "spread": _number(decision.spread_price),
                "indicators_json": json.dumps(indicators, default=str, sort_keys=True),
                "entry_time": decision_at.isoformat(),
                "exit_time": _utc(sample.closed_at).isoformat(),
                "pnl": _number(sample.net_profit),
                "outcome_label": normalized_result.lower(),
            }
        )

    return pd.DataFrame.from_records(records)


async def maybe_train_candidate(
    db: AsyncSession,
    *,
    policy: CandidateTrainingPolicy | None = None,
    artifact_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Train and register a candidate model; never promote it automatically."""

    active_policy = policy or CandidateTrainingPolicy()
    result = await db.execute(
        select(AITradeDecision, AILearningSample)
        .join(AILearningSample, AILearningSample.decision_id == AITradeDecision.id)
        .order_by(AILearningSample.closed_at.asc())
    )
    joined_rows = list(result.all())
    frame = build_learning_dataframe(joined_rows)
    total = len(frame)

    if total < active_policy.minimum_total_trades:
        return {
            "trained": False,
            "reason": (
                f"only {total} labeled WIN/LOSS trades; "
                f"need {active_policy.minimum_total_trades}"
            ),
        }

    latest_result = await db.execute(
        select(AIModelVersion).order_by(AIModelVersion.created_at.desc()).limit(1)
    )
    latest = latest_result.scalar_one_or_none()

    if latest is not None:
        new_trades = max(0, total - latest.trained_on_n_trades)
        if new_trades < active_policy.minimum_new_trades:
            return {
                "trained": False,
                "reason": (
                    f"only {new_trades} new labeled trades; "
                    f"need {active_policy.minimum_new_trades}"
                ),
            }

        elapsed_days = (_utc(datetime.now(UTC)) - _utc(latest.created_at)).days
        if elapsed_days < active_policy.minimum_days_between_candidates:
            return {
                "trained": False,
                "reason": (
                    f"only {elapsed_days} day(s) since the latest candidate; "
                    f"need {active_policy.minimum_days_between_candidates}"
                ),
            }

    version_id = (
        f"candidate_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}_"
        f"{uuid.uuid4().hex[:8]}"
    )
    backend_root = Path(__file__).resolve().parents[2]
    configured_dir = os.getenv("FOREXAI_MODEL_ARTIFACT_DIR", "").strip()
    target_dir = Path(artifact_dir or configured_dir or backend_root / "data" / "model_artifacts")
    artifact_path = target_dir / f"{version_id}.joblib"

    def train_and_save() -> tuple[ModelBundle, str]:
        confidence_model = train_confidence_model(
            frame,
            version_id=version_id,
            min_trades=active_policy.minimum_total_trades,
        )
        if confidence_model is None:
            raise ValueError("class balance or chronological validation folds are insufficient")

        selector = StrategySelector()
        selector.fit(frame)
        bundle = ModelBundle(
            confidence_model=confidence_model,
            strategy_selector=selector,
        )
        saved_path = bundle.save(str(artifact_path))
        digest = hashlib.sha256(Path(saved_path).read_bytes()).hexdigest()
        return bundle, digest

    try:
        bundle, artifact_sha256 = await asyncio.to_thread(train_and_save)
    except ValueError as exc:
        return {"trained": False, "reason": str(exc)}

    validation = {
        "cv_auc_mean": bundle.confidence_model.cv_auc_mean,
        "cv_auc_std": bundle.confidence_model.cv_auc_std,
        "cv_brier_mean": bundle.confidence_model.cv_brier_mean,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "promotion_state": "CANDIDATE_REQUIRES_OOS_WALK_FORWARD_AND_DEMO",
    }
    db.add(
        AIModelVersion(
            version_id=version_id,
            status="CANDIDATE",
            promoted=False,
            trained_on_n_trades=bundle.confidence_model.n_training_trades,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            validation_report=validation,
            artifact_path=str(artifact_path),
            artifact_sha256=artifact_sha256,
            notes="Candidate only; automatic promotion is prohibited.",
        )
    )

    for _, sample in joined_rows:
        if sample.learning_status == "COLLECTED":
            sample.learning_status = "TRAINED_CANDIDATE"

    await db.commit()

    return {
        "trained": True,
        "version_id": version_id,
        "trained_on_n_trades": bundle.confidence_model.n_training_trades,
        "validation": validation,
        "artifact_sha256": artifact_sha256,
        "promoted": False,
    }
