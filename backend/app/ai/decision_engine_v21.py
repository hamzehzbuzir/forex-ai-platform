from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.ai.feature_engine_v2 import (
    MarketFeaturesV2,
    build_features_v2,
    light_trend_score,
    resample_candles,
    timeframe_context_targets,
)
from app.ai.strategy_engine_v2 import (
    MarketRegime,
    StrategyScoresV2,
    classify_market_regime,
    score_strategy_v2,
)
from app.ai.symbol_profiles import instrument_profile, session_allows
from app.schemas.ai_analysis import AIAnalysisRequest, Candle

ENGINE_VERSION = "AI_RULES_V2_1_STRICT_MTF"
EntrySetup = Literal["BREAKOUT", "PULLBACK", "NONE"]
Decision = Literal["BUY", "SELL", "HOLD"]


@dataclass(frozen=True, slots=True)
class StrategySignalV21:
    symbol: str
    timeframe: str
    instrument_type: str
    market_regime: MarketRegime
    decision: Decision
    candidate_direction: Literal["BUY", "SELL", "NONE"]
    entry_setup: EntrySetup
    confidence: float
    minimum_confidence: float
    threshold_passed: bool
    allowed_to_trade: bool
    engine_version: str
    latest_candle_at: datetime
    context_timeframes_used: list[str]
    context_scores: dict[str, float]
    higher_timeframe_alignment: float
    session_filter_passed: bool
    effective_session: str
    spread_filter_passed: bool | None
    spread_atr_ratio: float
    atr: float
    atr_percent: float
    recent_swing_low: float
    recent_swing_high: float
    recommended_stop_atr_floor: float
    recommended_stop_atr_ceiling: float
    strategy_scores: dict[str, float]
    indicators: dict[str, float]
    reasons: list[str]
    rejection_codes: list[str]
    warnings: list[str]
    learning_snapshot: dict[str, object]


def _context_scores(payload: AIAnalysisRequest) -> tuple[dict[str, float], list[str]]:
    values: dict[str, float] = {}
    used: list[str] = []

    for target in timeframe_context_targets(payload.timeframe):
        candles = payload.context_candles.get(target)
        if not candles:
            candles = resample_candles(payload.candles, target)
        score = light_trend_score(candles)
        if score is not None:
            values[target] = round(float(score), 4)
            used.append(target)

    return values, used


def _context_direction(
    scores: dict[str, float],
    required_targets: list[str],
) -> tuple[Literal["BUY", "SELL", "NONE"], float, bool]:
    if not required_targets:
        return "NONE", 0.0, True

    if any(target not in scores for target in required_targets):
        return "NONE", 0.0, False

    ordered = [scores[target] for target in required_targets]
    alignment = sum(ordered) / len(ordered)

    bullish = all(value >= 0.333 for value in ordered) and alignment >= 0.50
    bearish = all(value <= -0.333 for value in ordered) and alignment <= -0.50

    if bullish:
        return "BUY", round(alignment, 4), True
    if bearish:
        return "SELL", round(alignment, 4), True
    return "NONE", round(alignment, 4), True


def _primary_direction(
    features: MarketFeaturesV2,
    scores: StrategyScoresV2,
) -> Literal["BUY", "SELL", "NONE"]:
    common_quality = (
        features.adx_14 >= 20.0
        and features.efficiency_ratio_20 >= 0.16
        and abs(features.trend_gap_percent) >= 0.003
    )
    if not common_quality:
        return "NONE"

    bullish = (
        scores.trend >= 0.35
        and features.sma_20 > features.sma_50
        and features.ema_12 > features.ema_26
        and features.sma_20_slope_percent > 0.0
        and features.plus_di_14 > features.minus_di_14 + 1.5
        and features.rsi_14 >= 47.0
    )
    bearish = (
        scores.trend <= -0.35
        and features.sma_20 < features.sma_50
        and features.ema_12 < features.ema_26
        and features.sma_20_slope_percent < 0.0
        and features.minus_di_14 > features.plus_di_14 + 1.5
        and features.rsi_14 <= 53.0
    )

    if bullish:
        return "BUY"
    if bearish:
        return "SELL"
    return "NONE"


def _candle_close_location(candle: Candle) -> float:
    size = candle.high - candle.low
    if size <= 0.0:
        return 0.5
    return (candle.close - candle.low) / size


def _setup_detection(
    candles: list[Candle],
    features: MarketFeaturesV2,
    direction: Literal["BUY", "SELL", "NONE"],
) -> tuple[EntrySetup, float]:
    if direction == "NONE" or features.atr_14 <= 0.0:
        return "NONE", 0.0

    ordered = sorted(candles, key=lambda candle: candle.timestamp)
    latest = ordered[-1]
    previous = ordered[-2]
    close_location = _candle_close_location(latest)
    candle_range_atr = (latest.high - latest.low) / features.atr_14
    breakout_atr = abs(features.breakout_distance_percent) / max(
        features.atr_percent,
        1e-9,
    )

    if direction == "BUY":
        breakout = (
            latest.close > features.recent_high_20
            and features.bullish_body_ratio >= 0.30
            and close_location >= 0.68
            and features.volume_ratio_20 >= 0.75
            and 0.02 <= breakout_atr <= 1.10
            and candle_range_atr <= 2.20
        )
        if breakout:
            quality = min(
                1.0,
                0.40
                + max(0.0, features.bullish_body_ratio) * 0.25
                + min(features.volume_ratio_20, 1.5) * 0.15
                + close_location * 0.20,
            )
            return "BREAKOUT", round(quality, 4)

        touched_dynamic_support = min(latest.low, previous.low) <= (
            features.ema_12 + 0.35 * features.atr_14
        )
        pullback = (
            touched_dynamic_support
            and latest.close > features.ema_12
            and latest.close > latest.open
            and latest.close >= previous.close
            and features.bullish_body_ratio >= 0.18
            and 50.0 <= features.rsi_14 <= 67.0
            and candle_range_atr <= 1.80
        )
        if pullback:
            distance = abs(latest.close - features.ema_12) / features.atr_14
            quality = min(
                1.0,
                0.42
                + max(0.0, 1.0 - distance / 1.25) * 0.30
                + max(0.0, features.bullish_body_ratio) * 0.18
                + max(0.0, 1.0 - abs(features.rsi_14 - 56.0) / 15.0) * 0.10,
            )
            return "PULLBACK", round(quality, 4)

    if direction == "SELL":
        breakout = (
            latest.close < features.recent_low_20
            and features.bullish_body_ratio <= -0.30
            and close_location <= 0.32
            and features.volume_ratio_20 >= 0.75
            and 0.02 <= breakout_atr <= 1.10
            and candle_range_atr <= 2.20
        )
        if breakout:
            quality = min(
                1.0,
                0.40
                + max(0.0, -features.bullish_body_ratio) * 0.25
                + min(features.volume_ratio_20, 1.5) * 0.15
                + (1.0 - close_location) * 0.20,
            )
            return "BREAKOUT", round(quality, 4)

        touched_dynamic_resistance = max(latest.high, previous.high) >= (
            features.ema_12 - 0.35 * features.atr_14
        )
        pullback = (
            touched_dynamic_resistance
            and latest.close < features.ema_12
            and latest.close < latest.open
            and latest.close <= previous.close
            and features.bullish_body_ratio <= -0.18
            and 33.0 <= features.rsi_14 <= 50.0
            and candle_range_atr <= 1.80
        )
        if pullback:
            distance = abs(latest.close - features.ema_12) / features.atr_14
            quality = min(
                1.0,
                0.42
                + max(0.0, 1.0 - distance / 1.25) * 0.30
                + max(0.0, -features.bullish_body_ratio) * 0.18
                + max(0.0, 1.0 - abs(features.rsi_14 - 44.0) / 15.0) * 0.10,
            )
            return "PULLBACK", round(quality, 4)

    return "NONE", 0.0


def _spread_filter(
    payload: AIAnalysisRequest,
    atr: float,
    maximum_spread_atr_ratio: float,
) -> tuple[bool | None, float]:
    if payload.spread_points is None or payload.point_size is None:
        return None, 0.0

    spread_price = payload.spread_points * payload.point_size
    ratio = spread_price / atr if atr > 0.0 else 999.0
    passed = ratio <= maximum_spread_atr_ratio
    if payload.maximum_spread_points is not None:
        passed = passed and payload.spread_points <= payload.maximum_spread_points
    return passed, ratio


def _confidence(
    *,
    regime: MarketRegime,
    direction: Literal["BUY", "SELL", "NONE"],
    setup: EntrySetup,
    setup_quality: float,
    scores: StrategyScoresV2,
    alignment: float,
    features: MarketFeaturesV2,
    session_passed: bool,
    spread_passed: bool | None,
) -> float:
    if direction == "NONE" or setup == "NONE" or regime != "TRENDING":
        strength = min(1.0, abs(scores.combined))
        return round(min(69.0, 43.0 + strength * 22.0), 2)

    confidence = 58.0
    confidence += min(1.0, max(0.0, (features.adx_14 - 18.0) / 24.0)) * 8.0
    confidence += min(1.0, abs(alignment)) * 8.0
    confidence += setup_quality * 10.0
    confidence += scores.directional_agreement * 7.0
    confidence += min(1.0, abs(scores.trend)) * 5.0

    if setup == "BREAKOUT":
        confidence += 2.0
    if not session_passed:
        confidence -= 25.0
    if spread_passed is False:
        confidence -= 30.0

    return round(max(0.0, min(95.0, confidence)), 2)


def analyze_market_v21(payload: AIAnalysisRequest) -> StrategySignalV21:
    ordered = sorted(payload.candles, key=lambda candle: candle.timestamp)
    features = build_features_v2(ordered)
    profile = instrument_profile(payload.symbol)
    regime = classify_market_regime(features, profile)

    raw_context_scores, context_used = _context_scores(payload)
    required_targets = timeframe_context_targets(payload.timeframe)
    context_direction, alignment, context_complete = _context_direction(
        raw_context_scores,
        required_targets,
    )

    scores = score_strategy_v2(
        features=features,
        profile=profile,
        regime=regime,
        higher_timeframe_score=alignment,
    )
    primary_direction = _primary_direction(features, scores)

    candidate_direction: Literal["BUY", "SELL", "NONE"] = "NONE"
    if primary_direction != "NONE" and primary_direction == context_direction:
        candidate_direction = primary_direction

    setup, setup_quality = _setup_detection(
        ordered,
        features,
        candidate_direction,
    )

    latest_timestamp = ordered[-1].timestamp
    session_passed, effective_session = session_allows(
        latest_timestamp,
        payload.session_filter,
        profile,
    )
    spread_passed, spread_atr_ratio = _spread_filter(
        payload,
        features.atr_14,
        profile.maximum_spread_atr_ratio,
    )

    rejection_codes: list[str] = []
    if regime != "TRENDING":
        rejection_codes.append("REGIME_NOT_TRENDING")
    if primary_direction == "NONE":
        rejection_codes.append("PRIMARY_TREND_NOT_CONFIRMED")
    if not context_complete:
        rejection_codes.append("HTF_CONTEXT_MISSING")
    elif context_direction == "NONE" or primary_direction != context_direction:
        rejection_codes.append("HTF_NOT_ALIGNED")
    if setup == "NONE":
        rejection_codes.append("NO_CONFIRMED_ENTRY_SETUP")
    if not session_passed:
        rejection_codes.append("SESSION_BLOCKED")
    if spread_passed is False:
        rejection_codes.append("SPREAD_TOO_HIGH")

    confidence = _confidence(
        regime=regime,
        direction=candidate_direction,
        setup=setup,
        setup_quality=setup_quality,
        scores=scores,
        alignment=alignment,
        features=features,
        session_passed=session_passed,
        spread_passed=spread_passed,
    )

    hard_gates_passed = not rejection_codes
    threshold_passed = hard_gates_passed and confidence >= payload.minimum_confidence
    if hard_gates_passed and not threshold_passed:
        rejection_codes.append("CONFIDENCE_BELOW_THRESHOLD")

    decision: Decision = (
        candidate_direction
        if threshold_passed and candidate_direction in {"BUY", "SELL"}
        else "HOLD"
    )

    reasons = [
        f"Market regime: {regime}.",
        f"Primary direction: {primary_direction}.",
        f"Higher-timeframe direction: {context_direction} ({alignment:.3f}).",
        f"Entry setup: {setup}.",
        f"Session {effective_session}: {'passed' if session_passed else 'blocked'}.",
    ]
    if spread_passed is True:
        reasons.append("Spread is acceptable relative to ATR.")
    elif spread_passed is False:
        reasons.append("Spread is too large relative to ATR.")
    else:
        reasons.append("Spread was not supplied to the rule engine.")
    if decision == "HOLD":
        reasons.append("V2.1 strict safety gates rejected the trade.")

    stop_floor = 1.25 if profile.instrument_type == "FOREX" else 1.40
    stop_ceiling = 2.25 if profile.instrument_type == "FOREX" else 2.60

    indicators = {
        "close": round(features.close, 8),
        "sma_20": round(features.sma_20, 8),
        "sma_50": round(features.sma_50, 8),
        "ema_12": round(features.ema_12, 8),
        "ema_26": round(features.ema_26, 8),
        "rsi_14": round(features.rsi_14, 4),
        "atr_14": round(features.atr_14, 8),
        "atr_percent": round(features.atr_percent, 5),
        "adx_14": round(features.adx_14, 4),
        "plus_di_14": round(features.plus_di_14, 4),
        "minus_di_14": round(features.minus_di_14, 4),
        "efficiency_ratio_20": round(features.efficiency_ratio_20, 4),
        "volume_ratio_20": round(features.volume_ratio_20, 4),
        "spread_atr_ratio": round(spread_atr_ratio, 6),
        "recent_swing_low": round(features.recent_low_20, 8),
        "recent_swing_high": round(features.recent_high_20, 8),
    }
    strategy_scores = {
        "trend": scores.trend,
        "momentum": scores.momentum,
        "breakout": scores.breakout,
        "pullback": scores.pullback,
        "higher_timeframe": round(alignment, 4),
        "directional_agreement": scores.directional_agreement,
        "combined": scores.combined,
        "setup_quality": round(setup_quality, 4),
    }

    learning_snapshot: dict[str, object] = {
        "engine_version": ENGINE_VERSION,
        "symbol": payload.symbol,
        "timeframe": payload.timeframe,
        "instrument_type": profile.instrument_type,
        "market_regime": regime,
        "candidate_direction": candidate_direction,
        "decision": decision,
        "entry_setup": setup,
        "confidence": confidence,
        "threshold_passed": threshold_passed,
        "context_scores": raw_context_scores,
        "higher_timeframe_alignment": alignment,
        "session": effective_session,
        "session_passed": session_passed,
        "spread_passed": spread_passed,
        "rejection_codes": rejection_codes,
        "generated_from_completed_candle_at": latest_timestamp.isoformat(),
    }

    return StrategySignalV21(
        symbol=payload.symbol,
        timeframe=payload.timeframe,
        instrument_type=profile.instrument_type,
        market_regime=regime,
        decision=decision,
        candidate_direction=candidate_direction,
        entry_setup=setup,
        confidence=confidence,
        minimum_confidence=payload.minimum_confidence,
        threshold_passed=threshold_passed,
        allowed_to_trade=False,
        engine_version=ENGINE_VERSION,
        latest_candle_at=latest_timestamp,
        context_timeframes_used=context_used,
        context_scores=raw_context_scores,
        higher_timeframe_alignment=alignment,
        session_filter_passed=session_passed,
        effective_session=str(effective_session),
        spread_filter_passed=spread_passed,
        spread_atr_ratio=round(spread_atr_ratio, 6),
        atr=features.atr_14,
        atr_percent=features.atr_percent,
        recent_swing_low=features.recent_low_20,
        recent_swing_high=features.recent_high_20,
        recommended_stop_atr_floor=stop_floor,
        recommended_stop_atr_ceiling=stop_ceiling,
        strategy_scores=strategy_scores,
        indicators=indicators,
        reasons=reasons,
        rejection_codes=rejection_codes,
        warnings=[
            "Analysis-only mode is active. No MT5 order will be placed.",
            "V2.1 is rule-based and learning-ready; it does not retrain itself.",
            "A symbol must pass cost-aware backtesting and out-of-sample validation before demo review.",
        ],
        learning_snapshot=learning_snapshot,
    )
