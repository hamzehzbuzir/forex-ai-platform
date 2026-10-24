"""Admin view of Falcon's shadow opinions - what Jarvis reads to judge it.

The question these endpoints answer is the one that decides whether Falcon
ever gets a vote: on the candidates that actually traded, did the ones
Falcon would have TAKEn do better than the ones it would have SKIPped?
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import case, func, select

from app.api.deps import CurrentAdmin, DatabaseSession
from app.core.config import settings
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_shadow_opinion import AIShadowOpinion
from app.models.ai_trade_decision import AITradeDecision
from app.services.falcon_advisor import claude_spent_today_usd, falcon_enabled

router = APIRouter(
    prefix="/admin/falcon",
    tags=["Falcon"],
)


def _number(value: Any) -> float | None:
    return float(value) if value is not None else None


@router.get("/summary")
async def falcon_summary(
    _admin: CurrentAdmin,
    db: DatabaseSession,
    days: int = Query(default=30, ge=1, le=365),
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=days)

    verdict_rows = await db.execute(
        select(AIShadowOpinion.shadow_verdict, func.count())
        .where(AIShadowOpinion.created_at >= since)
        .group_by(AIShadowOpinion.shadow_verdict)
    )
    kronos_rows = await db.execute(
        select(AIShadowOpinion.kronos_status, func.count())
        .where(AIShadowOpinion.created_at >= since)
        .group_by(AIShadowOpinion.kronos_status)
    )
    claude_rows = await db.execute(
        select(AIShadowOpinion.claude_status, func.count())
        .where(AIShadowOpinion.created_at >= since)
        .group_by(AIShadowOpinion.claude_status)
    )

    # Realised results of the candidates that became trades, split by what
    # Falcon would have done with them.
    realised_rows = await db.execute(
        select(
            AIShadowOpinion.shadow_verdict,
            func.count(AILearningSample.id),
            func.count(case((AILearningSample.result == "WIN", 1))),
            func.coalesce(func.sum(AILearningSample.net_profit), 0),
        )
        .join(AILearningSample, AILearningSample.decision_id == AIShadowOpinion.decision_id)
        .where(AIShadowOpinion.created_at >= since)
        .group_by(AIShadowOpinion.shadow_verdict)
    )

    realised = {}
    for verdict, trades, wins, net in realised_rows.all():
        trades = int(trades or 0)
        wins = int(wins or 0)
        realised[verdict] = {
            "closed_trades": trades,
            "wins": wins,
            "win_rate": round(wins / trades, 4) if trades else None,
            "net_profit": float(net or 0),
        }

    spend_window = await db.execute(
        select(func.coalesce(func.sum(AIShadowOpinion.claude_cost_usd), 0)).where(
            AIShadowOpinion.created_at >= since
        )
    )

    # Falcon runs inside the trading runner (on the VPS), not in this API
    # process, so its live state is read from what it last wrote.
    async def latest_value(column: Any) -> Any:
        """Newest non-null value: most rows skip Kronos or Claude, so the
        single newest row often has no model recorded."""

        return (
            await db.execute(
                select(column)
                .where(column.is_not(None))
                .order_by(AIShadowOpinion.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    latest = (
        await db.execute(
            select(AIShadowOpinion.created_at, AIShadowOpinion.mode, AIShadowOpinion.context)
            .order_by(AIShadowOpinion.created_at.desc())
            .limit(1)
        )
    ).first()
    runner_config = ((latest.context or {}).get("falcon") if latest else None) or {}

    return {
        "window_days": days,
        "runner": {
            "last_opinion_at": latest.created_at.isoformat() if latest else None,
            "mode": latest.mode if latest else None,
            # the runner's own settings, as stored with its newest opinion
            "config": runner_config or None,
            "last_kronos_model": await latest_value(AIShadowOpinion.kronos_model),
            "last_claude_model": await latest_value(AIShadowOpinion.claude_model),
        },
        "by_shadow_verdict": dict(verdict_rows.all()),
        "by_kronos_status": dict(kronos_rows.all()),
        "by_claude_status": dict(claude_rows.all()),
        "realised_by_shadow_verdict": realised,
        "claude_spend": {
            "today_usd": float(await claude_spent_today_usd(db)),
            "window_usd": float(Decimal(str(spend_window.scalar_one() or 0))),
        },
        # This API process's own FALCON_* settings. They match the runner's
        # only if both were given the same environment.
        "api_process_config": {
            "mode": settings.falcon_mode,
            "enabled": falcon_enabled(),
            "claude_model": settings.falcon_claude_model,
            "claude_daily_budget_usd": settings.falcon_claude_daily_budget_usd,
        },
    }


@router.get("/opinions")
async def falcon_opinions(
    _admin: CurrentAdmin,
    db: DatabaseSession,
    limit: int = Query(default=100, ge=1, le=500),
    symbol: str | None = None,
    strategy: str | None = None,
) -> dict[str, Any]:
    query = (
        select(
            AIShadowOpinion,
            AITradeDecision.status,
            AILearningSample.result,
            AILearningSample.net_profit,
        )
        .outerjoin(AITradeDecision, AITradeDecision.id == AIShadowOpinion.decision_id)
        .outerjoin(AILearningSample, AILearningSample.decision_id == AIShadowOpinion.decision_id)
        .order_by(AIShadowOpinion.created_at.desc())
        .limit(limit)
    )
    if symbol:
        query = query.where(AIShadowOpinion.symbol == symbol.upper())
    if strategy:
        query = query.where(AIShadowOpinion.strategy == strategy)

    rows = await db.execute(query)
    items = []
    for opinion, decision_status, result, net_profit in rows.all():
        items.append(
            {
                "id": str(opinion.id),
                "created_at": opinion.created_at.isoformat(),
                "requested_at": opinion.requested_at.isoformat(),
                "account_id": str(opinion.account_id),
                "symbol": opinion.symbol,
                "timeframe": opinion.timeframe,
                "strategy": opinion.strategy,
                "direction": opinion.direction,
                "candle_time": opinion.candle_time.isoformat() if opinion.candle_time else None,
                "entry_price": _number(opinion.entry_price),
                "stop_loss": _number(opinion.stop_loss),
                "take_profit": _number(opinion.take_profit),
                "risk_reward": _number(opinion.risk_reward),
                "final_confidence": opinion.final_confidence,
                "market_regime": opinion.market_regime,
                "session": opinion.session,
                "kronos": {
                    "status": opinion.kronos_status,
                    "model": opinion.kronos_model,
                    "verdict": opinion.kronos_verdict,
                    "p_take_profit_first": opinion.kronos_p_take_profit_first,
                    "p_stop_loss_first": opinion.kronos_p_stop_loss_first,
                    "p_unresolved": opinion.kronos_p_unresolved,
                    "p_up": opinion.kronos_p_up,
                    "median_return": opinion.kronos_median_return,
                    "win_probability": opinion.kronos_win_probability,
                    "breakeven_probability": opinion.kronos_breakeven_probability,
                    "elapsed_seconds": opinion.kronos_elapsed_seconds,
                },
                "claude": {
                    "status": opinion.claude_status,
                    "model": opinion.claude_model,
                    "verdict": opinion.claude_verdict,
                    "confidence": opinion.claude_confidence,
                    "reasons": opinion.claude_reasons,
                    "risk_flags": opinion.claude_risk_flags,
                    "cost_usd": _number(opinion.claude_cost_usd),
                },
                "shadow_verdict": opinion.shadow_verdict,
                "error": opinion.error,
                "decision_id": str(opinion.decision_id) if opinion.decision_id else None,
                "decision_status": decision_status,
                "trade_result": result,
                "trade_net_profit": _number(net_profit),
            }
        )
    return {"count": len(items), "items": items}
