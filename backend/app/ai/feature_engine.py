from dataclasses import dataclass

from app.ai.indicators import (
    average_true_range,
    exponential_moving_average,
    relative_strength_index,
    simple_moving_average,
)
from app.schemas.ai_analysis import Candle


@dataclass(frozen=True, slots=True)
class MarketFeatures:
    close: float
    sma_20: float
    sma_50: float
    ema_12: float
    ema_26: float
    rsi_14: float
    atr_14: float
    atr_percent: float
    momentum_10_percent: float
    recent_high_20: float
    recent_low_20: float
    range_position_20: float
    trend_gap_percent: float
    ema_gap_percent: float


def _percentage_change(current: float, previous: float) -> float:
    if previous == 0.0:
        return 0.0
    return (current - previous) / previous * 100.0


def build_features(candles: list[Candle]) -> MarketFeatures:
    ordered = sorted(candles, key=lambda candle: candle.timestamp)

    if len(ordered) < 60:
        raise ValueError("At least 60 candles are required.")

    closes = [candle.close for candle in ordered]
    highs = [candle.high for candle in ordered]
    lows = [candle.low for candle in ordered]

    latest_close = closes[-1]
    sma_20 = simple_moving_average(closes, 20)
    sma_50 = simple_moving_average(closes, 50)
    ema_12 = exponential_moving_average(closes, 12)
    ema_26 = exponential_moving_average(closes, 26)
    rsi_14 = relative_strength_index(closes, 14)
    atr_14 = average_true_range(highs, lows, closes, 14)

    recent_high_20 = max(highs[-21:-1])
    recent_low_20 = min(lows[-21:-1])
    range_size = recent_high_20 - recent_low_20

    if range_size <= 0.0:
        range_position_20 = 0.0
    else:
        normalized_position = (latest_close - recent_low_20) / range_size
        range_position_20 = max(
            -1.0,
            min(1.0, normalized_position * 2.0 - 1.0),
        )

    return MarketFeatures(
        close=latest_close,
        sma_20=sma_20,
        sma_50=sma_50,
        ema_12=ema_12,
        ema_26=ema_26,
        rsi_14=rsi_14,
        atr_14=atr_14,
        atr_percent=(atr_14 / latest_close * 100.0 if latest_close else 0.0),
        momentum_10_percent=_percentage_change(latest_close, closes[-11]),
        recent_high_20=recent_high_20,
        recent_low_20=recent_low_20,
        range_position_20=range_position_20,
        trend_gap_percent=_percentage_change(sma_20, sma_50),
        ema_gap_percent=_percentage_change(ema_12, ema_26),
    )
