from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_trade_decision import AITradeDecision


class AIDecisionSaveError(RuntimeError):
    """Raised when an AI decision cannot be persisted safely."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _decimal_or_none(
    value: Any,
) -> Decimal | None:

    if value is None:
        return None

    try:
        return Decimal(str(value))

    except (
        InvalidOperation,
        TypeError,
        ValueError,
    ) as exc:

        raise ValueError(
            f"Invalid numeric decision value: {value!r}"
        ) from exc


def _json_safe(
    value: Any,
) -> Any:
    """
    Convert feature/risk snapshots into JSON-safe values.

    Supports:
    - Decimal
    - UUID
    - datetime
    - Enum
    - mappings / lists / tuples
    - numpy-like scalar values exposing .item()
    """

    if value is None:
        return None

    if isinstance(
        value,
        (
            str,
            int,
            float,
            bool,
        ),
    ):
        return value

    if isinstance(
        value,
        Decimal,
    ):
        return float(value)

    if isinstance(
        value,
        UUID,
    ):
        return str(value)

    if isinstance(
        value,
        datetime,
    ):
        return value.isoformat()

    if isinstance(
        value,
        Enum,
    ):
        return _json_safe(
            value.value
        )

    if isinstance(
        value,
        Mapping,
    ):
        return {
            str(key): _json_safe(item)
            for key, item in value.items()
        }

    if isinstance(
        value,
        (
            list,
            tuple,
            set,
        ),
    ):
        return [
            _json_safe(item)
            for item in value
        ]

    # Handles numpy scalar values safely
    item_method = getattr(
        value,
        "item",
        None,
    )

    if callable(
        item_method
    ):
        try:
            return _json_safe(
                item_method()
            )
        except Exception:
            pass

    return str(value)


def _require_text(
    name: str,
    value: str | None,
) -> str:

    cleaned = (
        value.strip()
        if isinstance(value, str)
        else ""
    )

    if not cleaned:
        raise ValueError(
            f"{name} is required."
        )

    return cleaned


async def save_ai_trade_decision(
    db: AsyncSession,
    *,
    user_id: UUID,
    account_id: UUID,

    symbol: str,
    timeframe: str,
    strategy: str,
    direction: str,

    session: str | None = None,
    market_regime: str | None = None,

    strategy_raw_score: Any = None,
    model_confidence: Any = None,
    final_confidence: Any = None,

    confidence_type: str | None = None,
    model_version: str | None = None,

    entry_price: Any = None,
    stop_loss: Any = None,
    take_profit: Any = None,
    risk_reward: Any = None,

    spread_price: Any = None,
    spread_points: Any = None,

    risk_percent: Any = None,
    risk_amount: Any = None,
    lot_size: Any = None,

    feature_snapshot: Mapping[str, Any] | None = None,
    risk_snapshot: Mapping[str, Any] | None = None,

    setup_reason: str | None = None,

    status: str = "CANDIDATE",

    decision_at: datetime | None = None,
) -> AITradeDecision:
    """
    Persist the exact AI decision BEFORE any MT5 order is sent.

    IMPORTANT:
    This function commits intentionally.

    Reason:
    The decision must already be durable in PostgreSQL
    before a future order_send() is permitted.

    This function does NOT:
    - call MT5
    - call order_check
    - call order_send
    - create a learning sample
    """

    symbol = _require_text(
        "symbol",
        symbol,
    ).upper()

    timeframe = _require_text(
        "timeframe",
        timeframe,
    ).upper()

    strategy = _require_text(
        "strategy",
        strategy,
    )

    direction = _require_text(
        "direction",
        direction,
    ).lower()

    status = _require_text(
        "status",
        status,
    ).upper()


    if direction not in {
        "long",
        "short",
        "buy",
        "sell",
    }:
        raise ValueError(
            "direction must be "
            "long, short, buy, or sell."
        )


    when = (
        decision_at
        if decision_at is not None
        else utc_now()
    )

    if when.tzinfo is None:
        when = when.replace(
            tzinfo=timezone.utc
        )


    record = AITradeDecision(
        user_id=user_id,
        account_id=account_id,

        symbol=symbol,
        timeframe=timeframe,
        strategy=strategy,

        session=session,
        market_regime=market_regime,

        direction=direction,

        # Keep these three concepts separate.
        strategy_raw_score=_decimal_or_none(
            strategy_raw_score
        ),

        model_confidence=_decimal_or_none(
            model_confidence
        ),

        final_confidence=_decimal_or_none(
            final_confidence
        ),

        confidence_type=confidence_type,
        model_version=model_version,

        entry_price=_decimal_or_none(
            entry_price
        ),

        stop_loss=_decimal_or_none(
            stop_loss
        ),

        take_profit=_decimal_or_none(
            take_profit
        ),

        risk_reward=_decimal_or_none(
            risk_reward
        ),

        spread_price=_decimal_or_none(
            spread_price
        ),

        spread_points=_decimal_or_none(
            spread_points
        ),

        risk_percent=_decimal_or_none(
            risk_percent
        ),

        risk_amount=_decimal_or_none(
            risk_amount
        ),

        lot_size=_decimal_or_none(
            lot_size
        ),

        feature_snapshot=(
            _json_safe(
                feature_snapshot
            )
            if feature_snapshot is not None
            else None
        ),

        risk_snapshot=(
            _json_safe(
                risk_snapshot
            )
            if risk_snapshot is not None
            else None
        ),

        setup_reason=setup_reason,

        # Tickets MUST still be empty here.
        # They are attached only after DEMO execution.
        mt5_order_ticket=None,
        mt5_position_ticket=None,

        status=status,

        decision_at=when,
    )


    try:

        db.add(
            record
        )

        # Intentional durable save BEFORE execution.
        await db.commit()

        await db.refresh(
            record
        )

    except Exception as exc:

        await db.rollback()

        raise AIDecisionSaveError(
            "Failed to persist AI trade decision."
        ) from exc


    return record


async def mark_decision_status(
    db: AsyncSession,
    *,
    decision: AITradeDecision,
    status: str,
) -> AITradeDecision:
    """
    Update decision lifecycle state.

    Examples later:
    CANDIDATE
    PRECHECK_PASSED
    OPEN
    CLOSED
    REJECTED
    ERROR
    """

    decision.status = _require_text(
        "status",
        status,
    ).upper()

    try:

        await db.commit()

        await db.refresh(
            decision
        )

    except Exception as exc:

        await db.rollback()

        raise AIDecisionSaveError(
            "Failed to update AI decision status."
        ) from exc


    return decision



async def attach_mt5_trade_ticket(
    db: AsyncSession,
    *,
    decision: AITradeDecision,
    order_ticket: int | None,
    position_ticket: int | None,
    status: str = "OPEN",
) -> AITradeDecision:
    """
    Attach real MT5 execution identity to an
    already-persisted AI decision.

    The AI decision MUST exist before execution.

    This does not call MT5.
    """

    if (
        order_ticket is None
        and position_ticket is None
    ):

        raise ValueError(
            "At least one MT5 ticket "
            "is required."
        )


    if (
        order_ticket is not None
        and int(order_ticket) <= 0
    ):

        raise ValueError(
            "Invalid MT5 order ticket."
        )


    if (
        position_ticket is not None
        and int(position_ticket) <= 0
    ):

        raise ValueError(
            "Invalid MT5 position ticket."
        )


    decision.mt5_order_ticket = (
        int(order_ticket)
        if order_ticket is not None
        else None
    )

    decision.mt5_position_ticket = (
        int(position_ticket)
        if position_ticket is not None
        else None
    )

    decision.status = _require_text(
        "status",
        status,
    ).upper()


    try:

        await db.commit()

        await db.refresh(
            decision
        )

    except Exception as exc:

        await db.rollback()

        raise AIDecisionSaveError(
            "Trade executed but MT5 ticket "
            "could not be persisted."
        ) from exc


    return decision
