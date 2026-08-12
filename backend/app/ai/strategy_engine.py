from dataclasses import dataclass

from app.ai.feature_engine import MarketFeatures


@dataclass(frozen=True, slots=True)
class StrategyScores:
    trend: float
    momentum: float
    breakout: float
    combined: float


def _direction(value: float) -> float:
    if value > 0.0:
        return 1.0
    if value < 0.0:
        return -1.0
    return 0.0


def _clip(value: float, minimum: float = -1.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def score_strategies(features: MarketFeatures) -> StrategyScores:
    trend = (
        0.40 * _direction(features.close - features.sma_20)
        + 0.35 * _direction(features.sma_20 - features.sma_50)
        + 0.25 * _direction(features.ema_12 - features.ema_26)
    )

    rsi_signal = _clip((features.rsi_14 - 50.0) / 25.0)
    momentum_signal = _clip(features.momentum_10_percent / 1.5)
    momentum = 0.65 * rsi_signal + 0.35 * momentum_signal

    if features.close > features.recent_high_20:
        breakout = 1.0
    elif features.close < features.recent_low_20:
        breakout = -1.0
    else:
        breakout = features.range_position_20 * 0.60

    combined = 0.45 * trend + 0.35 * momentum + 0.20 * breakout

    return StrategyScores(
        trend=round(_clip(trend), 4),
        momentum=round(_clip(momentum), 4),
        breakout=round(_clip(breakout), 4),
        combined=round(_clip(combined), 4),
    )
