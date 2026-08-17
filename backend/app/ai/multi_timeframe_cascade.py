"""Full D1 -> H4 -> H1 -> M15 -> M5 timeframe-cascade confluence scoring.

decision_engine_v22 already scores a two-level "context" (the one or two
timeframes immediately above the primary) via light_trend_score and blocks
a trade only when the nearest higher timeframe actively opposes it. This
module generalizes that same top-down-gate idea to the full five-role
cascade the platform's trading pipeline is meant to use:

    D1  -> macro_bias   (is the pair broadly bullish or bearish)
    H4  -> trend        (the tradeable trend within that macro bias)
    H1  -> structure     (does recent structure support the trend)
    M15 -> setup         (is a setup forming)
    M5  -> entry          (the actual trigger direction)

A trade direction only survives the cascade if every higher role that has
data available is not actively opposing the entry-timeframe direction.
Roles the caller didn't supply candles for are skipped, not treated as a
block - this module only judges what it was given.

This is intentionally free-standing: nothing in the live decision path
(decision_engine_v22.py or the strategies under ai_trading_engine/) calls
it yet, so wiring it in is a deliberate integration step, not a side
effect of adding this file.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.ai.feature_engine_v2 import light_trend_score
from app.schemas.ai_analysis import Candle

CascadeDirection = Literal["BUY", "SELL", "NONE"]

# Highest to lowest timeframe - the order the gate is walked in.
CASCADE_ORDER: tuple[str, ...] = ("D1", "H4", "H1", "M15", "M5")

CASCADE_ROLES: dict[str, str] = {
    "D1": "macro_bias",
    "H4": "trend",
    "H1": "structure",
    "M15": "setup",
    "M5": "entry",
}

# light_trend_score ranges roughly -1..1. Scores inside +/-NEUTRAL_BAND are
# treated as "no strong opinion" rather than opposition, matching the
# tolerance decision_engine_v22's two-level gate already uses.
NEUTRAL_BAND = 0.15
ENTRY_TRIGGER_THRESHOLD = 0.2


@dataclass(frozen=True, slots=True)
class RoleScore:
    timeframe: str
    role: str
    score: float


@dataclass(frozen=True, slots=True)
class CascadeResult:
    direction: CascadeDirection
    confidence: float
    role_scores: dict[str, RoleScore]
    blocking_timeframe: str | None
    reasons: list[str] = field(default_factory=list)


def _direction_of(score: float) -> CascadeDirection:
    if score >= ENTRY_TRIGGER_THRESHOLD:
        return "BUY"
    if score <= -ENTRY_TRIGGER_THRESHOLD:
        return "SELL"
    return "NONE"


def _opposes(score: float, direction: CascadeDirection) -> bool:
    if direction == "BUY":
        return score <= -NEUTRAL_BAND
    if direction == "SELL":
        return score >= NEUTRAL_BAND
    return False


def _agrees(score: float, direction: CascadeDirection) -> bool:
    if direction == "BUY":
        return score >= NEUTRAL_BAND
    if direction == "SELL":
        return score <= -NEUTRAL_BAND
    return False


def score_cascade(
    candles_by_timeframe: dict[str, list[Candle]],
    entry_timeframe: str = "M5",
) -> CascadeResult:
    if entry_timeframe not in CASCADE_ROLES:
        raise ValueError(f"Unsupported entry timeframe: {entry_timeframe}")

    role_scores: dict[str, RoleScore] = {}
    for timeframe in CASCADE_ORDER:
        candles = candles_by_timeframe.get(timeframe)
        if not candles:
            continue
        score = light_trend_score(candles)
        if score is None:
            continue
        role_scores[timeframe] = RoleScore(
            timeframe=timeframe, role=CASCADE_ROLES[timeframe], score=round(score, 4)
        )

    entry = role_scores.get(entry_timeframe)
    if entry is None:
        return CascadeResult(
            direction="NONE",
            confidence=0.0,
            role_scores=role_scores,
            blocking_timeframe=None,
            reasons=[f"no usable {entry_timeframe} candles to derive an entry direction"],
        )

    direction = _direction_of(entry.score)
    if direction == "NONE":
        return CascadeResult(
            direction="NONE",
            confidence=0.0,
            role_scores=role_scores,
            blocking_timeframe=None,
            reasons=[f"{entry_timeframe} entry score {entry.score} is inside the neutral band"],
        )

    higher_timeframes = [
        tf for tf in CASCADE_ORDER
        if tf != entry_timeframe and CASCADE_ORDER.index(tf) < CASCADE_ORDER.index(entry_timeframe)
    ]
    higher_present = [role_scores[tf] for tf in higher_timeframes if tf in role_scores]

    for role in higher_present:
        if _opposes(role.score, direction):
            return CascadeResult(
                direction="NONE",
                confidence=0.0,
                role_scores=role_scores,
                blocking_timeframe=role.timeframe,
                reasons=[
                    f"{role.timeframe} {role.role} (score={role.score}) opposes the "
                    f"{entry_timeframe} {direction} entry direction"
                ],
            )

    agreeing = [role for role in higher_present if _agrees(role.score, direction)]
    agreement_ratio = (len(agreeing) / len(higher_present)) if higher_present else 0.0
    # Base confidence from the entry trigger's own strength, boosted by how
    # much of the higher-timeframe cascade actively agrees rather than just
    # failing to oppose.
    confidence = min(1.0, 0.35 + 0.35 * min(abs(entry.score), 1.0) + 0.3 * agreement_ratio)

    reasons = [
        f"{entry_timeframe} entry score {entry.score} triggers {direction}",
        *(
            f"{role.role} {role.timeframe} agrees (score={role.score})"
            for role in agreeing
        ),
    ]
    non_opposing_neutral = [
        role for role in higher_present
        if role not in agreeing
    ]
    reasons.extend(
        f"{role.role} {role.timeframe} is neutral (score={role.score}), not blocking"
        for role in non_opposing_neutral
    )

    return CascadeResult(
        direction=direction,
        confidence=round(confidence, 4),
        role_scores=role_scores,
        blocking_timeframe=None,
        reasons=reasons,
    )
