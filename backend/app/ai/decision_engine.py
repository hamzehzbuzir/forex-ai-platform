from __future__ import annotations

from datetime import datetime, timezone

from app.ai.feature_engine_v2 import (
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
from app.schemas.ai_analysis import AIAnalysisRequest, AIAnalysisResponse, Candle

_ENGINE_VERSION = "AI_RULES_V2_REGIME_MTF"


def _context_alignment(payload: AIAnalysisRequest) -> tuple[float, list[str]]:
    scores: list[float] = []
    used: list[str] = []

    for target in timeframe_context_targets(payload.timeframe):
        candles = payload.context_candles.get(target)
        if not candles:
            candles = resample_candles(payload.candles, target)

        score = light_trend_score(candles)
        if score is not None:
            scores.append(score)
            used.append(target)

    if not scores:
        return 0.0, used

    # The nearest higher timeframe has a little more weight.
    if len(scores) == 1:
        return round(scores[0], 4), used
    return round(0.60 * scores[0] + 0.40 * scores[1], 4), used


def _spread_filter(
    *,
    payload: AIAnalysisRequest,
    atr: float,
    maximum_spread_atr_ratio: float,
) -> tuple[bool | None, float]:
    if payload.spread_points is None or payload.point_size is None:
        return None, 0.0

    spread_price = payload.spread_points * payload.point_size
    spread_atr_ratio = spread_price / atr if atr > 0.0 else 999.0
    passed = spread_atr_ratio <= maximum_spread_atr_ratio

    if payload.maximum_spread_points is not None:
        passed = passed and payload.spread_points <= payload.maximum_spread_points

    return passed, spread_atr_ratio


def _decision_threshold(regime: MarketRegime) -> float:
    if regime == "TRENDING":
        return 0.30
    if regime == "TRANSITIONAL":
        return 0.42
    return 1.10


def _raw_decision(
    *,
    scores: StrategyScoresV2,
    regime: MarketRegime,
    enable_regime_filter: bool,
) -> str:
    threshold = _decision_threshold(regime) if enable_regime_filter else 0.30
    if scores.combined >= threshold:
        return "BUY"
    if scores.combined <= -threshold:
        return "SELL"
    return "HOLD"


def _confidence(
    *,
    decision: str,
    scores: StrategyScoresV2,
    regime: MarketRegime,
    session_passed: bool,
    spread_passed: bool | None,
) -> float:
    if decision == "HOLD":
        directional_strength = abs(scores.combined)
        return round(min(69.0, 42.0 + directional_strength * 35.0), 2)

    confidence = 52.0
    confidence += abs(scores.combined) * 29.0
    confidence += scores.directional_agreement * 13.0

    if regime == "TRENDING":
        confidence += 5.0
    elif regime == "TRANSITIONAL":
        confidence -= 3.0
    else:
        confidence -= 14.0

    if abs(scores.higher_timeframe) >= 0.30:
        aligned = (
            decision == "BUY" and scores.higher_timeframe > 0.0
        ) or (
            decision == "SELL" and scores.higher_timeframe < 0.0
        )
        confidence += 4.0 if aligned else -12.0

    if not session_passed:
        confidence -= 20.0
    if spread_passed is False:
        confidence -= 25.0

    return round(max(0.0, min(96.0, confidence)), 2)


def _reasons(
    *,
    decision: str,
    regime: MarketRegime,
    scores: StrategyScoresV2,
    context_used: list[str],
    session_passed: bool,
    effective_session: str,
    spread_passed: bool | None,
) -> list[str]:
    reasons = [f"Market regime: {regime}."]

    if scores.trend >= 0.35:
        reasons.append("Bullish moving-average, slope, and directional-movement alignment.")
    elif scores.trend <= -0.35:
        reasons.append("Bearish moving-average, slope, and directional-movement alignment.")
    else:
        reasons.append("Primary-timeframe trend alignment is mixed.")

    if context_used:
        direction = "bullish" if scores.higher_timeframe > 0.0 else "bearish" if scores.higher_timeframe < 0.0 else "neutral"
        reasons.append(f"Higher-timeframe context ({', '.join(context_used)}) is {direction}.")
    else:
        reasons.append("No usable higher-timeframe context was available.")

    if scores.directional_agreement >= 0.75:
        reasons.append("Most strategy components agree on direction.")
    elif scores.directional_agreement < 0.50:
        reasons.append("Strategy components have weak directional agreement.")

    reasons.append(
        f"Session filter {effective_session}: {'passed' if session_passed else 'blocked'}."
    )

    if spread_passed is True:
        reasons.append("Spread is acceptable relative to current ATR.")
    elif spread_passed is False:
        reasons.append("Spread is too large relative to current ATR.")

    if decision == "HOLD":
        reasons.append("V2 safety filters did not approve a directional signal.")
    return reasons


def analyze_market(payload: AIAnalysisRequest) -> AIAnalysisResponse:
    features = build_features_v2(payload.candles)
    profile = instrument_profile(payload.symbol)
    regime = classify_market_regime(features, profile)
    higher_timeframe_score, context_used = _context_alignment(payload)

    scores = score_strategy_v2(
        features=features,
        profile=profile,
        regime=regime,
        higher_timeframe_score=higher_timeframe_score,
    )

    latest_timestamp = max(candle.timestamp for candle in payload.candles)
    session_passed, effective_session = session_allows(
        latest_timestamp,
        payload.session_filter,
        profile,
    )
    spread_passed, spread_atr_ratio = _spread_filter(
        payload=payload,
        atr=features.atr_14,
        maximum_spread_atr_ratio=profile.maximum_spread_atr_ratio,
    )

    decision = _raw_decision(
        scores=scores,
        regime=regime,
        enable_regime_filter=payload.enable_regime_filter,
    )

    # Safety gates can turn a directional calculation into HOLD.
    if not session_passed or spread_passed is False:
        decision = "HOLD"
    if abs(higher_timeframe_score) >= 0.30:
        if decision == "BUY" and higher_timeframe_score < 0.0:
            decision = "HOLD"
        elif decision == "SELL" and higher_timeframe_score > 0.0:
            decision = "HOLD"

    confidence = _confidence(
        decision=decision,
        scores=scores,
        regime=regime,
        session_passed=session_passed,
        spread_passed=spread_passed,
    )
    threshold_passed = (
        decision in {"BUY", "SELL"}
        and confidence >= payload.minimum_confidence
    )

    warnings = [
        "Analysis-only mode is active. No MT5 order will be placed.",
        "Strategy Engine V2 is rule-based and learning-ready, but it does not retrain itself yet.",
        "Every symbol must pass its own cost-aware backtest and walk-forward validation.",
    ]
    if regime in {"HIGH_VOLATILITY", "LOW_VOLATILITY", "RANGE"}:
        warnings.append(f"V2 blocked or reduced signals because the regime is {regime}.")

    indicators = {
        "close": round(features.close, 6),
        "sma_20": round(features.sma_20, 6),
        "sma_50": round(features.sma_50, 6),
        "ema_12": round(features.ema_12, 6),
        "ema_26": round(features.ema_26, 6),
        "rsi_14": round(features.rsi_14, 4),
        "atr_14": round(features.atr_14, 6),
        "atr_percent": round(features.atr_percent, 4),
        "adx_14": round(features.adx_14, 4),
        "plus_di_14": round(features.plus_di_14, 4),
        "minus_di_14": round(features.minus_di_14, 4),
        "efficiency_ratio_20": round(features.efficiency_ratio_20, 4),
        "bollinger_width_percent": round(features.bollinger_width_percent, 4),
        "spread_atr_ratio": round(spread_atr_ratio, 6),
    }

    strategy_scores = {
        "trend": scores.trend,
        "momentum": scores.momentum,
        "breakout": scores.breakout,
        "pullback": scores.pullback,
        "volatility_quality": scores.volatility_quality,
        "higher_timeframe": scores.higher_timeframe,
        "directional_agreement": scores.directional_agreement,
        "combined": scores.combined,
    }

    learning_snapshot = {
        "engine_version": _ENGINE_VERSION,
        "symbol": payload.symbol,
        "timeframe": payload.timeframe,
        "instrument_type": profile.instrument_type,
        "market_regime": regime,
        "decision": decision,
        "confidence": confidence,
        "threshold_passed": threshold_passed,
        "session": effective_session,
        "session_passed": session_passed,
        "spread_passed": spread_passed,
        "higher_timeframe_alignment": higher_timeframe_score,
        "combined_score": scores.combined,
        "generated_from_completed_candle_at": latest_timestamp.isoformat(),
    }

    return AIAnalysisResponse(
        symbol=payload.symbol,
        timeframe=payload.timeframe,
        decision=decision,
        confidence=confidence,
        minimum_confidence=payload.minimum_confidence,
        threshold_passed=threshold_passed,
        allowed_to_trade=False,
        mode="ANALYSIS_ONLY",
        engine_version=_ENGINE_VERSION,
        generated_at=datetime.now(timezone.utc),
        indicators=indicators,
        strategy_scores=strategy_scores,
        reasons=_reasons(
            decision=decision,
            regime=regime,
            scores=scores,
            context_used=context_used,
            session_passed=session_passed,
            effective_session=effective_session,
            spread_passed=spread_passed,
        ),
        warnings=warnings,
        candle_count=len(payload.candles),
        latest_candle_at=latest_timestamp,
        market_regime=regime,
        instrument_type=profile.instrument_type,
        higher_timeframe_alignment=higher_timeframe_score,
        context_timeframes_used=context_used,
        session_filter_passed=session_passed,
        spread_filter_passed=spread_passed,
        learning_ready=True,
        learning_snapshot=learning_snapshot,
    )
