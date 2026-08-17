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
from app.ai.indicators import exponential_moving_average
from app.ai.multi_timeframe_cascade import CASCADE_ORDER, CascadeResult, score_cascade
from app.ai.strategy_engine_v2 import (
    MarketRegime,
    StrategyScoresV2,
    classify_market_regime,
    score_strategy_v2,
)
from app.ai.symbol_profiles import instrument_profile, session_allows
from app.schemas.ai_analysis import AIAnalysisRequest, Candle

ENGINE_VERSION = "AI_RULES_V2_2_PULLBACK_MANAGED"
EntrySetupV22 = Literal["PULLBACK_RECLAIM", "BREAKOUT_RETEST", "NONE"]
DecisionV22 = Literal["BUY", "SELL", "HOLD"]
DirectionV22 = Literal["BUY", "SELL", "NONE"]


@dataclass(frozen=True, slots=True)
class StrategySignalV22:
    symbol: str
    timeframe: str
    instrument_type: str
    market_regime: MarketRegime
    decision: DecisionV22
    candidate_direction: DirectionV22
    entry_setup: EntrySetupV22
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

    # Full D1->H4->H1->M15->M5 confluence check (see
    # app.ai.multi_timeframe_cascade), observation-only: recorded
    # alongside the decision so its alignment with actual outcomes can be
    # evaluated before ever using it to gate a trade. It does not
    # participate in `decision`/`threshold_passed`/`allowed_to_trade`.
    cascade_direction: str
    cascade_confidence: float
    cascade_blocking_timeframe: str | None
    cascade_reasons: list[str]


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
    targets: list[str],
) -> tuple[DirectionV22, float, bool]:
    if not targets:
        return "NONE", 0.0, True
    if any(target not in scores for target in targets):
        return "NONE", 0.0, False

    primary = scores[targets[0]]
    secondary = scores[targets[1]] if len(targets) > 1 else primary
    alignment = 0.68 * primary + 0.32 * secondary

    # The nearest higher timeframe must agree. The slower timeframe may be
    # neutral but must not strongly oppose the trade.
    bullish = primary >= 0.333 and secondary >= -0.05 and alignment >= 0.22
    bearish = primary <= -0.333 and secondary <= 0.05 and alignment <= -0.22
    if bullish:
        return "BUY", round(alignment, 4), True
    if bearish:
        return "SELL", round(alignment, 4), True
    return "NONE", round(alignment, 4), True


def _cascade_result(payload: AIAnalysisRequest) -> CascadeResult:
    """Run the full timeframe cascade using whatever candles this request
    already carries: the entry timeframe's own candles plus its context
    targets (at most 2 today - see timeframe_context_targets). Missing
    roles (e.g. no D1 data was fetched) are simply absent from the
    cascade rather than fabricated, matching score_cascade's own
    "only judge what you were given" contract.
    """
    entry_timeframe = payload.timeframe.strip().upper()
    if entry_timeframe not in CASCADE_ORDER:
        return CascadeResult(
            direction="NONE",
            confidence=0.0,
            role_scores={},
            blocking_timeframe=None,
            reasons=[f"{entry_timeframe} is not a supported cascade entry timeframe"],
        )

    candles_by_timeframe: dict[str, list[Candle]] = {entry_timeframe: payload.candles}
    for target in timeframe_context_targets(entry_timeframe):
        target_candles = payload.context_candles.get(target)
        if not target_candles:
            target_candles = resample_candles(payload.candles, target)
        if target_candles:
            candles_by_timeframe[target] = target_candles

    return score_cascade(candles_by_timeframe, entry_timeframe=entry_timeframe)


def _primary_direction(
    features: MarketFeaturesV2,
    scores: StrategyScoresV2,
) -> DirectionV22:
    quality = (
        22.0 <= features.adx_14 <= 52.0
        and 0.18 <= features.efficiency_ratio_20 <= 0.72
        and abs(features.trend_gap_percent) >= 0.004
        and abs(features.ema_gap_percent) >= 0.002
    )
    if not quality:
        return "NONE"

    bullish = (
        scores.trend >= 0.45
        and features.close > features.sma_20 > features.sma_50
        and features.ema_12 > features.ema_26
        and features.sma_20_slope_percent > 0.001
        and features.plus_di_14 >= features.minus_di_14 + 3.0
        and 48.0 <= features.rsi_14 <= 66.0
    )
    bearish = (
        scores.trend <= -0.45
        and features.close < features.sma_20 < features.sma_50
        and features.ema_12 < features.ema_26
        and features.sma_20_slope_percent < -0.001
        and features.minus_di_14 >= features.plus_di_14 + 3.0
        and 34.0 <= features.rsi_14 <= 52.0
    )
    if bullish:
        return "BUY"
    if bearish:
        return "SELL"
    return "NONE"


def _close_location(candle: Candle) -> float:
    size = candle.high - candle.low
    return 0.5 if size <= 0.0 else (candle.close - candle.low) / size


def _previous_ema(candles: list[Candle], period: int) -> float:
    closes = [candle.close for candle in candles]
    return exponential_moving_average(closes, period)


def _pullback_reclaim(
    candles: list[Candle],
    features: MarketFeaturesV2,
    direction: DirectionV22,
) -> tuple[bool, float]:
    if len(candles) < 60 or direction == "NONE" or features.atr_14 <= 0.0:
        return False, 0.0

    ordered = sorted(candles, key=lambda item: item.timestamp)
    latest = ordered[-1]
    previous = ordered[-2]
    ema12_previous = _previous_ema(ordered[:-1], 12)
    ema26_previous = _previous_ema(ordered[:-1], 26)
    latest_range_atr = (latest.high - latest.low) / features.atr_14
    distance_ema26 = abs(latest.close - features.ema_26) / features.atr_14
    close_location = _close_location(latest)

    if latest_range_atr > 1.55 or distance_ema26 > 0.95:
        return False, 0.0

    if direction == "BUY":
        touched = min(previous.low, latest.low) <= ema26_previous + 0.18 * features.atr_14
        reclaimed = previous.close <= ema12_previous + 0.08 * features.atr_14
        confirmation = (
            latest.close > features.ema_12
            and latest.close > previous.high
            and latest.close > latest.open
            and features.bullish_body_ratio >= 0.28
            and close_location >= 0.64
            and 50.0 <= features.rsi_14 <= 63.5
        )
    else:
        touched = max(previous.high, latest.high) >= ema26_previous - 0.18 * features.atr_14
        reclaimed = previous.close >= ema12_previous - 0.08 * features.atr_14
        confirmation = (
            latest.close < features.ema_12
            and latest.close < previous.low
            and latest.close < latest.open
            and features.bullish_body_ratio <= -0.28
            and close_location <= 0.36
            and 36.5 <= features.rsi_14 <= 50.0
        )

    passed = touched and reclaimed and confirmation
    if not passed:
        return False, 0.0

    body_quality = min(1.0, abs(features.bullish_body_ratio) / 0.65)
    distance_quality = max(0.0, 1.0 - distance_ema26 / 0.95)
    range_quality = max(0.0, 1.0 - max(0.0, latest_range_atr - 0.75) / 0.80)
    quality = 0.42 + 0.24 * body_quality + 0.20 * distance_quality + 0.14 * range_quality
    return True, round(min(1.0, quality), 4)


def _breakout_retest(
    candles: list[Candle],
    features: MarketFeaturesV2,
    direction: DirectionV22,
) -> tuple[bool, float]:
    if len(candles) < 80 or direction == "NONE" or features.atr_14 <= 0.0:
        return False, 0.0

    ordered = sorted(candles, key=lambda item: item.timestamp)
    latest = ordered[-1]
    lookback = ordered[-34:-5]
    breakout_window = ordered[-5:-1]
    if len(lookback) < 20 or not breakout_window:
        return False, 0.0

    range_high = max(candle.high for candle in lookback)
    range_low = min(candle.low for candle in lookback)
    latest_range_atr = (latest.high - latest.low) / features.atr_14
    if latest_range_atr > 1.45:
        return False, 0.0

    close_location = _close_location(latest)
    if direction == "BUY":
        broke = any(candle.close > range_high + 0.05 * features.atr_14 for candle in breakout_window)
        retested = latest.low <= range_high + 0.20 * features.atr_14
        confirmed = (
            latest.close > range_high
            and latest.close > latest.open
            and latest.close > ordered[-2].close
            and features.bullish_body_ratio >= 0.22
            and close_location >= 0.62
            and features.volume_ratio_20 >= 0.85
        )
        distance = max(0.0, latest.close - range_high) / features.atr_14
    else:
        broke = any(candle.close < range_low - 0.05 * features.atr_14 for candle in breakout_window)
        retested = latest.high >= range_low - 0.20 * features.atr_14
        confirmed = (
            latest.close < range_low
            and latest.close < latest.open
            and latest.close < ordered[-2].close
            and features.bullish_body_ratio <= -0.22
            and close_location <= 0.38
            and features.volume_ratio_20 >= 0.85
        )
        distance = max(0.0, range_low - latest.close) / features.atr_14

    if not (broke and retested and confirmed and distance <= 0.65):
        return False, 0.0

    body_quality = min(1.0, abs(features.bullish_body_ratio) / 0.60)
    distance_quality = max(0.0, 1.0 - distance / 0.65)
    volume_quality = min(1.0, features.volume_ratio_20 / 1.30)
    quality = 0.40 + 0.22 * body_quality + 0.22 * distance_quality + 0.16 * volume_quality
    return True, round(min(1.0, quality), 4)


def _setup_detection(
    candles: list[Candle],
    features: MarketFeaturesV2,
    direction: DirectionV22,
) -> tuple[EntrySetupV22, float]:
    pullback, pullback_quality = _pullback_reclaim(candles, features, direction)
    retest, retest_quality = _breakout_retest(candles, features, direction)
    if pullback and (not retest or pullback_quality >= retest_quality):
        return "PULLBACK_RECLAIM", pullback_quality
    if retest:
        return "BREAKOUT_RETEST", retest_quality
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
    direction: DirectionV22,
    setup: EntrySetupV22,
    setup_quality: float,
    scores: StrategyScoresV2,
    alignment: float,
    features: MarketFeaturesV2,
    session_passed: bool,
    spread_passed: bool | None,
) -> float:
    if direction == "NONE" or setup == "NONE" or regime != "TRENDING":
        return round(min(69.0, 42.0 + min(1.0, abs(scores.combined)) * 20.0), 2)

    value = 57.0
    value += min(1.0, max(0.0, (features.adx_14 - 20.0) / 25.0)) * 8.0
    value += min(1.0, abs(alignment)) * 8.0
    value += setup_quality * 12.0
    value += scores.directional_agreement * 6.0
    value += min(1.0, abs(scores.trend)) * 5.0
    if setup == "PULLBACK_RECLAIM":
        value += 2.0
    if not session_passed:
        value -= 25.0
    if spread_passed is False:
        value -= 30.0
    return round(max(0.0, min(95.0, value)), 2)


def analyze_market_v22(payload: AIAnalysisRequest) -> StrategySignalV22:
    ordered = sorted(payload.candles, key=lambda candle: candle.timestamp)
    features = build_features_v2(ordered)
    profile = instrument_profile(payload.symbol)
    regime = classify_market_regime(features, profile)

    raw_context_scores, context_used = _context_scores(payload)
    targets = timeframe_context_targets(payload.timeframe)
    context_direction, alignment, context_complete = _context_direction(raw_context_scores, targets)
    cascade = _cascade_result(payload)

    scores = score_strategy_v2(
        features=features,
        profile=profile,
        regime=regime,
        higher_timeframe_score=alignment,
    )
    primary_direction = _primary_direction(features, scores)
    candidate: DirectionV22 = (
        primary_direction
        if primary_direction != "NONE" and primary_direction == context_direction
        else "NONE"
    )
    setup, setup_quality = _setup_detection(ordered, features, candidate)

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
        rejection_codes.append("NO_RECLAIM_OR_RETEST")
    if not session_passed:
        rejection_codes.append("SESSION_BLOCKED")
    if spread_passed is False:
        rejection_codes.append("SPREAD_TOO_HIGH")

    confidence = _confidence(
        regime=regime,
        direction=candidate,
        setup=setup,
        setup_quality=setup_quality,
        scores=scores,
        alignment=alignment,
        features=features,
        session_passed=session_passed,
        spread_passed=spread_passed,
    )
    hard_gates = not rejection_codes
    threshold_passed = hard_gates and confidence >= payload.minimum_confidence
    if hard_gates and not threshold_passed:
        rejection_codes.append("CONFIDENCE_BELOW_THRESHOLD")

    decision: DecisionV22 = candidate if threshold_passed and candidate in {"BUY", "SELL"} else "HOLD"
    stop_floor = 1.20 if profile.instrument_type == "FOREX" else 1.35
    stop_ceiling = 1.90 if profile.instrument_type == "FOREX" else 2.40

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
    reasons = [
        f"Market regime: {regime}.",
        f"Primary direction: {primary_direction}.",
        f"Higher-timeframe direction: {context_direction} ({alignment:.3f}).",
        f"Entry setup: {setup}.",
        f"Session {effective_session}: {'passed' if session_passed else 'blocked'}.",
        f"Cascade (observed only): {cascade.direction} "
        f"(confidence={cascade.confidence:.3f}"
        + (
            f", blocked by {cascade.blocking_timeframe}"
            if cascade.blocking_timeframe
            else ""
        )
        + ").",
    ]
    if decision == "HOLD":
        reasons.append("V2.2 research gates rejected the trade.")

    learning_snapshot: dict[str, object] = {
        "engine_version": ENGINE_VERSION,
        "symbol": payload.symbol,
        "timeframe": payload.timeframe,
        "instrument_type": profile.instrument_type,
        "market_regime": regime,
        "candidate_direction": candidate,
        "decision": decision,
        "entry_setup": setup,
        "confidence": confidence,
        "context_scores": raw_context_scores,
        "higher_timeframe_alignment": alignment,
        "cascade_direction": cascade.direction,
        "cascade_confidence": cascade.confidence,
        "cascade_role_scores": {
            tf: role.score for tf, role in cascade.role_scores.items()
        },
        "cascade_blocking_timeframe": cascade.blocking_timeframe,
        "session": effective_session,
        "spread_passed": spread_passed,
        "rejection_codes": rejection_codes,
        "generated_from_completed_candle_at": latest_timestamp.isoformat(),
    }

    return StrategySignalV22(
        symbol=payload.symbol,
        timeframe=payload.timeframe,
        instrument_type=profile.instrument_type,
        market_regime=regime,
        decision=decision,
        candidate_direction=candidate,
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
            "V2.2 is an unapproved research candidate, not a profitable-system claim.",
            "It does not retrain or modify itself automatically.",
        ],
        learning_snapshot=learning_snapshot,
        cascade_direction=cascade.direction,
        cascade_confidence=cascade.confidence,
        cascade_blocking_timeframe=cascade.blocking_timeframe,
        cascade_reasons=cascade.reasons,
    )
