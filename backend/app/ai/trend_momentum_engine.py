from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from statistics import mean
from typing import Literal

from app.schemas.ai_analysis import Candle

ENGINE_VERSION = "TREND_MOMENTUM_MTF_V1"
DirectionTM = Literal["BUY", "SELL", "NEUTRAL"]
DecisionTM = Literal["BUY", "SELL", "HOLD"]

_TIMEFRAME_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}


@dataclass(frozen=True, slots=True)
class TrendMomentumSignal:
    symbol: str
    timeframe: str
    instrument_type: str
    market_regime: str
    decision: DecisionTM
    candidate_direction: Literal["BUY", "SELL", "NONE"]
    confidence: float
    minimum_confidence: float
    threshold_passed: bool
    breakout_lookback: int
    breakout_level: float | None
    breakout_distance_atr: float
    h1_trend: DirectionTM
    h4_trend: DirectionTM
    primary_trend: DirectionTM
    session_filter_passed: bool
    effective_session: str
    spread_filter_passed: bool | None
    spread_atr_ratio: float
    latest_candle_at: datetime
    atr: float
    recent_swing_low: float
    recent_swing_high: float
    indicators: dict[str, float]
    reasons: list[str]
    rejection_codes: list[str]
    warnings: list[str]
    learning_snapshot: dict[str, object]


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def _ema_series(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return result
    seed = sum(values[:period]) / period
    result[period - 1] = seed
    multiplier = 2.0 / (period + 1.0)
    current = seed
    for index in range(period, len(values)):
        current = (values[index] - current) * multiplier + current
        result[index] = current
    return result


def _last_ema(values: list[float], period: int) -> float | None:
    series = _ema_series(values, period)
    return series[-1] if series else None


def _wilder(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if len(values) < period or period <= 0:
        return result
    current = sum(values[:period]) / period
    result[period - 1] = current
    for index in range(period, len(values)):
        current = ((current * (period - 1)) + values[index]) / period
        result[index] = current
    return result


def _true_ranges(candles: list[Candle]) -> list[float]:
    values: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            values.append(candle.high - candle.low)
            continue
        previous_close = candles[index - 1].close
        values.append(max(
            candle.high - candle.low,
            abs(candle.high - previous_close),
            abs(candle.low - previous_close),
        ))
    return values


def _atr_series(candles: list[Candle], period: int = 14) -> list[float | None]:
    return _wilder(_true_ranges(candles), period)


def _rsi(values: list[float], period: int = 14) -> float | None:
    if len(values) < period + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for index in range(1, len(values)):
        change = values[index] - values[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period
    for index in range(period, len(gains)):
        average_gain = ((average_gain * (period - 1)) + gains[index]) / period
        average_loss = ((average_loss * (period - 1)) + losses[index]) / period
    if average_loss <= 0.0:
        return 100.0
    relative_strength = average_gain / average_loss
    return 100.0 - (100.0 / (1.0 + relative_strength))


def _adx(candles: list[Candle], period: int = 14) -> tuple[float | None, float | None, float | None]:
    if len(candles) < period * 2 + 2:
        return None, None, None
    true_ranges = _true_ranges(candles)[1:]
    plus_dm: list[float] = []
    minus_dm: list[float] = []
    for index in range(1, len(candles)):
        up_move = candles[index].high - candles[index - 1].high
        down_move = candles[index - 1].low - candles[index].low
        plus_dm.append(up_move if up_move > down_move and up_move > 0.0 else 0.0)
        minus_dm.append(down_move if down_move > up_move and down_move > 0.0 else 0.0)

    atr_values = _wilder(true_ranges, period)
    plus_smoothed = _wilder(plus_dm, period)
    minus_smoothed = _wilder(minus_dm, period)
    dx_values: list[float] = []
    plus_di_last: float | None = None
    minus_di_last: float | None = None
    for index in range(len(true_ranges)):
        atr_value = atr_values[index]
        plus_value = plus_smoothed[index]
        minus_value = minus_smoothed[index]
        if atr_value is None or plus_value is None or minus_value is None or atr_value <= 0.0:
            continue
        plus_di = 100.0 * plus_value / atr_value
        minus_di = 100.0 * minus_value / atr_value
        denominator = plus_di + minus_di
        dx = 0.0 if denominator <= 0.0 else 100.0 * abs(plus_di - minus_di) / denominator
        dx_values.append(dx)
        plus_di_last = plus_di
        minus_di_last = minus_di
    if len(dx_values) < period:
        return None, plus_di_last, minus_di_last
    adx_values = _wilder(dx_values, period)
    return adx_values[-1], plus_di_last, minus_di_last


def _efficiency_ratio(values: list[float], period: int = 20) -> float:
    if len(values) < period + 1:
        return 0.0
    window = values[-(period + 1):]
    direction = abs(window[-1] - window[0])
    volatility = sum(abs(window[index] - window[index - 1]) for index in range(1, len(window)))
    return 0.0 if volatility <= 0.0 else direction / volatility


def _instrument_type(symbol: str) -> str:
    normalized = "".join(character for character in symbol.upper() if character.isalnum())
    if any(token in normalized for token in ("XAU", "GOLD", "XAG", "SILVER")):
        return "METAL"
    if any(token in normalized for token in ("BTC", "ETH", "SOL", "XRP", "LTC")):
        return "CRYPTO"
    if any(token in normalized for token in ("US30", "DJ30", "NAS100", "USTEC", "SPX500", "US500", "GER40", "UK100")):
        return "INDEX"
    currencies = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
    if len(normalized) >= 6 and normalized[:3] in currencies and normalized[3:6] in currencies:
        return "FOREX"
    return "OTHER"


def _session_name(timestamp: datetime) -> str:
    hour = timestamp.hour
    if 0 <= hour < 7:
        return "ASIA"
    if 7 <= hour < 12:
        return "LONDON"
    if 12 <= hour < 16:
        return "LONDON_NEW_YORK_OVERLAP"
    if 16 <= hour < 21:
        return "NEW_YORK"
    return "OFF_HOURS"


def _effective_session_filter(requested: str, instrument_type: str) -> str:
    if requested != "AUTO":
        return requested
    if instrument_type == "CRYPTO":
        return "ALL"
    if instrument_type == "INDEX":
        return "NEW_YORK"
    return "LONDON_NEW_YORK"


def _session_allows(timestamp: datetime, requested: str, instrument_type: str) -> tuple[bool, str]:
    effective = _effective_session_filter(requested, instrument_type)
    hour = timestamp.hour
    if effective == "ALL":
        return True, effective
    if effective == "ASIA":
        return 0 <= hour < 7, effective
    if effective == "LONDON":
        return 7 <= hour < 16, effective
    if effective == "NEW_YORK":
        return 12 <= hour < 21, effective
    if effective == "LONDON_NEW_YORK":
        return 7 <= hour < 21, effective
    return False, effective


def resample_candles(candles: list[Candle], target_timeframe: str) -> list[Candle]:
    target_seconds = _TIMEFRAME_SECONDS.get(target_timeframe)
    if target_seconds is None:
        raise ValueError(f"Unsupported target timeframe: {target_timeframe}")
    if not candles:
        return []
    ordered = sorted(candles, key=lambda item: item.timestamp)
    buckets: dict[int, list[Candle]] = {}
    for candle in ordered:
        epoch = int(candle.timestamp.timestamp())
        bucket = epoch - (epoch % target_seconds)
        buckets.setdefault(bucket, []).append(candle)
    result: list[Candle] = []
    for bucket in sorted(buckets):
        group = buckets[bucket]
        result.append(Candle(
            timestamp=datetime.fromtimestamp(bucket, tz=group[0].timestamp.tzinfo),
            open=group[0].open,
            high=max(item.high for item in group),
            low=min(item.low for item in group),
            close=group[-1].close,
            volume=sum(item.volume for item in group),
        ))
    return result


def _trend_state(candles: list[Candle], fast_period: int, slow_period: int, slope_bars: int) -> tuple[DirectionTM, dict[str, float]]:
    if len(candles) < slow_period + slope_bars + 2:
        return "NEUTRAL", {}
    closes = [item.close for item in candles]
    fast_series = _ema_series(closes, fast_period)
    slow_series = _ema_series(closes, slow_period)
    atr_values = _atr_series(candles, 14)
    fast_now = fast_series[-1]
    slow_now = slow_series[-1]
    fast_previous = fast_series[-1 - slope_bars]
    atr_now = atr_values[-1]
    if any(value is None for value in (fast_now, slow_now, fast_previous, atr_now)) or not atr_now or atr_now <= 0.0:
        return "NEUTRAL", {}
    gap_atr = (float(fast_now) - float(slow_now)) / float(atr_now)
    slope_atr = (float(fast_now) - float(fast_previous)) / (float(atr_now) * slope_bars)
    if gap_atr >= 0.12 and slope_atr >= 0.015:
        direction: DirectionTM = "BUY"
    elif gap_atr <= -0.12 and slope_atr <= -0.015:
        direction = "SELL"
    else:
        direction = "NEUTRAL"
    return direction, {
        "fast_ema": float(fast_now),
        "slow_ema": float(slow_now),
        "gap_atr": gap_atr,
        "slope_atr": slope_atr,
    }


def _body_and_location(candle: Candle, atr: float) -> tuple[float, float]:
    body_atr = 0.0 if atr <= 0.0 else abs(candle.close - candle.open) / atr
    range_value = candle.high - candle.low
    close_location = 0.5 if range_value <= 0.0 else (candle.close - candle.low) / range_value
    return body_atr, close_location


def analyze_trend_momentum(
    *,
    symbol: str,
    timeframe: str,
    candles: list[Candle],
    context_candles: dict[str, list[Candle]],
    point_size: float | None,
    spread_points: float | None,
    minimum_confidence: float = 70.0,
    breakout_lookback: int = 20,
    breakout_buffer_atr: float = 0.03,
    adx_minimum: float = 20.0,
    minimum_body_atr: float = 0.22,
    minimum_efficiency_ratio: float = 0.20,
    maximum_spread_atr_ratio: float = 0.15,
    session_filter: str = "LONDON_NEW_YORK",
) -> TrendMomentumSignal:
    ordered = sorted(candles, key=lambda item: item.timestamp)
    if len(ordered) < max(220, breakout_lookback + 60):
        raise ValueError("At least 220 completed primary candles are required.")

    instrument = _instrument_type(symbol)
    latest = ordered[-1]
    closes = [item.close for item in ordered]
    atr_values = _atr_series(ordered, 14)
    atr = atr_values[-1]
    if atr is None or atr <= 0.0 or not isfinite(atr):
        raise ValueError("ATR could not be calculated from the supplied candles.")

    ema20_series = _ema_series(closes, 20)
    ema50_series = _ema_series(closes, 50)
    ema20 = ema20_series[-1]
    ema50 = ema50_series[-1]
    ema20_previous = ema20_series[-6]
    if ema20 is None or ema50 is None or ema20_previous is None:
        raise ValueError("Primary EMA values could not be calculated.")

    adx_value, plus_di, minus_di = _adx(ordered, 14)
    rsi_value = _rsi(closes, 14)
    efficiency = _efficiency_ratio(closes, 20)
    if adx_value is None or plus_di is None or minus_di is None or rsi_value is None:
        raise ValueError("Momentum indicators could not be calculated.")

    primary_gap_atr = (ema20 - ema50) / atr
    primary_slope_atr = (ema20 - ema20_previous) / (atr * 5.0)
    if primary_gap_atr >= 0.10 and primary_slope_atr >= 0.003 and plus_di >= minus_di:
        primary_trend: DirectionTM = "BUY"
    elif primary_gap_atr <= -0.10 and primary_slope_atr <= -0.003 and minus_di >= plus_di:
        primary_trend = "SELL"
    else:
        primary_trend = "NEUTRAL"

    h1 = context_candles.get("H1") or resample_candles(ordered, "H1")
    h4 = context_candles.get("H4") or resample_candles(ordered, "H4")
    h1_trend, h1_values = _trend_state(h1, 50, 200, 5)
    h4_trend, h4_values = _trend_state(h4, 20, 50, 3)

    previous = ordered[-(breakout_lookback + 1):-1]
    range_high = max(item.high for item in previous)
    range_low = min(item.low for item in previous)
    body_atr, close_location = _body_and_location(latest, atr)
    average_volume = mean(item.volume for item in previous) if previous else 0.0
    volume_ratio = 1.0 if average_volume <= 0.0 else latest.volume / average_volume

    buy_breakout = latest.close > range_high + breakout_buffer_atr * atr
    sell_breakout = latest.close < range_low - breakout_buffer_atr * atr
    if buy_breakout and not sell_breakout:
        candidate: Literal["BUY", "SELL", "NONE"] = "BUY"
        breakout_level = range_high
        breakout_distance = (latest.close - range_high) / atr
    elif sell_breakout and not buy_breakout:
        candidate = "SELL"
        breakout_level = range_low
        breakout_distance = (range_low - latest.close) / atr
    else:
        candidate = "NONE"
        breakout_level = None
        breakout_distance = 0.0

    recent_ranges = [value for value in atr_values[-60:-1] if value is not None and value > 0.0]
    average_recent_atr = mean(recent_ranges) if recent_ranges else atr
    current_range_atr = (latest.high - latest.low) / atr
    volatility_ratio = atr / average_recent_atr if average_recent_atr > 0.0 else 1.0
    if current_range_atr > 2.8 or volatility_ratio > 1.8:
        regime = "HIGH_VOLATILITY"
    elif adx_value >= adx_minimum and efficiency >= minimum_efficiency_ratio:
        regime = "TRENDING"
    else:
        regime = "RANGE"

    session_passed, effective_session = _session_allows(latest.timestamp, session_filter, instrument)
    spread_ratio = 0.0
    spread_passed: bool | None = None
    if point_size is not None and point_size > 0.0 and spread_points is not None:
        spread_ratio = (spread_points * point_size) / atr
        spread_passed = spread_ratio <= maximum_spread_atr_ratio

    reasons: list[str] = []
    rejections: list[str] = []
    warnings: list[str] = []

    if candidate == "NONE":
        rejections.append("NO_DONCHIAN_BREAKOUT")
    if regime != "TRENDING":
        rejections.append("REGIME_NOT_TRENDING")
    if h1_trend == "NEUTRAL" or h4_trend == "NEUTRAL":
        rejections.append("HTF_TREND_UNAVAILABLE_OR_NEUTRAL")
    if candidate != "NONE" and (h1_trend != candidate or h4_trend != candidate):
        rejections.append("HTF_NOT_ALIGNED")
    if candidate != "NONE" and primary_trend != candidate:
        rejections.append("PRIMARY_TREND_NOT_ALIGNED")
    if adx_value < adx_minimum:
        rejections.append("ADX_TOO_LOW")
    if efficiency < minimum_efficiency_ratio:
        rejections.append("EFFICIENCY_TOO_LOW")
    if body_atr < minimum_body_atr:
        rejections.append("BREAKOUT_BODY_TOO_SMALL")
    if candidate == "BUY" and close_location < 0.62:
        rejections.append("BUY_CLOSE_LOCATION_WEAK")
    if candidate == "SELL" and close_location > 0.38:
        rejections.append("SELL_CLOSE_LOCATION_WEAK")
    if candidate == "BUY" and not (52.0 <= rsi_value <= 74.0):
        rejections.append("BUY_RSI_OUT_OF_RANGE")
    if candidate == "SELL" and not (26.0 <= rsi_value <= 48.0):
        rejections.append("SELL_RSI_OUT_OF_RANGE")
    if volume_ratio < 0.75:
        rejections.append("VOLUME_CONFIRMATION_WEAK")
    if not session_passed:
        rejections.append("SESSION_BLOCKED")
    if spread_passed is False:
        rejections.append("SPREAD_TOO_HIGH")
    if regime == "HIGH_VOLATILITY":
        rejections.append("HIGH_VOLATILITY_BLOCKED")

    htf_quality = 1.0 if candidate != "NONE" and h1_trend == candidate and h4_trend == candidate else 0.0
    primary_quality = _clamp(abs(primary_gap_atr) / 0.50)
    adx_quality = _clamp((adx_value - adx_minimum) / 22.0)
    efficiency_quality = _clamp((efficiency - minimum_efficiency_ratio) / 0.45)
    body_quality = _clamp((body_atr - minimum_body_atr) / 0.75)
    breakout_quality = _clamp(breakout_distance / 0.60)
    volume_quality = _clamp((volume_ratio - 0.75) / 0.80)
    confidence = 35.0 + 20.0 * htf_quality + 12.0 * primary_quality + 10.0 * adx_quality + 8.0 * efficiency_quality + 7.0 * body_quality + 5.0 * breakout_quality + 3.0 * volume_quality
    confidence = round(_clamp(confidence, 0.0, 95.0), 2)

    blocking = set(rejections)
    threshold_passed = candidate != "NONE" and confidence >= minimum_confidence and not blocking
    decision: DecisionTM = candidate if threshold_passed else "HOLD"
    if confidence < minimum_confidence:
        rejections.append("CONFIDENCE_BELOW_THRESHOLD")

    if candidate != "NONE":
        reasons.append(f"{candidate} close broke the previous {breakout_lookback}-candle range.")
    if h1_trend == h4_trend and h1_trend != "NEUTRAL":
        reasons.append(f"H1 and H4 trends agree on {h1_trend}.")
    if primary_trend != "NEUTRAL":
        reasons.append(f"Primary EMA structure is {primary_trend}.")
    reasons.append(f"ADX={adx_value:.2f}, efficiency={efficiency:.3f}, body/ATR={body_atr:.3f}.")
    if spread_passed is None:
        warnings.append("Spread filter was not evaluated because point or spread metadata was unavailable.")

    swing_window = ordered[-max(10, breakout_lookback):]
    learning_snapshot: dict[str, object] = {
        "engine": ENGINE_VERSION,
        "setup": "DONCHIAN_BREAKOUT",
        "candidate_direction": candidate,
        "market_regime": regime,
        "h1_trend": h1_trend,
        "h4_trend": h4_trend,
        "primary_trend": primary_trend,
        "session": _session_name(latest.timestamp),
        "confidence": confidence,
        "indicators": {
            "atr": round(atr, 8),
            "adx": round(adx_value, 4),
            "rsi": round(rsi_value, 4),
            "efficiency_ratio": round(efficiency, 4),
            "volume_ratio": round(volume_ratio, 4),
            "spread_atr_ratio": round(spread_ratio, 4),
        },
        "rejection_codes": list(dict.fromkeys(rejections)),
    }

    return TrendMomentumSignal(
        symbol=symbol,
        timeframe=timeframe,
        instrument_type=instrument,
        market_regime=regime,
        decision=decision,
        candidate_direction=candidate,
        confidence=confidence,
        minimum_confidence=minimum_confidence,
        threshold_passed=threshold_passed,
        breakout_lookback=breakout_lookback,
        breakout_level=breakout_level,
        breakout_distance_atr=round(breakout_distance, 4),
        h1_trend=h1_trend,
        h4_trend=h4_trend,
        primary_trend=primary_trend,
        session_filter_passed=session_passed,
        effective_session=effective_session,
        spread_filter_passed=spread_passed,
        spread_atr_ratio=round(spread_ratio, 4),
        latest_candle_at=latest.timestamp,
        atr=float(atr),
        recent_swing_low=min(item.low for item in swing_window),
        recent_swing_high=max(item.high for item in swing_window),
        indicators={
            "atr": round(float(atr), 8),
            "atr_percent": round(float(atr) / latest.close * 100.0, 5),
            "ema20": round(float(ema20), 8),
            "ema50": round(float(ema50), 8),
            "primary_gap_atr": round(primary_gap_atr, 4),
            "primary_slope_atr": round(primary_slope_atr, 4),
            "adx14": round(float(adx_value), 4),
            "plus_di14": round(float(plus_di), 4),
            "minus_di14": round(float(minus_di), 4),
            "rsi14": round(float(rsi_value), 4),
            "efficiency_ratio20": round(efficiency, 4),
            "body_atr": round(body_atr, 4),
            "close_location": round(close_location, 4),
            "volume_ratio20": round(volume_ratio, 4),
            "h1_gap_atr": round(h1_values.get("gap_atr", 0.0), 4),
            "h1_slope_atr": round(h1_values.get("slope_atr", 0.0), 4),
            "h4_gap_atr": round(h4_values.get("gap_atr", 0.0), 4),
            "h4_slope_atr": round(h4_values.get("slope_atr", 0.0), 4),
        },
        reasons=reasons,
        rejection_codes=list(dict.fromkeys(rejections)),
        warnings=warnings,
        learning_snapshot=learning_snapshot,
    )
