"""Controlled candidate-model training. Never promotes a model automatically."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import uuid

from ai_trading_engine.analysis.feature_engineering import FEATURE_SCHEMA_VERSION
from ai_trading_engine.ml.confidence_model import train_confidence_model
from ai_trading_engine.ml.strategy_selector import StrategySelector
from ai_trading_engine.ml.model_bundle import ModelBundle


@dataclass
class RetrainingPolicy:
    min_new_trades_since_last_train: int = 50
    min_days_since_last_train: int = 7
    min_total_trades_to_train_at_all: int = 100
    training_sources: tuple[str, ...] = ("backtest", "demo", "live")


class TrainingOrchestrator:
    def __init__(self, store, policy: RetrainingPolicy | None = None, artifact_dir: str = "model_artifacts"):
        self.store = store
        self.policy = policy or RetrainingPolicy()
        self.artifact_dir = Path(artifact_dir)

    def _eligible_training_data(self):
        all_trades = self.store.fetch_trades_df(source=None)
        if len(all_trades) == 0:
            return all_trades
        if "source" in all_trades:
            all_trades = all_trades[all_trades["source"].isin(self.policy.training_sources)]
        return all_trades.dropna(subset=["outcome_label"]).copy()

    def should_retrain(self) -> tuple[bool, str]:
        completed = self._eligible_training_data()
        total = len(completed)
        if total < self.policy.min_total_trades_to_train_at_all:
            return False, (
                f"only {total} completed trades — need "
                f"{self.policy.min_total_trades_to_train_at_all} minimum before training"
            )

        latest = self.store.get_latest_model_version_info()
        if latest:
            last_time = datetime.fromisoformat(latest["created_at"].replace("Z", "+00:00"))
            if last_time.tzinfo is None:
                last_time = last_time.replace(tzinfo=timezone.utc)
            days_elapsed = (datetime.now(timezone.utc) - last_time).days
            trained_count = int(latest.get("trained_on_n_trades") or 0)
            new_trades = max(0, total - trained_count)
            if new_trades < self.policy.min_new_trades_since_last_train:
                return False, f"only {new_trades} new trades since last training (need {self.policy.min_new_trades_since_last_train})"
            if days_elapsed < self.policy.min_days_since_last_train:
                return False, f"only {days_elapsed} days since last training (need {self.policy.min_days_since_last_train})"

        return True, "retraining criteria met"

    def run_training_cycle(self) -> dict:
        ok, reason = self.should_retrain()
        if not ok:
            return {"trained": False, "reason": reason}

        trades_df = self._eligible_training_data()
        version_id = f"model_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        confidence_model = train_confidence_model(trades_df, version_id=version_id)
        if confidence_model is None:
            return {"trained": False, "reason": "insufficient class balance or validation folds for training"}

        selector = StrategySelector()
        selector.fit(trades_df)
        bundle = ModelBundle(confidence_model=confidence_model, strategy_selector=selector)
        artifact_path = bundle.save(str(self.artifact_dir / f"{version_id}.joblib"))

        validation = {
            "cv_auc_mean": confidence_model.cv_auc_mean,
            "cv_auc_std": confidence_model.cv_auc_std,
            "cv_brier_mean": confidence_model.cv_brier_mean,
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
        }
        self.store.register_model_version(
            version_id=version_id,
            trained_on_n_trades=confidence_model.n_training_trades,
            validation_report=validation,
            notes="candidate model — not promoted",
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            artifact_path=artifact_path,
            status="candidate",
        )

        return {
            "trained": True,
            "version_id": version_id,
            "confidence_model": confidence_model,
            "strategy_selector": selector,
            "artifact_path": artifact_path,
            "validation": validation,
        }
