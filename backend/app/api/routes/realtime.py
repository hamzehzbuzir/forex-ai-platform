from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import func, select
from starlette.responses import StreamingResponse

from app.api.deps import CurrentUser
from app.database.session import AsyncSessionLocal
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_trade_decision import AITradeDecision
from app.models.mt5_account import MT5Account
from app.models.mt5_deal import MT5Deal
from app.models.mt5_position_snapshot import MT5PositionSnapshot

router = APIRouter(
    prefix="/realtime",
    tags=["Realtime"],
)

STREAM_CHECK_SECONDS = 0.75
HEARTBEAT_SECONDS = 20.0
STREAM_FLUSH_PADDING = b":" + (b" " * 2048) + b"\n\n"


def _serialize_marker(value: object) -> str | int | None:
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (str, int)):
        return value
    return str(value)


async def _activity_markers(user_id: UUID) -> tuple[object, ...]:
    """Read one lightweight marker per live UI data group."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(
                select(func.max(MT5Account.updated_at))
                .where(MT5Account.user_id == user_id)
                .scalar_subquery(),
                select(func.max(MT5Account.last_synced_at))
                .where(MT5Account.user_id == user_id)
                .scalar_subquery(),
                select(func.count(MT5PositionSnapshot.id))
                .where(MT5PositionSnapshot.user_id == user_id)
                .scalar_subquery(),
                select(func.max(MT5PositionSnapshot.updated_at))
                .where(MT5PositionSnapshot.user_id == user_id)
                .scalar_subquery(),
                select(func.count(MT5Deal.id))
                .where(MT5Deal.user_id == user_id)
                .scalar_subquery(),
                select(func.max(MT5Deal.updated_at))
                .where(MT5Deal.user_id == user_id)
                .scalar_subquery(),
                select(func.count(AITradeDecision.id))
                .where(AITradeDecision.user_id == user_id)
                .scalar_subquery(),
                select(func.max(AITradeDecision.updated_at))
                .where(AITradeDecision.user_id == user_id)
                .scalar_subquery(),
                select(func.count(AILearningSample.id))
                .where(AILearningSample.user_id == user_id)
                .scalar_subquery(),
                select(func.max(AILearningSample.updated_at))
                .where(AILearningSample.user_id == user_id)
                .scalar_subquery(),
            )
        )
        return tuple(result.one())


def _topics_for_change(
    previous: tuple[object, ...],
    current: tuple[object, ...],
) -> list[str]:
    topics: list[str] = []

    if previous[0:2] != current[0:2]:
        topics.append("accounts")
    if previous[2:4] != current[2:4]:
        topics.extend(("accounts", "positions"))
    if previous[4:6] != current[4:6]:
        topics.extend(("trades", "analytics"))
    if previous[6:10] != current[6:10]:
        topics.extend(("signals", "analytics"))

    return list(dict.fromkeys(topics))


def _sse(event: str, data: dict[str, object]) -> bytes:
    payload = json.dumps(data, separators=(",", ":"), default=str)
    return f"event: {event}\ndata: {payload}\n\n".encode()


async def _event_stream(
    request: Request,
    user_id: UUID,
) -> AsyncIterator[bytes]:
    previous = await _activity_markers(user_id)
    # Force reverse proxies to flush the streaming response immediately.
    yield STREAM_FLUSH_PADDING
    yield _sse(
        "ready",
        {
            "topics": ["accounts", "positions", "trades", "analytics", "signals"],
            "markers": [_serialize_marker(value) for value in previous],
        },
    )

    elapsed_since_heartbeat = 0.0

    while not await request.is_disconnected():
        await asyncio.sleep(STREAM_CHECK_SECONDS)
        elapsed_since_heartbeat += STREAM_CHECK_SECONDS

        current = await _activity_markers(user_id)
        topics = _topics_for_change(previous, current)

        if topics:
            yield _sse(
                "update",
                {
                    "topics": topics,
                    "markers": [_serialize_marker(value) for value in current],
                },
            )
            previous = current
            elapsed_since_heartbeat = 0.0
        elif elapsed_since_heartbeat >= HEARTBEAT_SECONDS:
            yield STREAM_FLUSH_PADDING
            elapsed_since_heartbeat = 0.0


@router.get("/stream")
async def realtime_stream(
    request: Request,
    current_user: CurrentUser,
) -> StreamingResponse:
    return StreamingResponse(
        _event_stream(request, current_user.id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Content-Encoding": "identity",
        },
    )
