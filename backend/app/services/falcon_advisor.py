"""Falcon - the shadow advisor that gives every trade candidate a second opinion.

Two models look at a candidate the strategy stack already accepted:

1. Kronos (open-source candlestick foundation model, served by the
   kronos_service app) samples future paths from the recent candles and
   reports how often the take-profit is reached before the stop-loss.
2. Claude reviews the full setup, but only when Kronos agrees with the
   trade, an Anthropic key is configured, and today's spend is under
   FALCON_CLAUDE_DAILY_BUDGET_USD.

The result is written to ai_shadow_opinions. Nothing here can block, place
or resize a trade: schedule_shadow_opinion() hands the work to a background
task and returns immediately, and every failure is recorded on the row
instead of raised. Whether Falcon is worth listening to is decided later,
from those rows and the trades' real outcomes.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.session import AsyncSessionLocal
from app.models.ai_shadow_opinion import AIShadowOpinion

# Below this share of paths that hit TP or SL inside the horizon the
# forecast says too little about this trade to agree or disagree.
MIN_RESOLVED_SHARE = 0.25

KRONOS_BUSY_RETRY_SECONDS = 2.0

CLAUDE_MAX_TOKENS = 3000
# Generous ceiling on what one review sends: the system prompt plus a
# candidate summary. Used only for the budget pre-check.
CLAUDE_MAX_INPUT_TOKENS = 6000

# USD per million tokens: input, output, 5-minute cache write, cache read.
MODEL_PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-fable-5-1": (10.0, 50.0, 12.5, 0.25),
    "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20),
    "claude-opus-5": (5.0, 25.0, 6.25, 0.50),
    "claude-opus-4-8": (5.0, 25.0, 6.25, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}
# An unknown or newer model is priced like the most expensive known one,
# so the daily budget can only be under-used, never overrun.
UNKNOWN_MODEL_PRICE = MODEL_PRICES["claude-fable-5-1"]
# The models fallbacks="default" can re-run a declined review on (Claude
# Opus 5 / Opus 4.8 for Opus 5.5); a declined attempt is billed as well.
FALLBACK_RESERVE_PRICE = MODEL_PRICES["claude-opus-5"]

# Haiku has no server-side refusal fallback; sending the parameter is a 400.
MODELS_WITHOUT_FALLBACK = ("claude-haiku",)

CLAUDE_SYSTEM_PROMPT = """\
You are Falcon, the trade reviewer on the ForexAI team. Jarvis manages the \
team and makes the final call; you give him an independent second opinion \
on one trade candidate at a time.

The candidate was produced by a rule-based strategy and has already passed \
the platform's own risk gates. Alongside it you receive a forecast from \
Kronos, a candlestick foundation model that sampled possible future price \
paths and counted how often the take-profit was reached before the \
stop-loss. Kronos has not yet proven an edge on this platform, so treat it \
as one weak input, not as ground truth.

The account is a demo account and you are running in shadow mode: your \
verdict is recorded and later compared with what actually happened. Being \
right matters more than being decisive.

Decide:
- TAKE: the setup is sound and the evidence points the same way.
- WAIT: the setup may be fine but the evidence is mixed or thin.
- SKIP: something specific argues against it (for example a stop that is \
small next to the spread, a reward that does not pay for its probability, \
a trade against the regime, or a forecast that disagrees).

A trade only pays if win_probability exceeds 1 / (1 + risk_reward). Prefer \
WAIT over TAKE when you would be guessing. Give a confidence between 0 and \
1, up to four short reasons, and any specific risk flags."""

CLAUDE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["TAKE", "WAIT", "SKIP"]},
        "confidence": {"type": "number"},
        "reasons": {"type": "array", "items": {"type": "string"}},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "confidence", "reasons", "risk_flags"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class CandidateSnapshot:
    """Everything the advisor needs, copied out of the runner's live objects."""

    account_id: UUID
    symbol: str
    timeframe: str
    strategy: str
    direction: str  # "long" | "short", as the runner uses it
    entry: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    candles: tuple[dict[str, float], ...]
    requested_at: datetime
    candle_time: datetime | None = None
    final_confidence: float | None = None
    market_regime: str | None = None
    session: str | None = None
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class ShadowOutcome:
    kronos_status: str = "DISABLED"
    kronos_model: str | None = None
    kronos_p_take_profit_first: float | None = None
    kronos_p_stop_loss_first: float | None = None
    kronos_p_unresolved: float | None = None
    kronos_p_up: float | None = None
    kronos_median_return: float | None = None
    kronos_win_probability: float | None = None
    kronos_breakeven_probability: float | None = None
    kronos_verdict: str = "UNAVAILABLE"
    kronos_elapsed_seconds: float | None = None
    claude_status: str = "SKIPPED"
    claude_model: str | None = None
    claude_verdict: str | None = None
    claude_confidence: float | None = None
    claude_reasons: list[str] | None = None
    claude_risk_flags: list[str] | None = None
    claude_input_tokens: int | None = None
    claude_output_tokens: int | None = None
    claude_cost_usd: Decimal = Decimal("0")
    shadow_verdict: str = "WAIT"
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def _float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def candles_payload(candles: Sequence[Any], lookback: int) -> tuple[dict[str, float], ...]:
    """Convert runner Candle objects (or dicts) to the Kronos wire format."""

    rows: list[dict[str, float]] = []
    for candle in list(candles)[-lookback:]:
        get = (
            candle.get if isinstance(candle, dict) else lambda key, c=candle: getattr(c, key, None)
        )
        stamp = get("timestamp") if get("timestamp") is not None else get("time")
        if isinstance(stamp, datetime):
            unix = int((stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).timestamp())
        else:
            unix = int(stamp)
        rows.append(
            {
                "time": unix,
                "open": float(get("open")),
                "high": float(get("high")),
                "low": float(get("low")),
                "close": float(get("close")),
                "volume": float(get("volume") or 0.0),
            }
        )
    return tuple(rows)


def evaluate_kronos(
    p_take_profit_first: float | None,
    p_stop_loss_first: float | None,
    risk_reward: float | None,
    margin: float,
) -> tuple[str, float | None, float | None]:
    """Turn first-touch probabilities into AGREE / DISAGREE / NEUTRAL.

    Returns (verdict, win_probability, breakeven_probability). The win
    probability ignores paths that never touched either level; the trade
    pays only when it exceeds 1 / (1 + RR).
    """

    if p_take_profit_first is None or p_stop_loss_first is None:
        return "UNAVAILABLE", None, None
    if not risk_reward or risk_reward <= 0:
        return "NEUTRAL", None, None

    breakeven = 1.0 / (1.0 + risk_reward)
    resolved = p_take_profit_first + p_stop_loss_first
    if resolved < MIN_RESOLVED_SHARE:
        return "NEUTRAL", None, breakeven

    win = p_take_profit_first / resolved
    if win >= breakeven + margin:
        return "AGREE", win, breakeven
    if win <= breakeven - margin:
        return "DISAGREE", win, breakeven
    return "NEUTRAL", win, breakeven


def combine_verdicts(kronos_verdict: str, claude_verdict: str | None) -> str:
    """What Falcon would have done: TAKE, WAIT or SKIP."""

    if kronos_verdict == "DISAGREE" or claude_verdict == "SKIP":
        return "SKIP"
    if claude_verdict == "WAIT":
        return "WAIT"
    if kronos_verdict == "AGREE":
        return "TAKE"
    if kronos_verdict == "UNAVAILABLE" and claude_verdict == "TAKE":
        return "TAKE"
    return "WAIT"


def model_price(model: str | None) -> tuple[float, float, float, float]:
    """Price row for a model id, matching dated or suffixed ids by longest prefix."""

    if model:
        matches = [
            known for known in MODEL_PRICES if model == known or model.startswith(known + "-")
        ]
        if matches:
            return MODEL_PRICES[max(matches, key=len)]
    return UNKNOWN_MODEL_PRICE


def _field(source: Any, name: str) -> Any:
    value = getattr(source, name, None)
    if value is None and isinstance(source, dict):
        value = source.get(name)
    return value


def _tokens(source: Any, name: str) -> int:
    return int(_field(source, name) or 0)


def _usage_parts(usage: Any, default_model: str | None) -> list[tuple[str | None, Any]]:
    """(model, usage) per billed attempt.

    With a server-side fallback the top-level usage covers only the attempt
    that served the answer; usage.iterations also lists the declined one.
    An iteration without its own model ran on the model the request named.
    """

    iterations = _field(usage, "iterations")
    if iterations:
        return [(_field(entry, "model") or default_model, entry) for entry in iterations]
    return [(default_model, usage)]


def estimate_cost_usd(model: str | None, usage: Any, requested_model: str | None = None) -> Decimal:
    """Price one response, including the declined attempt of a fallback.

    `model` is the model that served the response (prices a plain usage
    block); `requested_model` prices iteration entries that name no model.
    """

    iterations = _field(usage, "iterations")
    default_model = (requested_model or model) if iterations else model
    cost = 0.0
    for part_model, part in _usage_parts(usage, default_model):
        price_in, price_out, price_write, price_read = model_price(part_model)
        cost += (
            _tokens(part, "input_tokens") * price_in
            + _tokens(part, "output_tokens") * price_out
            + _tokens(part, "cache_creation_input_tokens") * price_write
            + _tokens(part, "cache_read_input_tokens") * price_read
        )
    return Decimal(str(round(cost / 1_000_000, 6)))


def usage_tokens(usage: Any) -> tuple[int, int]:
    """(all input tokens incl. cache reads/writes, output tokens) over every attempt."""

    parts = _usage_parts(usage, None)
    input_total = sum(
        _tokens(part, "input_tokens")
        + _tokens(part, "cache_creation_input_tokens")
        + _tokens(part, "cache_read_input_tokens")
        for _, part in parts
    )
    return input_total, sum(_tokens(part, "output_tokens") for _, part in parts)


def _worst_attempt(price: tuple[float, float, float, float]) -> float:
    price_in, price_out, price_write, _ = price
    return CLAUDE_MAX_INPUT_TOKENS * max(price_in, price_write) + CLAUDE_MAX_TOKENS * price_out


def uses_fallback(model: str) -> bool:
    return not model.startswith(MODELS_WITHOUT_FALLBACK)


def max_review_cost_usd(model: str) -> Decimal:
    """Worst case for one review, used to reserve budget before calling."""

    worst = _worst_attempt(model_price(model))
    if uses_fallback(model):
        # a declined attempt is billed and the fallback attempt on top of it
        worst += _worst_attempt(FALLBACK_RESERVE_PRICE)
    return Decimal(str(round(worst / 1_000_000, 6)))


def snapshot_from_candidate(
    *,
    account_id: UUID,
    symbol: str,
    timeframe: str,
    candle_time: datetime | None,
    candles: Sequence[Any],
    candidate: dict[str, Any],
    lookback: int,
    requested_at: datetime | None = None,
) -> CandidateSnapshot:
    analysis = candidate.get("analysis") or {}
    context = {
        "setup_reason": analysis.get("setup_reason"),
        "trend_direction": analysis.get("trend_direction"),
        "strategy_raw_score": _float(analysis.get("strategy_raw_score")),
        "model_confidence": _float(analysis.get("model_confidence")),
        "confidence_type": analysis.get("confidence_type"),
        "history_trades": analysis.get("history_trades"),
        "spread_price": _float(candidate.get("spread_price")),
        "spread_points": _float(candidate.get("spread_points")),
        "risk_percent": _float(candidate.get("risk_percent")),
        "trigger_kind": candidate.get("trigger_kind"),
        "context_timeframes": list(candidate.get("context_timeframes") or []),
    }
    return CandidateSnapshot(
        account_id=account_id,
        symbol=symbol,
        timeframe=timeframe,
        strategy=str(candidate.get("strategy") or analysis.get("strategy") or "unknown"),
        direction=str(candidate.get("direction") or "").lower(),
        entry=float(candidate["entry"]),
        stop_loss=float(candidate["stop_loss"]),
        take_profit=float(candidate["take_profit"]),
        risk_reward=float(candidate.get("risk_reward") or 0.0),
        candles=candles_payload(candles, lookback),
        requested_at=requested_at or datetime.now(UTC),
        candle_time=candle_time,
        final_confidence=_float(analysis.get("final_confidence")),
        market_regime=analysis.get("market_regime"),
        session=analysis.get("session"),
        context={key: value for key, value in context.items() if value is not None},
    )


def review_payload(snapshot: CandidateSnapshot, outcome: ShadowOutcome) -> str:
    """The user turn sent to Claude (stable key order, so rows are comparable)."""

    recent = snapshot.candles[-12:]
    payload = {
        "candidate": {
            "symbol": snapshot.symbol,
            "timeframe": snapshot.timeframe,
            "strategy": snapshot.strategy,
            "direction": snapshot.direction,
            "entry": snapshot.entry,
            "stop_loss": snapshot.stop_loss,
            "take_profit": snapshot.take_profit,
            "risk_reward": snapshot.risk_reward,
            "breakeven_win_probability": outcome.kronos_breakeven_probability,
            "platform_confidence": snapshot.final_confidence,
            "market_regime": snapshot.market_regime,
            "session": snapshot.session,
            **snapshot.context,
        },
        "kronos": {
            "model": outcome.kronos_model,
            "p_take_profit_first": outcome.kronos_p_take_profit_first,
            "p_stop_loss_first": outcome.kronos_p_stop_loss_first,
            "p_unresolved": outcome.kronos_p_unresolved,
            "win_probability_if_resolved": outcome.kronos_win_probability,
            "p_close_higher_after_horizon": outcome.kronos_p_up,
            "median_return_after_horizon": outcome.kronos_median_return,
            "horizon_bars": settings.kronos_horizon_bars,
        },
        "recent_candles": [[c["time"], c["open"], c["high"], c["low"], c["close"]] for c in recent],
    }
    return json.dumps(payload, sort_keys=True, default=str)


# ---------------------------------------------------------------------------
# Model calls
# ---------------------------------------------------------------------------


async def fetch_kronos_forecast(
    snapshot: CandidateSnapshot,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """POST the candles to the Kronos service. Raises on any failure."""

    if not settings.kronos_api_url:
        raise RuntimeError("KRONOS_API_URL is not configured")
    if snapshot.direction not in {"long", "short"}:
        raise ValueError(f"unknown direction {snapshot.direction!r}")

    body = {
        "candles": list(snapshot.candles),
        "horizon": settings.kronos_horizon_bars,
        "paths": settings.kronos_paths,
        "direction": "BUY" if snapshot.direction == "long" else "SELL",
        "entry": snapshot.entry,
        "stop_loss": snapshot.stop_loss,
        "take_profit": snapshot.take_profit,
        # MT5 candles are bid prices; a SELL closes at the ask.
        "spread": max(0.0, float(snapshot.context.get("spread_price") or 0.0)),
    }
    headers = {"X-Kronos-Key": settings.kronos_api_key} if settings.kronos_api_key else {}
    url = settings.kronos_api_url.rstrip("/") + "/forecast"

    http = client or await _shared_kronos_http()
    while True:
        response = await http.post(url, json=body, headers=headers)
        # 503 = the service is running another request (e.g. from another
        # account's runner); the caller's overall timeout bounds the retries.
        if response.status_code != 503:
            break
        await asyncio.sleep(KRONOS_BUSY_RETRY_SECONDS)
    response.raise_for_status()
    data = response.json()

    if not isinstance(data, dict) or data.get("p_take_profit_first") is None:
        raise ValueError("Kronos response is missing first-touch probabilities")
    return data


def _anthropic_key() -> str | None:
    return settings.anthropic_api_key or os.getenv("ANTHROPIC_API_KEY") or None


def _make_claude_client() -> Any:
    import anthropic  # imported lazily: optional dependency of the runner only

    # No SDK retries: each retry is a new, separately billed request, and a
    # budget reservation covers exactly one. A shadow review can be skipped.
    return anthropic.AsyncAnthropic(api_key=_anthropic_key(), timeout=90.0, max_retries=0)


# One client of each kind per event loop, built off the loop: importing the
# SDK and setting up TLS takes long enough (~1 s, ~80 ms) to delay an order
# that is being placed at the same moment.
_clients: dict[tuple[int, str], Any] = {}


async def _shared(kind: str, factory: Callable[[], Any]) -> Any:
    key = (id(asyncio.get_running_loop()), kind)
    client = _clients.get(key)
    closed = getattr(client, "is_closed", False)
    if callable(closed):  # a method on the Anthropic client, a property on httpx
        closed = closed()
    if client is None or closed:
        client = await asyncio.to_thread(factory)
        _clients[key] = client
    return client


async def _shared_kronos_http() -> httpx.AsyncClient:
    return await _shared(
        "kronos", lambda: httpx.AsyncClient(timeout=settings.kronos_timeout_seconds)
    )


async def _shared_claude_client() -> Any:
    return await _shared("claude", _make_claude_client)


def _may_have_been_billed(error: BaseException) -> bool:
    names = {cls.__name__ for cls in type(error).__mro__}
    # anthropic.APITimeoutError subclasses APIConnectionError
    return bool(names & {"APIConnectionError", "APITimeoutError", "TimeoutError"})


async def request_claude_review(
    snapshot: CandidateSnapshot,
    outcome: ShadowOutcome,
    *,
    client: Any | None = None,
) -> None:
    """Fill outcome.claude_* from one Claude review. Never raises."""

    model = settings.falcon_claude_model
    outcome.claude_model = model
    request: dict[str, Any] = {
        "model": model,
        "max_tokens": CLAUDE_MAX_TOKENS,
        # No cache_control: every candidate's user turn is unique and the
        # system prompt is below the minimum cacheable length, so caching
        # would only add the cache-write premium.
        "system": CLAUDE_SYSTEM_PROMPT,
        "output_config": {
            "effort": settings.falcon_claude_effort,
            "format": {"type": "json_schema", "schema": CLAUDE_OUTPUT_SCHEMA},
        },
        "messages": [{"role": "user", "content": review_payload(snapshot, outcome)}],
    }
    if uses_fallback(model):
        # On a safety-classifier decline, retry server-side on the model
        # Anthropic recommends for that refusal category.
        request["betas"] = ["server-side-fallback-2026-07-01"]
        request["fallbacks"] = "default"

    try:
        claude = client or await _shared_claude_client()
        response = await claude.beta.messages.create(**request)
    except Exception as error:  # noqa: BLE001 - shadow advice must never break the runner
        outcome.claude_status = "ERROR"
        outcome.errors.append(f"claude: {type(error).__name__}: {error}"[:500])
        # A request lost in transport (timeout, dropped connection) may still
        # have been processed and billed, so its reservation stays counted;
        # a rejected request (4xx/5xx status, bad input) cost nothing.
        if not _may_have_been_billed(error):
            outcome.claude_cost_usd = Decimal("0")
        return

    served_by = getattr(response, "model", None) or model
    outcome.claude_model = served_by
    usage = getattr(response, "usage", None)
    outcome.claude_input_tokens, outcome.claude_output_tokens = usage_tokens(usage)
    outcome.claude_cost_usd = estimate_cost_usd(served_by, usage, requested_model=model)

    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason == "refusal":
        outcome.claude_status = "REFUSED"
        details = getattr(response, "stop_details", None)
        outcome.errors.append(f"claude refused: {getattr(details, 'category', None)}")
        return
    if stop_reason == "max_tokens":
        outcome.claude_status = "ERROR"
        outcome.errors.append("claude: hit max_tokens before finishing")
        return

    try:
        text = next(
            block.text for block in response.content if getattr(block, "type", None) == "text"
        )
        parsed = json.loads(text)
        verdict = str(parsed["verdict"]).upper()
        if verdict not in {"TAKE", "WAIT", "SKIP"}:
            raise ValueError(f"unexpected verdict {verdict!r}")
        outcome.claude_verdict = verdict
        outcome.claude_confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.0))))
        outcome.claude_reasons = [str(item)[:300] for item in parsed.get("reasons", [])][:6]
        outcome.claude_risk_flags = [str(item)[:200] for item in parsed.get("risk_flags", [])][:6]
        outcome.claude_status = "OK"
    except Exception as error:  # noqa: BLE001
        outcome.claude_status = "ERROR"
        outcome.errors.append(f"claude: unreadable review: {error}"[:500])


async def claude_spent_today_usd(db: AsyncSession, now: datetime | None = None) -> Decimal:
    now = now or datetime.now(UTC)
    day_start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    result = await db.execute(
        select(func.coalesce(func.sum(AIShadowOpinion.claude_cost_usd), 0)).where(
            AIShadowOpinion.created_at >= day_start
        )
    )
    return Decimal(str(result.scalar_one() or 0))


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

_pending_tasks: set[asyncio.Task[Any]] = set()
# decision links that arrived before the opinion row was committed
_pending_links: dict[UUID, UUID] = {}
# Per event loop: one Kronos request at a time (the service runs one
# inference at a time, so a second request would only spend its timeout
# queueing), and a lock around the budget reservation.
_loop_primitives: dict[int, tuple[asyncio.Semaphore, asyncio.Lock]] = {}
# PostgreSQL advisory lock taken while a review's budget is reserved. Every
# runner process (one per MT5 account) shares the same daily budget, so the
# check-then-reserve must be serialised in the database, not in memory.
BUDGET_LOCK_KEY = 0x46414C434F4E  # "FALCON"


def _primitives() -> tuple[asyncio.Semaphore, asyncio.Lock]:
    key = id(asyncio.get_running_loop())
    if key not in _loop_primitives:
        _loop_primitives[key] = (asyncio.Semaphore(1), asyncio.Lock())
    return _loop_primitives[key]


def falcon_enabled() -> bool:
    return settings.falcon_mode == "shadow" and bool(settings.kronos_api_url)


def _runner_config() -> dict[str, Any]:
    """The runner's own Falcon settings, stored with each row for the summary."""

    return {
        "claude_model": settings.falcon_claude_model,
        "claude_review_enabled": bool(_anthropic_key()),
        "claude_daily_budget_usd": settings.falcon_claude_daily_budget_usd,
        "agree_margin": settings.falcon_agree_margin,
        "kronos_paths": settings.kronos_paths,
        "kronos_horizon_bars": settings.kronos_horizon_bars,
    }


def _outcome_values(snapshot: CandidateSnapshot, outcome: ShadowOutcome) -> dict[str, Any]:
    """Columns that depend on the advisor's result (everything but identity)."""

    return {
        "mode": settings.falcon_mode,
        "kronos_status": outcome.kronos_status,
        "kronos_model": outcome.kronos_model,
        "kronos_p_take_profit_first": outcome.kronos_p_take_profit_first,
        "kronos_p_stop_loss_first": outcome.kronos_p_stop_loss_first,
        "kronos_p_unresolved": outcome.kronos_p_unresolved,
        "kronos_p_up": outcome.kronos_p_up,
        "kronos_median_return": outcome.kronos_median_return,
        "kronos_win_probability": outcome.kronos_win_probability,
        "kronos_breakeven_probability": outcome.kronos_breakeven_probability,
        "kronos_verdict": outcome.kronos_verdict,
        "kronos_elapsed_seconds": outcome.kronos_elapsed_seconds,
        "claude_status": outcome.claude_status,
        "claude_model": outcome.claude_model,
        "claude_verdict": outcome.claude_verdict,
        "claude_confidence": outcome.claude_confidence,
        "claude_reasons": outcome.claude_reasons,
        "claude_risk_flags": outcome.claude_risk_flags,
        "claude_input_tokens": outcome.claude_input_tokens,
        "claude_output_tokens": outcome.claude_output_tokens,
        "claude_cost_usd": outcome.claude_cost_usd,
        "shadow_verdict": outcome.shadow_verdict,
        "error": "; ".join(outcome.errors)[:4000] or None,
        "context": {**snapshot.context, "falcon": _runner_config()},
    }


def _row_values(
    opinion_id: UUID, snapshot: CandidateSnapshot, outcome: ShadowOutcome
) -> dict[str, Any]:
    return {
        "id": opinion_id,
        "account_id": snapshot.account_id,
        # Read, not popped: the entry is removed only once a commit succeeds
        # (_apply_late_link), so a failed reservation does not lose it.
        "decision_id": _pending_links.get(opinion_id),
        "requested_at": snapshot.requested_at,
        "created_at": datetime.now(UTC),
        "symbol": snapshot.symbol,
        "timeframe": snapshot.timeframe,
        "strategy": snapshot.strategy,
        "direction": snapshot.direction,
        "candle_time": snapshot.candle_time,
        "entry_price": Decimal(str(snapshot.entry)),
        "stop_loss": Decimal(str(snapshot.stop_loss)),
        "take_profit": Decimal(str(snapshot.take_profit)),
        "risk_reward": Decimal(str(round(snapshot.risk_reward, 4))),
        "final_confidence": snapshot.final_confidence,
        "market_regime": snapshot.market_regime,
        "session": snapshot.session,
        **_outcome_values(snapshot, outcome),
    }


async def _apply_late_link(db: AsyncSession, opinion_id: UUID) -> None:
    """Settle the pending link once the row is committed.

    Covers a link that arrived while the INSERT was committing (its UPDATE
    found no visible row); re-applying one already written is harmless.
    """

    late_link = _pending_links.pop(opinion_id, None)
    if late_link is None:
        return
    try:
        await db.execute(
            update(AIShadowOpinion)
            .where(AIShadowOpinion.id == opinion_id)
            .values(decision_id=late_link)
        )
        await db.commit()
    except Exception as error:  # noqa: BLE001
        print(f"[falcon] could not link decision to {opinion_id}: {type(error).__name__}: {error}")


async def _insert(
    session_factory: Callable[[], Any],
    opinion_id: UUID,
    snapshot: CandidateSnapshot,
    outcome: ShadowOutcome,
) -> bool:
    """Write the opinion row. Returns whether it was saved; never raises."""

    try:
        async with session_factory() as db:
            db.add(AIShadowOpinion(**_row_values(opinion_id, snapshot, outcome)))
            await db.commit()
            await _apply_late_link(db, opinion_id)
        return True
    except Exception as error:  # noqa: BLE001
        _pending_links.pop(opinion_id, None)
        print(f"[falcon] could not store opinion {opinion_id}: {type(error).__name__}: {error}")
        return False


async def _reserve_review(
    session_factory: Callable[[], Any],
    opinion_id: UUID,
    snapshot: CandidateSnapshot,
    outcome: ShadowOutcome,
) -> bool:
    """Check today's spend and, if a worst-case review still fits, write the
    opinion row with that worst case as its cost - all under one database
    lock, so every runner process sees the reservation before it checks.

    Returns False when over budget. Raises on database errors (the caller
    then skips the review: no reservation, no paid call).
    """

    reserve = max_review_cost_usd(settings.falcon_claude_model)
    budget = Decimal(str(settings.falcon_claude_daily_budget_usd))
    async with session_factory() as db:
        if db.get_bind().dialect.name == "postgresql":
            # released by the commit/rollback that ends this transaction
            await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BUDGET_LOCK_KEY})
        if await claude_spent_today_usd(db) + reserve > budget:
            await db.rollback()
            return False
        outcome.claude_status = "PENDING"
        outcome.claude_cost_usd = reserve
        outcome.shadow_verdict = combine_verdicts(outcome.kronos_verdict, None)
        db.add(AIShadowOpinion(**_row_values(opinion_id, snapshot, outcome)))
        await db.commit()
        await _apply_late_link(db, opinion_id)
    return True


async def _finish_review(
    session_factory: Callable[[], Any],
    opinion_id: UUID,
    snapshot: CandidateSnapshot,
    outcome: ShadowOutcome,
) -> None:
    """Replace the reserved row's placeholder with the real review. If this
    fails, the worst-case reservation stays counted - an over-count, never
    an under-count."""

    try:
        async with session_factory() as db:
            await db.execute(
                update(AIShadowOpinion)
                .where(AIShadowOpinion.id == opinion_id)
                .values(**_outcome_values(snapshot, outcome))
            )
            await db.commit()
            # a link whose own UPDATE failed while the review was running
            await _apply_late_link(db, opinion_id)
    except Exception as error:  # noqa: BLE001
        print(f"[falcon] could not finish opinion {opinion_id}: {type(error).__name__}: {error}")


async def run_shadow_opinion(
    opinion_id: UUID,
    snapshot: CandidateSnapshot,
    *,
    kronos_client: httpx.AsyncClient | None = None,
    claude_client: Any | None = None,
    session_factory: Callable[[], Any] = AsyncSessionLocal,
) -> ShadowOutcome:
    """Produce and store one opinion. Never raises."""

    outcome = ShadowOutcome()
    kronos_slots, reserve_lock = _primitives()

    # ---- Kronos ----
    started = asyncio.get_running_loop().time()
    try:
        async with kronos_slots:
            forecast = await asyncio.wait_for(
                fetch_kronos_forecast(snapshot, client=kronos_client),
                timeout=settings.kronos_timeout_seconds,
            )
        outcome.kronos_status = "OK"
        outcome.kronos_model = str(forecast.get("model") or "")[:96] or None
        outcome.kronos_p_take_profit_first = _float(forecast.get("p_take_profit_first"))
        outcome.kronos_p_stop_loss_first = _float(forecast.get("p_stop_loss_first"))
        outcome.kronos_p_unresolved = _float(forecast.get("p_unresolved"))
        outcome.kronos_p_up = _float(forecast.get("p_up"))
        outcome.kronos_median_return = _float(forecast.get("median_return"))
    except (TimeoutError, httpx.TimeoutException):
        outcome.kronos_status = "TIMEOUT"
        outcome.errors.append(f"kronos: no answer within {settings.kronos_timeout_seconds:.0f}s")
    except Exception as error:  # noqa: BLE001
        outcome.kronos_status = "ERROR"
        outcome.errors.append(f"kronos: {type(error).__name__}: {error}"[:500])
    outcome.kronos_elapsed_seconds = round(asyncio.get_running_loop().time() - started, 3)

    (
        outcome.kronos_verdict,
        outcome.kronos_win_probability,
        outcome.kronos_breakeven_probability,
    ) = evaluate_kronos(
        outcome.kronos_p_take_profit_first,
        outcome.kronos_p_stop_loss_first,
        snapshot.risk_reward,
        settings.falcon_agree_margin,
    )

    # ---- Claude, only for candidates Kronos already likes ----
    if outcome.kronos_verdict != "AGREE":
        outcome.claude_status = "SKIPPED"
    elif not _anthropic_key() and claude_client is None:
        outcome.claude_status = "DISABLED"
    else:
        try:
            async with reserve_lock:
                reserved = await _reserve_review(session_factory, opinion_id, snapshot, outcome)
        except Exception as error:  # noqa: BLE001
            # Could not reserve, so no paid call: fail closed.
            reserved = False
            outcome.claude_status = "ERROR"
            outcome.claude_cost_usd = Decimal("0")
            outcome.errors.append(
                f"budget reservation failed: {type(error).__name__}: {error}"[:300]
            )
        else:
            if not reserved:
                outcome.claude_status = "BUDGET"

        if reserved:
            await request_claude_review(snapshot, outcome, client=claude_client)
            outcome.shadow_verdict = combine_verdicts(
                outcome.kronos_verdict, outcome.claude_verdict
            )
            await _finish_review(session_factory, opinion_id, snapshot, outcome)
            return outcome

    outcome.shadow_verdict = combine_verdicts(outcome.kronos_verdict, outcome.claude_verdict)
    await _insert(session_factory, opinion_id, snapshot, outcome)
    return outcome


def schedule_shadow_opinion(
    *,
    account_id: UUID,
    symbol: str,
    timeframe: str,
    candle_time: datetime | None,
    candles: Sequence[Any],
    candidate: dict[str, Any],
) -> str | None:
    """Start an opinion in the background and return its id (or None if off).

    Called from the runner's scan loop. Returns immediately and never raises.
    """

    if not falcon_enabled():
        return None
    try:
        snapshot = snapshot_from_candidate(
            account_id=account_id,
            symbol=symbol,
            timeframe=timeframe,
            candle_time=candle_time,
            candles=candles,
            candidate=candidate,
            lookback=settings.kronos_lookback_bars,
        )
        opinion_id = uuid4()
        task = asyncio.get_running_loop().create_task(
            run_shadow_opinion(opinion_id, snapshot),
            name=f"falcon-{symbol}-{opinion_id}",
        )
        _pending_tasks.add(task)
        task.add_done_callback(_pending_tasks.discard)
        return str(opinion_id)
    except Exception as error:  # noqa: BLE001 - shadow advice must never break the runner
        print(f"[falcon] could not schedule opinion for {symbol}: {type(error).__name__}: {error}")
        return None


async def link_decision(
    opinion_id: str | UUID | None,
    decision_id: UUID | None,
    *,
    session_factory: Callable[[], Any] = AsyncSessionLocal,
) -> None:
    """Attach the decision a candidate became. Never raises.

    The opinion may still be in flight; then the link is kept in memory and
    written together with the row.
    """

    if not opinion_id or not decision_id:
        return
    try:
        opinion_uuid = opinion_id if isinstance(opinion_id, UUID) else UUID(str(opinion_id))
        # Registered before the UPDATE: if the row is inserted while the
        # UPDATE is in flight, the insert picks the link up from here.
        _pending_links[opinion_uuid] = decision_id
        async with session_factory() as db:
            result = await db.execute(
                update(AIShadowOpinion)
                .where(AIShadowOpinion.id == opinion_uuid)
                .values(decision_id=decision_id)
            )
            await db.commit()
        if result.rowcount:
            _pending_links.pop(opinion_uuid, None)
    except Exception as error:  # noqa: BLE001
        print(f"[falcon] could not link decision {decision_id}: {type(error).__name__}: {error}")


def link_decision_later(opinion_id: str | UUID | None, decision_id: UUID | None) -> None:
    """Fire-and-forget link_decision, so the order path never waits on it."""

    if not opinion_id or not decision_id:
        return
    try:
        task = asyncio.get_running_loop().create_task(link_decision(opinion_id, decision_id))
        _pending_tasks.add(task)
        task.add_done_callback(_pending_tasks.discard)
    except Exception as error:  # noqa: BLE001
        print(f"[falcon] could not schedule decision link: {type(error).__name__}: {error}")


async def wait_for_pending(timeout: float | None = None) -> None:
    """Let in-flight opinions finish (tests, graceful shutdown)."""

    if _pending_tasks:
        await asyncio.wait(set(_pending_tasks), timeout=timeout)
