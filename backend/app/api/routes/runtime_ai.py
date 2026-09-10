from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DatabaseSession
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_signal_evaluation import AISignalEvaluation
from app.models.ai_trade_decision import AITradeDecision
from app.models.mt5_account import MT5Account


def _decision_explanation_from_snapshot(
    snapshot,
):
    """
    Read explainability metadata only if it was
    genuinely persisted by the decision engine.

    IMPORTANT:
    - No fake explanations.
    - No generated fallback reasons.
    - Old decisions remain explanation=None.
    """

    if not isinstance(
        snapshot,
        dict,
    ):
        return None


    explanation = (
        snapshot.get(
            "decision_explanation"
        )
    )


    if not isinstance(
        explanation,
        dict,
    ):
        return None


    passed_checks = (
        explanation.get(
            "passed_checks"
        )
    )

    failed_checks = (
        explanation.get(
            "failed_checks"
        )
    )


    if not isinstance(
        passed_checks,
        list,
    ):
        passed_checks = []


    if not isinstance(
        failed_checks,
        list,
    ):
        failed_checks = []


    return {
        "decision_type": (
            explanation.get(
                "decision_type"
            )
        ),

        "reason_code": (
            explanation.get(
                "reason_code"
            )
        ),

        "title": (
            explanation.get(
                "title"
            )
        ),

        "ai_action": (
            explanation.get(
                "ai_action"
            )
        ),

        "passed_checks": (
            passed_checks
        ),

        "failed_checks": (
            failed_checks
        ),

        "waiting_for": (
            explanation.get(
                "waiting_for"
            )
        ),

        "entry_reason": (
            explanation.get(
                "entry_reason"
            )
        ),

        "sl_reason": (
            explanation.get(
                "sl_reason"
            )
        ),

        "tp_reason": (
            explanation.get(
                "tp_reason"
            )
        ),

        "trap_state": (
            explanation.get(
                "trap_state"
            )
        ),

        "entry_quality": (
            explanation.get(
                "entry_quality"
            )
        ),

        "target_basis": (
            explanation.get(
                "target_basis"
            )
        ),

        "structural_invalidation": (
            explanation.get(
                "structural_invalidation"
            )
        ),
    }



def _post_trade_diagnosis_from_analysis(
    analysis,
):
    """
    Expose only genuinely persisted post-trade diagnosis.

    IMPORTANT:
    - No fake WHY WIN / WHY LOSS.
    - No generated historical fallback.
    - Missing or malformed diagnosis -> None.
    """

    if not isinstance(
        analysis,
        dict,
    ):
        return None


    diagnosis = analysis.get(
        "diagnosis"
    )


    if not isinstance(
        diagnosis,
        dict,
    ):
        return None


    observations = diagnosis.get(
        "observations"
    )

    cautions = diagnosis.get(
        "cautions"
    )


    if not isinstance(
        observations,
        list,
    ):
        observations = []


    if not isinstance(
        cautions,
        list,
    ):
        cautions = []


    return {
        "result": (
            diagnosis.get(
                "result"
            )
        ),

        "primary_cause": (
            diagnosis.get(
                "primary_cause"
            )
        ),

        "title": (
            diagnosis.get(
                "title"
            )
        ),

        "observations": (
            observations
        ),

        "cautions": (
            cautions
        ),

        "direction_quality": (
            diagnosis.get(
                "direction_quality"
            )
        ),

        "entry_quality": (
            diagnosis.get(
                "entry_quality"
            )
        ),

        "sl_quality": (
            diagnosis.get(
                "sl_quality"
            )
        ),

        "target_quality": (
            diagnosis.get(
                "target_quality"
            )
        ),

        "trade_management_quality": (
            diagnosis.get(
                "trade_management_quality"
            )
        ),

        "exit_reason": (
            diagnosis.get(
                "exit_reason"
            )
        ),

        "mae_r": (
            diagnosis.get(
                "mae_r"
            )
        ),

        "mfe_r": (
            diagnosis.get(
                "mfe_r"
            )
        ),

        "max_adverse_percent_of_risk": (
            diagnosis.get(
                "max_adverse_percent_of_risk"
            )
        ),

        "max_target_progress_percent": (
            diagnosis.get(
                "max_target_progress_percent"
            )
        ),

        "diagnostic_confidence": (
            diagnosis.get(
                "diagnostic_confidence"
            )
        ),

        "ai_lesson": (
            diagnosis.get(
                "ai_lesson"
            )
        ),
    }


router = APIRouter(
    prefix="/ai",
    tags=["AI Trading"],
)


@router.get(
    "/mt5-accounts/{account_id}/runtime-decisions"
)
async def runtime_decisions(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
):
    account_result = await db.execute(
        select(MT5Account).where(
            MT5Account.id == account_id,
            MT5Account.user_id == current_user.id,
        )
    )

    account = account_result.scalar_one_or_none()

    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="MT5 account not found.",
        )


    decision_result = await db.execute(
        select(AITradeDecision)
        .where(
            AITradeDecision.user_id == current_user.id,
            AITradeDecision.account_id == account.id,
        )
        .order_by(
            AITradeDecision.decision_at.desc()
        )
        .limit(100)
    )

    decisions = list(
        decision_result.scalars().all()
    )


    learning_result = await db.execute(
        select(AILearningSample).where(
            AILearningSample.user_id == current_user.id,
            AILearningSample.account_id == account.id,
        )
    )

    learning_rows = list(
        learning_result.scalars().all()
    )

    learning_by_decision = {
        row.decision_id: row
        for row in learning_rows
    }


    signals = []

    for decision in decisions:
        learning = learning_by_decision.get(
            decision.id
        )

        signals.append(
            {
                "id": str(decision.id),
                "symbol": decision.symbol,
                "timeframe": decision.timeframe,
                "strategy": decision.strategy,
                "session": decision.session,
                "market_regime": decision.market_regime,
                "direction": decision.direction,
                "status": decision.status,

                "strategy_raw_score": (
                    float(decision.strategy_raw_score)
                    if decision.strategy_raw_score is not None
                    else None
                ),

                "model_confidence": (
                    float(decision.model_confidence)
                    if decision.model_confidence is not None
                    else None
                ),

                "final_confidence": (
                    float(decision.final_confidence)
                    if decision.final_confidence is not None
                    else None
                ),

                "entry_price": (
                    float(decision.entry_price)
                    if decision.entry_price is not None
                    else None
                ),

                "stop_loss": (
                    float(decision.stop_loss)
                    if decision.stop_loss is not None
                    else None
                ),

                "take_profit": (
                    float(decision.take_profit)
                    if decision.take_profit is not None
                    else None
                ),

                "risk_reward": (
                    float(decision.risk_reward)
                    if decision.risk_reward is not None
                    else None
                ),

                "risk_percent": (
                    float(decision.risk_percent)
                    if decision.risk_percent is not None
                    else None
                ),

                "lot_size": (
                    float(decision.lot_size)
                    if decision.lot_size is not None
                    else None
                ),

                "mt5_order_ticket": (
                    decision.mt5_order_ticket
                ),

                "mt5_position_ticket": (
                    decision.mt5_position_ticket
                ),

                "setup_reason": (
                    decision.setup_reason
                ),

                "explanation": (
                    _decision_explanation_from_snapshot(
                        decision.feature_snapshot
                    )
                ),

                "decision_at": (
                    decision.decision_at
                ),

                "result": (
                    learning.result
                    if learning is not None
                    else None
                ),

                "net_profit": (
                    float(learning.net_profit)
                    if (
                        learning is not None
                        and learning.net_profit is not None
                    )
                    else None
                ),

                "closed_at": (
                    learning.closed_at
                    if learning is not None
                    else None
                ),


                # ==========================================
                # POST-TRADE LEARNING DATA
                #
                # These fields come only from the durable
                # AILearningSample linked to this decision.
                # ==========================================

                "exit_price": (
                    float(
                        learning.exit_price
                    )
                    if (
                        learning is not None
                        and learning.exit_price
                        is not None
                    )
                    else None
                ),

                "holding_seconds": (
                    learning.holding_seconds
                    if learning is not None
                    else None
                ),

                # MAE / MFE are normalized R-multiples
                # when produced by Observed MAE/MFE V1.
                "mae": (
                    float(
                        learning.mae
                    )
                    if (
                        learning is not None
                        and learning.mae
                        is not None
                    )
                    else None
                ),

                "mfe": (
                    float(
                        learning.mfe
                    )
                    if (
                        learning is not None
                        and learning.mfe
                        is not None
                    )
                    else None
                ),

                "exit_reason": (
                    learning.exit_reason
                    if learning is not None
                    else None
                ),

                "why_win": (
                    learning.why_win
                    if learning is not None
                    else None
                ),

                "why_loss": (
                    learning.why_loss
                    if learning is not None
                    else None
                ),

                "learning_status": (
                    learning.learning_status
                    if learning is not None
                    else None
                ),

                "post_trade_analysis": (
                    learning.post_trade_analysis
                    if learning is not None
                    else None
                ),

                "post_trade_diagnosis": (
                    _post_trade_diagnosis_from_analysis(
                        learning.post_trade_analysis
                    )
                    if learning is not None
                    else None
                ),
            }
        )


    def normalized_status(row):
        return str(
            row["status"] or ""
        ).upper()


    executed = sum(
        1
        for row in signals
        if (
            row["mt5_order_ticket"] is not None
            or row["mt5_position_ticket"] is not None
        )
    )

    open_count = sum(
        1
        for row in signals
        if normalized_status(row)
        in {
            "OPEN",
            "PLACED",
            "PARTIAL",
        }
    )

    closed_count = sum(
        1
        for row in signals
        if normalized_status(row) == "CLOSED"
    )

    rejected = sum(
        1
        for row in signals
        if normalized_status(row)
        in {
            "ERROR",
            "REJECTED",
        }
    )

    approved = sum(
        1
        for row in signals
        if normalized_status(row)
        in {
            "OPEN",
            "PLACED",
            "PARTIAL",
            "CLOSED",
        }
    )


    return {
        "account_id": str(account.id),

        "mode": "DEMO_LEARNING",

        "confidence_gate_enabled": False,

        "historical_win_rate_gate_enabled": False,

        "counts": {
            "approved": approved,
            "rejected": rejected,
            "executed": executed,
            "open": open_count,
            "closed": closed_count,
        },

        "signals": signals,
    }


@router.get(
    "/mt5-accounts/{account_id}/signal-evaluations"
)
async def signal_evaluations(
    account_id: UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
    limit: int = 100,
):
    """Why the engine did or did not trade.

    ai_trade_decisions only ever held signals that reached order
    placement, so the far larger set - every signal a gate rejected -
    had no way to be seen outside a manual SQL query. This exposes it:
    counts per gate, counts per strategy, and the most recent
    individual rejections with their reasons.
    """

    account_result = await db.execute(
        select(MT5Account).where(
            MT5Account.id == account_id,
            MT5Account.user_id == current_user.id,
        )
    )

    account = account_result.scalar_one_or_none()

    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="MT5 account not found.",
        )

    by_outcome_result = await db.execute(
        select(
            AISignalEvaluation.outcome,
            func.count().label("total"),
        )
        .where(AISignalEvaluation.account_id == account.id)
        .group_by(AISignalEvaluation.outcome)
        .order_by(func.count().desc())
    )

    by_strategy_result = await db.execute(
        select(
            AISignalEvaluation.strategy,
            AISignalEvaluation.outcome,
            func.count().label("total"),
        )
        .where(AISignalEvaluation.account_id == account.id)
        .group_by(
            AISignalEvaluation.strategy,
            AISignalEvaluation.outcome,
        )
        .order_by(func.count().desc())
    )

    recent_result = await db.execute(
        select(AISignalEvaluation)
        .where(AISignalEvaluation.account_id == account.id)
        .order_by(AISignalEvaluation.evaluated_at.desc())
        .limit(max(1, min(int(limit), 500)))
    )

    by_outcome = [
        {"outcome": row.outcome, "count": int(row.total)}
        for row in by_outcome_result.all()
    ]

    by_strategy: dict[str, dict[str, int]] = {}
    for row in by_strategy_result.all():
        by_strategy.setdefault(row.strategy, {})[row.outcome] = int(row.total)

    total_signals = sum(item["count"] for item in by_outcome)
    accepted = next(
        (item["count"] for item in by_outcome if item["outcome"] == "ACCEPTED"),
        0,
    )

    recent = [
        {
            "id": str(row.id),
            "evaluated_at": (
                row.evaluated_at.isoformat() if row.evaluated_at else None
            ),
            "symbol": row.symbol,
            "strategy": row.strategy,
            "timeframe": row.timeframe,
            "direction": row.direction,
            "outcome": row.outcome,
            "reject_reason": row.reject_reason,
            "executed": bool(row.executed),
            "market_regime": row.market_regime,
            "session": row.session,
            "spread_price": (
                float(row.spread_price) if row.spread_price is not None else None
            ),
            "final_risk_reward": (
                float(row.final_risk_reward)
                if row.final_risk_reward is not None
                else None
            ),
        }
        for row in recent_result.scalars().all()
    ]

    return {
        "totals": {
            "signals": total_signals,
            "accepted": accepted,
            "rejected": total_signals - accepted,
        },
        "by_outcome": by_outcome,
        "by_strategy": by_strategy,
        "recent": recent,
    }
