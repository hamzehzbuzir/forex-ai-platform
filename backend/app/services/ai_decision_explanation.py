from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(
    frozen=True,
    slots=True,
)
class DecisionExplanation:

    decision_type: str

    reason_code: str

    title: str

    ai_action: str

    passed_checks: tuple[str, ...]
    failed_checks: tuple[str, ...]

    waiting_for: str | None = None

    entry_reason: str | None = None
    sl_reason: str | None = None
    tp_reason: str | None = None

    trap_state: str | None = None
    entry_quality: str | None = None
    target_basis: str | None = None

    structural_invalidation: float | None = None


    def to_dict(
        self,
    ) -> dict[str, Any]:

        return {
            "decision_type": self.decision_type,
            "reason_code": self.reason_code,
            "title": self.title,
            "ai_action": self.ai_action,

            "passed_checks": list(
                self.passed_checks
            ),

            "failed_checks": list(
                self.failed_checks
            ),

            "waiting_for": self.waiting_for,

            "entry_reason": self.entry_reason,
            "sl_reason": self.sl_reason,
            "tp_reason": self.tp_reason,

            "trap_state": self.trap_state,
            "entry_quality": self.entry_quality,
            "target_basis": self.target_basis,

            "structural_invalidation": (
                self.structural_invalidation
            ),
        }


def rejected_explanation(
    *,
    reason_code: str,
    strategy: str,
    direction: str,

    trap_state: str | None = None,
    entry_quality: str | None = None,
    target_basis: str | None = None,
    structural_invalidation: float | None = None,
) -> DecisionExplanation:

    reason = (
        str(
            reason_code
        )
        .strip()
        .upper()
    )


    # ==================================================
    # BREAKOUT / RETEST
    # ==================================================

    if reason == "WAIT_FOR_RETEST":

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="Breakout confirmed - waiting for retest",
            ai_action="WAIT",

            passed_checks=(
                "Directional breakout setup detected",
                "Price closed beyond the breakout structure",
                "Initial breakout validation passed",
            ),

            failed_checks=(
                "Valid structure retest not confirmed yet",
            ),

            waiting_for=(
                "Price must retest the broken structure, "
                "hold on the correct side, and confirm "
                "continuation before entry."
            ),

            trap_state=trap_state,
            entry_quality="WAITING",
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    if reason == "FAKE_BREAKOUT":

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="Fake breakout detected",
            ai_action="NO_TRADE",

            passed_checks=(
                "Price tested or moved beyond the structure",
            ),

            failed_checks=(
                "Breakout failed to hold outside structure",
                "Price closed back into the prior zone",
            ),

            waiting_for=(
                "A new valid setup with a confirmed "
                "breakout and stable structure is required."
            ),

            trap_state=(
                trap_state
                or "FAKE_BREAKOUT"
            ),

            entry_quality="REJECTED",
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    if reason == "NO_CONFIRMED_BREAKOUT":

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="Breakout not confirmed",
            ai_action="WAIT",

            passed_checks=(
                "Breakout area identified",
            ),

            failed_checks=(
                "No valid candle close confirmed outside structure",
            ),

            waiting_for=(
                "A completed candle must confirm the "
                "breakout before the setup can continue."
            ),

            trap_state=trap_state,
            entry_quality="WAITING",
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    # ==================================================
    # STRUCTURAL STOP
    # ==================================================

    if reason == "STOP_TOO_FAR_WAIT_OR_REJECT":

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="Structural stop is too far from entry",
            ai_action="WAIT",

            passed_checks=(
                "Directional setup detected",
                "Structural invalidation area found",
            ),

            failed_checks=(
                "Required structural stop is too far from current entry",
            ),

            waiting_for=(
                "A better entry closer to the structural "
                "invalidation point is required. "
                "The stop will not be widened or forced."
            ),

            sl_reason=(
                "The correct structural invalidation "
                "exists but is too far from entry."
            ),

            trap_state=trap_state,
            entry_quality="WAITING",
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    if reason == "NO_STRUCTURAL_INVALIDATION":

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="No reliable structural stop found",
            ai_action="NO_TRADE",

            passed_checks=(
                "Directional setup detected",
            ),

            failed_checks=(
                "No reliable market invalidation point found for stop loss",
            ),

            waiting_for=(
                "Market structure must form a clear "
                "invalidation level before entry."
            ),

            sl_reason=(
                "AI could not identify a valid structural "
                "location for the stop loss."
            ),

            trap_state=trap_state,
            entry_quality="REJECTED",
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    # ==================================================
    # TARGET
    # ==================================================

    if reason == "NO_REAL_MARKET_TARGET":

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="No reliable market target found",
            ai_action="NO_TRADE",

            passed_checks=(
                "Directional setup detected",
                "Structural invalidation identified",
            ),

            failed_checks=(
                "No reliable strategy-specific market target found",
            ),

            waiting_for=(
                "A valid opposing structure, mean, "
                "liquidity target, or breakout objective "
                "must become available."
            ),

            tp_reason=(
                "No real market structure currently "
                "supports a valid take-profit target."
            ),

            trap_state=trap_state,
            entry_quality=entry_quality,
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    # ==================================================
    # SPREAD
    # ==================================================

    if reason in {
        "SPREAD_TOO_LARGE",
        "SPREAD_TOO_LARGE_VS_STOP",
    }:

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="Trading spread is too expensive",
            ai_action="WAIT",

            passed_checks=(
                "Directional setup detected",
            ),

            failed_checks=(
                "Current spread is too large for this structural setup",
            ),

            waiting_for=(
                "Spread must return to an acceptable "
                "level before entry."
            ),

            trap_state=trap_state,
            entry_quality="WAITING",
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    # ==================================================
    # INVALID GEOMETRY
    # ==================================================

    if reason in {
        "INVALID_GEOMETRY",
        "INVALID_DISTANCE",
    }:

        return DecisionExplanation(
            decision_type="REJECTED",
            reason_code=reason,
            title="Entry / SL / TP structure is invalid",
            ai_action="NO_TRADE",

            passed_checks=(
                "Strategy produced a directional setup",
            ),

            failed_checks=(
                "Entry, stop loss and target geometry is not valid",
            ),

            waiting_for=(
                "A new setup with valid structural "
                "entry, stop and target geometry."
            ),

            trap_state=trap_state,
            entry_quality="REJECTED",
            target_basis=target_basis,

            structural_invalidation=(
                structural_invalidation
            ),
        )


    # ==================================================
    # GENERIC SAFE FALLBACK
    # ==================================================

    return DecisionExplanation(
        decision_type="REJECTED",
        reason_code=reason or "REJECTED",
        title="Setup rejected by safety validation",
        ai_action="NO_TRADE",

        passed_checks=(
            "Directional strategy setup was evaluated",
        ),

        failed_checks=(
            reason or "Safety validation failed",
        ),

        waiting_for=(
            "A future setup must pass all required "
            "strategy, structure and risk checks."
        ),

        trap_state=trap_state,
        entry_quality=entry_quality,
        target_basis=target_basis,

        structural_invalidation=(
            structural_invalidation
        ),
    )


def executed_explanation(
    *,
    strategy: str,
    direction: str,

    setup_reason: str | None,

    sl_reason: str,
    tp_reason: str,

    trap_state: str | None = None,
    entry_quality: str | None = None,
    target_basis: str | None = None,
    structural_invalidation: float | None = None,

    additional_passed_checks: tuple[str, ...] = (),
) -> DecisionExplanation:

    passed = [
        "Directional strategy setup confirmed",
        "Precision structural validation passed",
        "Structural stop loss approved",
        "Strategy-specific market target approved",
        "Spread validation passed",
        "Risk validation passed",
    ]


    if trap_state == "LIQUIDITY_SWEEP_CONFIRMED":

        passed.append(
            "Liquidity sweep confirmed"
        )


    passed.extend(
        additional_passed_checks
    )


    return DecisionExplanation(
        decision_type="EXECUTED",
        reason_code="PRECISION_PLAN_OK",
        title="AI entry approved",
        ai_action=(
            "ENTER_LONG"
            if str(direction).lower()
            in {"long", "buy"}
            else "ENTER_SHORT"
        ),

        passed_checks=tuple(
            passed
        ),

        failed_checks=(),

        waiting_for=None,

        entry_reason=(
            setup_reason
            or f"{strategy} setup confirmed"
        ),

        sl_reason=sl_reason,
        tp_reason=tp_reason,

        trap_state=trap_state,
        entry_quality=entry_quality,
        target_basis=target_basis,

        structural_invalidation=(
            structural_invalidation
        ),
    )
