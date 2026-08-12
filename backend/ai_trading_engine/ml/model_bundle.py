"""Persist/load the confidence model and strategy selector as one versioned artifact."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import joblib

from ai_trading_engine.ml.confidence_model import TrainedConfidenceModel
from ai_trading_engine.ml.strategy_selector import StrategySelector


@dataclass
class ModelBundle:
    confidence_model: TrainedConfidenceModel
    strategy_selector: StrategySelector

    @property
    def version_id(self) -> str:
        return self.confidence_model.version_id

    def save(self, path: str) -> str:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, p)
        return str(p)

    @staticmethod
    def load(path: str) -> "ModelBundle":
        obj = joblib.load(path)
        if not isinstance(obj, ModelBundle):
            raise TypeError("Artifact is not an AI Trading Engine ModelBundle")
        return obj
