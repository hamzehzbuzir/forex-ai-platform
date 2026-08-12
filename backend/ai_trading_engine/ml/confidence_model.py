"""Trade-quality model with chronological validation and schema-safe inference."""
from __future__ import annotations
from dataclasses import dataclass
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import roc_auc_score, brier_score_loss

from ai_trading_engine.analysis.feature_engineering import (
    FEATURE_SCHEMA_VERSION, build_feature_matrix, align_features,
)


@dataclass
class TrainedConfidenceModel:
    model: GradientBoostingClassifier
    feature_columns: list[str]
    cv_auc_mean: float
    cv_auc_std: float
    cv_brier_mean: float
    n_training_trades: int
    version_id: str
    feature_schema_version: str = FEATURE_SCHEMA_VERSION

    def predict_confidence(self, feature_row: pd.DataFrame) -> float:
        aligned = align_features(feature_row, self.feature_columns)
        proba = self.model.predict_proba(aligned)[:, 1]
        return float(np.clip(proba[0], 0.0, 1.0))

    def save(self, path: str):
        joblib.dump(self, path)

    @staticmethod
    def load(path: str) -> "TrainedConfidenceModel":
        obj = joblib.load(path)
        if not isinstance(obj, TrainedConfidenceModel):
            raise TypeError("Artifact is not a TrainedConfidenceModel")
        return obj


def train_confidence_model(
    trades_df: pd.DataFrame,
    version_id: str,
    n_splits: int = 5,
    min_trades: int = 100,
    random_state: int = 42,
) -> TrainedConfidenceModel | None:
    X, y = build_feature_matrix(trades_df)
    if len(X) < min_trades or y.nunique() < 2:
        return None

    # TimeSeriesSplit needs at least n_splits + 1 observations. Reduce splits
    # safely for small-but-eligible datasets while keeping chronological order.
    effective_splits = min(n_splits, max(2, len(X) // 20))
    if effective_splits >= len(X):
        effective_splits = len(X) - 1
    if effective_splits < 2:
        return None

    tscv = TimeSeriesSplit(n_splits=effective_splits)
    aucs, briers = [], []
    for train_idx, val_idx in tscv.split(X):
        X_train, X_val = X.iloc[train_idx], X.iloc[val_idx]
        y_train, y_val = y.iloc[train_idx], y.iloc[val_idx]
        if y_train.nunique() < 2 or y_val.nunique() < 2:
            continue
        clf = GradientBoostingClassifier(
            n_estimators=150, max_depth=3, learning_rate=0.05,
            subsample=0.8, random_state=random_state,
        )
        clf.fit(X_train, y_train)
        preds = clf.predict_proba(X_val)[:, 1]
        aucs.append(roc_auc_score(y_val, preds))
        briers.append(brier_score_loss(y_val, preds))

    if not aucs:
        return None

    final_model = GradientBoostingClassifier(
        n_estimators=150, max_depth=3, learning_rate=0.05,
        subsample=0.8, random_state=random_state,
    )
    final_model.fit(X, y)

    return TrainedConfidenceModel(
        model=final_model,
        feature_columns=list(X.columns),
        cv_auc_mean=float(np.mean(aucs)),
        cv_auc_std=float(np.std(aucs)),
        cv_brier_mean=float(np.mean(briers)),
        n_training_trades=len(X),
        version_id=version_id,
    )
