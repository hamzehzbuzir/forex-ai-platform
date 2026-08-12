from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser
from app.shadow.trend_momentum_v15 import load_state, read_jsonl_tail

router = APIRouter(tags=["Trend Momentum Shadow Mode V1.5"])


def _runner_active(state: dict) -> tuple[bool, float | None]:
    heartbeat_value = state.get("heartbeat_at")
    if not heartbeat_value:
        return False, None
    heartbeat = datetime.fromisoformat(heartbeat_value.replace("Z", "+00:00"))
    if heartbeat.tzinfo is None:
        heartbeat = heartbeat.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - heartbeat.astimezone(timezone.utc)).total_seconds()
    threshold = max(120, int(state.get("poll_seconds") or 20) * 4)
    return state.get("runner_status") == "RUNNING" and age <= threshold, round(age, 2)


@router.get(
    "/shadow/trend-momentum-v1/status",
    summary="Read the current read-only Shadow Mode status",
)
async def shadow_status(_current_user: CurrentUser) -> dict:
    state = load_state()
    active, heartbeat_age = _runner_active(state)
    return {
        **state,
        "runner_active": active,
        "heartbeat_age_seconds": heartbeat_age,
    }


@router.get(
    "/shadow/trend-momentum-v1/trades",
    summary="Read closed virtual Shadow Mode trades",
)
async def shadow_trades(
    _current_user: CurrentUser,
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict:
    rows = read_jsonl_tail("trades", limit)
    return {"count": len(rows), "items": rows}


@router.get(
    "/shadow/trend-momentum-v1/events",
    summary="Read recent Shadow Mode analysis and lifecycle events",
)
async def shadow_events(
    _current_user: CurrentUser,
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict:
    rows = read_jsonl_tail("events", limit)
    return {"count": len(rows), "items": rows}
