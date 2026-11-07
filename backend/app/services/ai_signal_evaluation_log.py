"""Records what happened to every strategy signal, including the ones
rejected before they became orders.

The one rule this module lives by: **logging must never break trading**.
Every failure here is swallowed and reported, because a dropped analytics
row is a small loss and a runner crash mid-session is a large one. That
is also why nothing in here reads from the database or blocks on a
result - it only ever inserts.

See app/models/ai_signal_evaluation.py for why this table exists.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_signal_evaluation import AISignalEvaluation

# Every value `outcome` is allowed to take. Kept as an explicit set so a
# typo becomes a visible warning rather than a silently unqueryable row -
# these strings are the primary grouping key for every question this
# table is meant to answer.
OUTCOMES = frozenset(
    {
        "ACCEPTED",
        "REGIME",
        "ZONE_DISTANCE",
        "PRECISION_PLAN",
        "RR_TOO_LOW",
        "SPREAD_VS_STOP",
        "SYMBOL_BUSY",
        "FOREIGN_POSITION",
        "NOT_VALIDATED",
        "RISK_CAP",
        "NEWS_BLACKOUT",
        # The account's swap terms rule the strategy out (carry_trade on a
        # swap-free account, or swaps not quoted in points). Not
        # NOT_VALIDATED: the strategy itself is approved.
        "SWAP_UNSUITABLE",
        "ERROR",
    }
)


def _decimal(value: Any) -> Decimal | None:
    """Best-effort conversion; never raises.

    Inputs here come straight off MT5 structures and strategy metadata,
    so NaN, None and occasional strings all turn up. A row with a missing
    price is still worth keeping - a row that raised on the way in is not.
    """
    if value is None:
        return None
    try:
        converted = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return None if converted.is_nan() else converted


def _jsonable(meta: Any) -> dict[str, Any] | None:
    """Keep only values that survive a JSON round-trip."""
    if not isinstance(meta, dict):
        return None
    clean: dict[str, Any] = {}
    for key, value in meta.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            clean[str(key)] = value
        else:
            clean[str(key)] = str(value)
    return clean or None


def build_evaluation_row(
    *,
    account_id: UUID | str,
    symbol: str,
    strategy: str,
    timeframe: str,
    direction: str,
    outcome: str,
    decision_id: UUID | str | None = None,
    candle_time: datetime | None = None,
    market_regime: str | None = None,
    session: str | None = None,
    bid: Any = None,
    ask: Any = None,
    spread_price: Any = None,
    open_risk_percent: Any = None,
    raw_entry: Any = None,
    raw_stop_loss: Any = None,
    raw_take_profit: Any = None,
    final_entry: Any = None,
    final_stop_loss: Any = None,
    final_take_profit: Any = None,
    final_risk_reward: Any = None,
    reject_reason: str | None = None,
    executed: bool = False,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble one row. Pure - does no I/O, so it is trivially testable."""
    normalized_outcome = str(outcome).strip().upper()
    if normalized_outcome not in OUTCOMES:
        normalized_outcome = "ERROR"
        reject_reason = f"unknown outcome {outcome!r}: {reject_reason or ''}".strip()

    return {
        "id": uuid4(),
        "account_id": UUID(str(account_id)),
        "decision_id": UUID(str(decision_id)) if decision_id else None,
        "symbol": str(symbol)[:32],
        "strategy": str(strategy)[:64],
        "timeframe": str(timeframe)[:8],
        "direction": str(direction).strip().lower()[:8],
        "candle_time": candle_time,
        "market_regime": (str(market_regime)[:32] if market_regime else None),
        "session": (str(session)[:32] if session else None),
        "bid": _decimal(bid),
        "ask": _decimal(ask),
        "spread_price": _decimal(spread_price),
        "open_risk_percent": _decimal(open_risk_percent),
        "raw_entry": _decimal(raw_entry),
        "raw_stop_loss": _decimal(raw_stop_loss),
        "raw_take_profit": _decimal(raw_take_profit),
        "final_entry": _decimal(final_entry),
        "final_stop_loss": _decimal(final_stop_loss),
        "final_take_profit": _decimal(final_take_profit),
        "final_risk_reward": _decimal(final_risk_reward),
        "outcome": normalized_outcome,
        "reject_reason": (str(reject_reason)[:2000] if reject_reason else None),
        "executed": bool(executed),
        "meta": _jsonable(meta),
        "evaluated_at": datetime.now(UTC),
    }


async def record_signal_evaluation(db: AsyncSession, **kwargs: Any) -> bool:
    """Insert one evaluation row. Returns whether it was written.

    Never raises: a failure to log must not abort a trading cycle. The
    caller gets False and a printed warning instead of an exception.
    """
    try:
        row = build_evaluation_row(**kwargs)
    except Exception as error:  # noqa: BLE001 - logging must not break trading
        print(f"[signal-log] could not build row: {error}")
        return False

    try:
        await db.execute(insert(AISignalEvaluation).values(**row))
        await db.commit()
        return True
    except Exception as error:  # noqa: BLE001 - logging must not break trading
        print(f"[signal-log] insert failed ({row.get('strategy')}/{row.get('symbol')}): {error}")
        try:
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False
