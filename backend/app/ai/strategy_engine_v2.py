from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.ai.feature_engine_v2 import MarketFeaturesV2
from app.ai.symbol_profiles import InstrumentProfile

MarketRegime = Literal[
    "TRENDING",
    "RANGE",
    "HIGH_VOLATILITY",
    "LOW_VOLATILITY",
    "TRANSITIONAL",
]


@dataclass(frozen=True, slots=True)
class StrategyScoresV2:
    trend: float
    momentum: float
    breakout: float
    pullback: float
    volatility_quality: float
    higher_timeframe: float
    combined: float
    directional_agreement: float


def _clip(value: float, minimum: float = -1.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def _direction(value: float, dead_zone: float = 0.0) -> float:
    if value > dead_zone:
        return 1.0
    if value < -dead_zone:
        return -1.0
    return 0.0


def classify_market_regime(
    features: MarketFeaturesV2,
    profile: InstrumentProfile,
) -> MarketRegime:
    if features.atr_percent >= profile.high_atr_percent:
        return "HIGH_VOLATILITY"
    if features.atr_percent <= profile.low_atr_percent:
        return "LOW_VOLATILITY"

    trending = (
        features.adx_14 >= 21.0
        and features.efficiency_ratio_20 >= 0.22
        and abs(features.trend_gap_percent) > 0.005
    )
    ranging = (
        features.adx_14 <= 17.5
        or features.efficiency_ratio_20 <= 0.14
    )

    if trending:
        return "TRENDING"
    if ranging:
        return "RANGE"
    return "TRANSITIONAL"


def _trend_score(features: MarketFeaturesV2) -> float:
    di_direction = _direction(features.plus_di_14 - features.minus_di_14, 1.5)
    score = (
        0.18 * _direction(features.close - features.sma_20)
        + 0.22 * _direction(features.sma_20 - features.sma_50)
        + 0.16 * _direction(features.ema_12 - features.ema_26)
        + 0.14 * _direction(features.sma_20_slope_percent, 0.002)
        + 0.12 * _direction(features.sma_50_slope_percent, 0.001)
        + 0.18 * di_direction
    )
    return _clip(score)


def _momentum_score(features: MarketFeaturesV2) -> float:
    rsi_centered = _clip((features.rsi_14 - 50.0) / 22.0)
    momentum = _clip(features.momentum_10_percent / max(features.atr_percent * 4.0, 0.10))

    # Penalize chasing severely stretched RSI values.
    if features.rsi_14 >= 78.0:
        rsi_centered -= 0.30
    elif features.rsi_14 <= 22.0:
        rsi_centered += 0.30

    return _clip(0.62 * rsi_centered + 0.38 * momentum)


def _breakout_score(features: MarketFeaturesV2) -> float:
    if features.close > features.recent_high_20:
        base = 0.80
    elif features.close < features.recent_low_20:
        base = -0.80
    else:
        base = features.range_position_20 * 0.42

    volume_confirmation = _clip((features.volume_ratio_20 - 1.0) / 0.75, -0.4, 0.4)
    candle_confirmation = _clip(features.bullish_body_ratio, -0.5, 0.5)
    return _clip(base + 0.12 * volume_confirmation + 0.08 * candle_confirmation)


def _pullback_score(features: MarketFeaturesV2, trend: float) -> float:
    if abs(trend) < 0.35 or features.atr_14 <= 0.0:
        return 0.0

    distance_to_ema = abs(features.close - features.ema_12) / features.atr_14
    near_dynamic_support = max(0.0, 1.0 - distance_to_ema / 1.25)

    if trend > 0.0:
        rsi_quality = max(0.0, 1.0 - abs(features.rsi_14 - 55.0) / 18.0)
        direction = 1.0
    else:
        rsi_quality = max(0.0, 1.0 - abs(features.rsi_14 - 45.0) / 18.0)
        direction = -1.0

    return _clip(direction * near_dynamic_support * rsi_quality)


def _volatility_quality(
    features: MarketFeaturesV2,
    profile: InstrumentProfile,
    regime: MarketRegime,
) -> float:
    if regime in {"HIGH_VOLATILITY", "LOW_VOLATILITY"}:
        return -1.0
    if regime == "TRENDING":
        return _clip((features.adx_14 - 18.0) / 22.0, 0.0, 1.0)
    if regime == "RANGE":
        return -0.55
    return 0.0


def score_strategy_v2(
    *,
    features: MarketFeaturesV2,
    profile: InstrumentProfile,
    regime: MarketRegime,
    higher_timeframe_score: float,
) -> StrategyScoresV2:
    trend = _trend_score(features)
    momentum = _momentum_score(features)
    breakout = _breakout_score(features)
    pullback = _pullback_score(features, trend)
    volatility_quality = _volatility_quality(features, profile, regime)

    combined = (
        0.46 * trend
        + 0.17 * momentum
        + 0.14 * breakout
        + 0.10 * pullback
        + 0.09 * higher_timeframe_score
        + 0.04 * volatility_quality * _direction(trend)
    )

    directional_components = [trend, momentum, breakout, pullback, higher_timeframe_score]
    combined_direction = _direction(combined, 0.05)
    non_neutral = [value for value in directional_components if abs(value) >= 0.10]
    agreements = sum(_direction(value) == combined_direction for value in non_neutral)
    directional_agreement = agreements / len(non_neutral) if non_neutral else 0.0

    return StrategyScoresV2(
        trend=round(_clip(trend), 4),
        momentum=round(_clip(momentum), 4),
        breakout=round(_clip(breakout), 4),
        pullback=round(_clip(pullback), 4),
        volatility_quality=round(_clip(volatility_quality), 4),
        higher_timeframe=round(_clip(higher_timeframe_score), 4),
        combined=round(_clip(combined), 4),
        directional_agreement=round(directional_agreement, 4),
    )
