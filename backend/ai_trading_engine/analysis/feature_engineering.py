"""Leakage-safe, versioned feature engineering for training and live inference."""
from __future__ import annotations

import json
from typing import Any
import pandas as pd

FEATURE_SCHEMA_VERSION = "features_v1_1"
CATEGORICAL_COLUMNS = [
    "strategy", "direction", "market_regime", "trend_direction", "session", "day_of_week"
]
NUMERIC_COLUMNS = [
    "risk_reward", "ai_confidence", "adx", "atr", "atr_percentile", "hour_of_day", "spread"
]


def _safe_json_load(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return {}
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}


def _numeric_indicator_frame(series: pd.Series) -> pd.DataFrame:
    raw = series.apply(_safe_json_load).apply(pd.Series)
    if raw.empty:
        return pd.DataFrame(index=series.index)
    raw = raw.add_prefix("ind_")
    # ML input must be numeric and deterministic. Non-numeric free-form metadata
    # stays in the trade journal but is intentionally excluded from this model.
    for col in raw.columns:
        raw[col] = pd.to_numeric(raw[col], errors="coerce")
    return raw


def build_features(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Apply the *same* transformation to historical and live rows.

    This fixes a critical class of live/training skew: categorical values are
    one-hot encoded in both paths before alignment to the model schema.
    """
    if raw_df is None or len(raw_df) == 0:
        return pd.DataFrame()

    df = raw_df.copy()
    for col in NUMERIC_COLUMNS:
        if col not in df:
            df[col] = 0.0
    for col in CATEGORICAL_COLUMNS:
        if col not in df:
            df[col] = "unknown"
    if "indicators_json" not in df:
        df["indicators_json"] = "{}"

    base = df[NUMERIC_COLUMNS].apply(pd.to_numeric, errors="coerce")
    cats = pd.get_dummies(
        df[CATEGORICAL_COLUMNS].fillna("unknown").astype(str),
        prefix=CATEGORICAL_COLUMNS,
        dtype=float,
    )
    indicators = _numeric_indicator_frame(df["indicators_json"])

    X = pd.concat(
        [base.reset_index(drop=True), cats.reset_index(drop=True), indicators.reset_index(drop=True)],
        axis=1,
    )
    X = X.fillna(0.0)
    return X.loc[:, ~X.columns.duplicated()]


def build_feature_matrix(trades_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Return (X, y), using only fields known at entry time."""
    if trades_df is None or len(trades_df) == 0 or "outcome_label" not in trades_df:
        return pd.DataFrame(), pd.Series(dtype=int)
    df = trades_df.dropna(subset=["outcome_label"]).copy()
    if len(df) == 0:
        return pd.DataFrame(), pd.Series(dtype=int)
    y = (df["outcome_label"] == "win").astype(int).reset_index(drop=True)
    return build_features(df), y


def build_live_feature_row(context: dict) -> pd.DataFrame:
    """Build one live row using the exact historical feature pipeline."""
    row = dict(context)
    row["indicators_json"] = json.dumps(row.pop("indicators", {}) or {})
    return build_features(pd.DataFrame([row]))


def align_features(X_new: pd.DataFrame, expected_columns: list[str]) -> pd.DataFrame:
    """Align new data to the trained schema; unknown columns are ignored."""
    X = X_new.copy()
    for col in expected_columns:
        if col not in X.columns:
            X[col] = 0.0
    return X.reindex(columns=expected_columns, fill_value=0.0)
