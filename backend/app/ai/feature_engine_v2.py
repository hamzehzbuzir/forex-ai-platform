from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from math import sqrt

from app.ai.indicators import (
    average_true_range,
    exponential_moving_average,
    relative_strength_index,
    simple_moving_average,
)
from app.schemas.ai_analysis import Candle


@dataclass(frozen=True, slots=True)
class MarketFeaturesV2:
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
    sma_20_slope_percent: float
    sma_50_slope_percent: float
    adx_14: float
    plus_di_14: float
    minus_di_14: float
    bollinger_width_percent: float
    efficiency_ratio_20: float
    volume_ratio_20: float
    bullish_body_ratio: float
    breakout_distance_percent: float


def _percentage_change(current: float, previous: float) -> float:
    if previous == 0.0:
        return 0.0
    return (current - previous) / previous * 100.0


def _population_std(values: list[float]) -> float:
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    return sqrt(sum((value - mean) ** 2 for value in values) / len(values))


def _directional_movement(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    period: int = 14,
) -> tuple[float, float, float]:
    if len(closes) < period * 2 + 1:
        return 0.0, 0.0, 0.0

    true_ranges: list[float] = []
    plus_dm: list[float] = []
    minus_dm: list[float] = []

    for index in range(1, len(closes)):
        up_move = highs[index] - highs[index - 1]
        down_move = lows[index - 1] - lows[index]
        plus_dm.append(up_move if up_move > down_move and up_move > 0.0 else 0.0)
        minus_dm.append(down_move if down_move > up_move and down_move > 0.0 else 0.0)
        true_ranges.append(
            max(
                highs[index] - lows[index],
                abs(highs[index] - closes[index - 1]),
                abs(lows[index] - closes[index - 1]),
            )
        )

    tr_smoothed = sum(true_ranges[:period])
    plus_smoothed = sum(plus_dm[:period])
    minus_smoothed = sum(minus_dm[:period])
    dx_values: list[float] = []
    latest_plus_di = 0.0
    latest_minus_di = 0.0

    for index in range(period, len(true_ranges)):
        tr_smoothed = tr_smoothed - (tr_smoothed / period) + true_ranges[index]
        plus_smoothed = plus_smoothed - (plus_smoothed / period) + plus_dm[index]
        minus_smoothed = minus_smoothed - (minus_smoothed / period) + minus_dm[index]

        if tr_smoothed <= 0.0:
            continue

        latest_plus_di = 100.0 * plus_smoothed / tr_smoothed
        latest_minus_di = 100.0 * minus_smoothed / tr_smoothed
        denominator = latest_plus_di + latest_minus_di
        dx = 0.0 if denominator <= 0.0 else 100.0 * abs(latest_plus_di - latest_minus_di) / denominator
        dx_values.append(dx)

    if not dx_values:
        return 0.0, latest_plus_di, latest_minus_di

    adx = sum(dx_values[-period:]) / min(period, len(dx_values))
    return adx, latest_plus_di, latest_minus_di


def _efficiency_ratio(closes: list[float], period: int = 20) -> float:
    if len(closes) < period + 1:
        return 0.0
    movement = abs(closes[-1] - closes[-period - 1])
    path = sum(
        abs(closes[index] - closes[index - 1])
        for index in range(len(closes) - period, len(closes))
    )
    return 0.0 if path <= 0.0 else min(1.0, movement / path)


def build_features_v2(candles: list[Candle]) -> MarketFeaturesV2:
    ordered = sorted(candles, key=lambda candle: candle.timestamp)
    if len(ordered) < 60:
        raise ValueError("At least 60 candles are required.")

    closes = [candle.close for candle in ordered]
    highs = [candle.high for candle in ordered]
    lows = [candle.low for candle in ordered]
    volumes = [candle.volume for candle in ordered]

    latest_close = closes[-1]
    sma_20 = simple_moving_average(closes, 20)
    sma_50 = simple_moving_average(closes, 50)
    ema_12 = exponential_moving_average(closes, 12)
    ema_26 = exponential_moving_average(closes, 26)
    rsi_14 = relative_strength_index(closes, 14)
    atr_14 = average_true_range(highs, lows, closes, 14)

    sma_20_previous = sum(closes[-25:-5]) / 20
    sma_50_previous = sum(closes[-55:-5]) / 50

    recent_high_20 = max(highs[-21:-1])
    recent_low_20 = min(lows[-21:-1])
    range_size = recent_high_20 - recent_low_20
    normalized_position = (
        0.5 if range_size <= 0.0 else (latest_close - recent_low_20) / range_size
    )
    range_position_20 = max(-1.0, min(1.0, normalized_position * 2.0 - 1.0))

    breakout_distance = 0.0
    if latest_close > recent_high_20:
        breakout_distance = _percentage_change(latest_close, recent_high_20)
    elif latest_close < recent_low_20:
        breakout_distance = _percentage_change(latest_close, recent_low_20)

    adx_14, plus_di_14, minus_di_14 = _directional_movement(
        highs, lows, closes, 14
    )

    last_20_closes = closes[-20:]
    std_20 = _population_std(last_20_closes)
    bollinger_width_percent = (
        0.0 if sma_20 == 0.0 else (4.0 * std_20 / sma_20 * 100.0)
    )

    average_volume_20 = sum(volumes[-21:-1]) / 20
    volume_ratio_20 = (
        1.0 if average_volume_20 <= 0.0 else volumes[-1] / average_volume_20
    )

    latest = ordered[-1]
    candle_range = latest.high - latest.low
    bullish_body_ratio = (
        0.0 if candle_range <= 0.0 else (latest.close - latest.open) / candle_range
    )

    return MarketFeaturesV2(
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
        sma_20_slope_percent=_percentage_change(sma_20, sma_20_previous),
        sma_50_slope_percent=_percentage_change(sma_50, sma_50_previous),
        adx_14=adx_14,
        plus_di_14=plus_di_14,
        minus_di_14=minus_di_14,
        bollinger_width_percent=bollinger_width_percent,
        efficiency_ratio_20=_efficiency_ratio(closes, 20),
        volume_ratio_20=volume_ratio_20,
        bullish_body_ratio=bullish_body_ratio,
        breakout_distance_percent=breakout_distance,
    )


def _minutes_for_timeframe(timeframe: str) -> int | None:
    return {
        "M1": 1,
        "M5": 5,
        "M15": 15,
        "M30": 30,
        "H1": 60,
        "H4": 240,
        "D1": 1440,
    }.get(timeframe.upper())


def resample_candles(candles: list[Candle], target_timeframe: str) -> list[Candle]:
    target_minutes = _minutes_for_timeframe(target_timeframe)
    if target_minutes is None:
        return []

    buckets: dict[int, list[Candle]] = {}
    for candle in sorted(candles, key=lambda item: item.timestamp):
        epoch = int(candle.timestamp.astimezone(UTC).timestamp())
        bucket_seconds = target_minutes * 60
        bucket = epoch - (epoch % bucket_seconds)
        buckets.setdefault(bucket, []).append(candle)

    result: list[Candle] = []
    for bucket, items in sorted(buckets.items()):
        result.append(
            Candle(
                timestamp=datetime.fromtimestamp(bucket, tz=UTC),
                open=items[0].open,
                high=max(item.high for item in items),
                low=min(item.low for item in items),
                close=items[-1].close,
                volume=sum(item.volume for item in items),
            )
        )
    return result


def timeframe_context_targets(timeframe: str) -> list[str]:
    return {
        # M1 previously never fired as a primary timeframe (added
        # 2026-08-24 for gold_1, the first M1-primary/H4-context
        # strategy) - H4 added here so its actual context requirement
        # gets fetched by mt5_multi_timeframe.py, not just M5/M15.
        "M1": ["M5", "M15", "H4"],
        "M5": ["M15", "H1"],
        "M15": ["H1", "H4"],
        "M30": ["H1", "H4"],
        "H1": ["H4", "D1"],
        "H4": ["D1"],
        "D1": [],
    }.get(timeframe.upper(), [])


def light_trend_score(candles: list[Candle]) -> float | None:
    ordered = sorted(candles, key=lambda candle: candle.timestamp)
    if len(ordered) < 10:
        return None

    closes = [candle.close for candle in ordered]
    short_period = min(10, max(4, len(closes) // 3))
    long_period = min(20, max(short_period + 2, len(closes) - 1))
    if len(closes) < long_period:
        return None

    short = exponential_moving_average(closes, short_period)
    long = exponential_moving_average(closes, long_period)
    previous_slice = closes[:-2]
    if len(previous_slice) < long_period:
        previous_long = long
    else:
        previous_long = exponential_moving_average(previous_slice, long_period)

    components = [
        1.0 if closes[-1] > short else -1.0,
        1.0 if short > long else -1.0,
        1.0 if long > previous_long else -1.0,
    ]
    return sum(components) / len(components)
