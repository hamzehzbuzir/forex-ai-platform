from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.core.enums import TradingMode, UserRole
from app.database.session import AsyncSessionLocal, create_tables
from app.models.ai_learning_sample import AILearningSample
from app.models.ai_shadow_opinion import AIShadowOpinion
from app.models.ai_trade_decision import AITradeDecision
from app.models.mt5_account import MT5Account
from app.models.user import User
from app.services import falcon_advisor as falcon
from app.services.falcon_advisor import (
    candles_payload,
    combine_verdicts,
    estimate_cost_usd,
    evaluate_kronos,
    max_review_cost_usd,
    run_shadow_opinion,
    snapshot_from_candidate,
)


@pytest.fixture(autouse=True)
async def _tables():
    await create_tables()


@pytest.fixture(autouse=True)
def _falcon_settings(monkeypatch):
    monkeypatch.setattr(settings, "falcon_mode", "shadow")
    monkeypatch.setattr(settings, "kronos_api_url", "https://kronos.test")
    monkeypatch.setattr(settings, "kronos_api_key", "kronos-secret")
    monkeypatch.setattr(settings, "kronos_timeout_seconds", 5.0)
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(settings, "falcon_claude_model", "claude-opus-5-5")
    monkeypatch.setattr(settings, "falcon_claude_daily_budget_usd", 0.65)
    monkeypatch.setattr(settings, "falcon_agree_margin", 0.05)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    falcon._pending_links.clear()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _candles(count: int = 100) -> list[SimpleNamespace]:
    start = datetime(2026, 10, 1, tzinfo=UTC)
    return [
        SimpleNamespace(
            timestamp=start + timedelta(hours=i),
            open=2000.0 + i,
            high=2001.0 + i,
            low=1999.0 + i,
            close=2000.5 + i,
            volume=100.0,
        )
        for i in range(count)
    ]


def _candidate(**overrides) -> dict:
    candidate = {
        "strategy": "gold_supply_demand",
        "direction": "long",
        "entry": 2100.0,
        "stop_loss": 2090.0,
        "take_profit": 2120.0,
        "risk_reward": 2.0,
        "spread_price": 0.3,
        "risk_percent": 0.5,
        "trigger_kind": "zone",
        "context_timeframes": ["H1", "H4"],
        "analysis": {
            "final_confidence": 0.61,
            "market_regime": "TRENDING",
            "session": "LONDON",
            "setup_reason": "demand zone retest",
        },
    }
    candidate.update(overrides)
    return candidate


async def _account_id() -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        user = User(
            full_name="Falcon Test",
            email=f"falcon-{uuid.uuid4()}@example.com",
            password_hash="not-a-real-hash",
        )
        db.add(user)
        await db.flush()
        account = MT5Account(
            user_id=user.id,
            account_name="Falcon Account",
            broker_name="Test Broker",
            server_name="Test-Server",
            encrypted_account_number="fake-blob",
            account_fingerprint=f"falcon-fp-{uuid.uuid4()}",
            trading_mode=TradingMode.DEMO,
        )
        db.add(account)
        await db.commit()
        return account.id


def _snapshot(account_id: uuid.UUID, **candidate_overrides):
    return snapshot_from_candidate(
        account_id=account_id,
        symbol="XAUUSD",
        timeframe="H1",
        candle_time=datetime(2026, 10, 5, 3, tzinfo=UTC),
        candles=_candles(),
        candidate=_candidate(**candidate_overrides),
        lookback=64,
    )


def _kronos_client(payload: dict | None = None, *, status: int = 200, seen: list | None = None):
    payload = payload or {
        "model": "NeoQuasar/Kronos-mini",
        "p_up": 0.7,
        "median_return": 0.004,
        "p_take_profit_first": 0.6,
        "p_stop_loss_first": 0.3,
        "p_unresolved": 0.1,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


class _FakeMessages:
    def __init__(self, response=None, error: Exception | None = None):
        self.response = response
        self.error = error
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def _claude_client(
    verdict: str = "TAKE", *, stop_reason: str = "end_turn", error=None, model="claude-opus-5-5"
):
    response = SimpleNamespace(
        model=model,
        stop_reason=stop_reason,
        stop_details=SimpleNamespace(category="cyber") if stop_reason == "refusal" else None,
        usage=SimpleNamespace(
            input_tokens=1200,
            output_tokens=400,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
        ),
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(
                type="text",
                text=json.dumps(
                    {
                        "verdict": verdict,
                        "confidence": 0.72,
                        "reasons": ["trend aligned", "RR pays for the probability"],
                        "risk_flags": [],
                    }
                ),
            ),
        ],
    )
    messages = _FakeMessages(response=response, error=error)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


async def _stored(opinion_id: uuid.UUID) -> AIShadowOpinion:
    async with AsyncSessionLocal() as db:
        row = await db.get(AIShadowOpinion, opinion_id)
        assert row is not None
        return row


# ---------------------------------------------------------------------------
# pure logic
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("p_tp", "p_sl", "rr", "expected"),
    [
        (0.6, 0.3, 2.0, "AGREE"),  # win 0.667 vs break-even 0.333
        (0.2, 0.7, 1.0, "DISAGREE"),  # win 0.222 vs 0.5
        (0.45, 0.45, 1.0, "NEUTRAL"),  # win 0.5 == break-even
        (0.1, 0.1, 1.0, "NEUTRAL"),  # most paths resolved neither way
        (None, None, 1.0, "UNAVAILABLE"),
        (0.6, 0.3, 0.0, "NEUTRAL"),  # no usable RR
    ],
)
def test_evaluate_kronos(p_tp, p_sl, rr, expected):
    verdict, _win, _breakeven = evaluate_kronos(p_tp, p_sl, rr, 0.05)
    assert verdict == expected


def test_evaluate_kronos_reports_probabilities():
    verdict, win, breakeven = evaluate_kronos(0.6, 0.3, 2.0, 0.05)
    assert verdict == "AGREE"
    assert win == pytest.approx(2 / 3)
    assert breakeven == pytest.approx(1 / 3)


@pytest.mark.parametrize(
    ("kronos", "claude", "expected"),
    [
        ("AGREE", None, "TAKE"),
        ("AGREE", "TAKE", "TAKE"),
        ("AGREE", "WAIT", "WAIT"),
        ("AGREE", "SKIP", "SKIP"),
        ("DISAGREE", None, "SKIP"),
        ("DISAGREE", "TAKE", "SKIP"),
        ("NEUTRAL", None, "WAIT"),
        ("UNAVAILABLE", None, "WAIT"),
        ("UNAVAILABLE", "TAKE", "TAKE"),
    ],
)
def test_combine_verdicts(kronos, claude, expected):
    assert combine_verdicts(kronos, claude) == expected


def test_cost_estimate_uses_model_prices():
    usage = SimpleNamespace(
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=1_000_000,
    )
    # Opus 5.5: $4 in + $2 out + $0.20 cache read
    assert estimate_cost_usd("claude-opus-5-5", usage) == Decimal("6.2")
    # A dated alias is priced like its base model.
    assert estimate_cost_usd("claude-opus-5-5-preview", usage) == Decimal("6.2")


def test_unknown_model_is_priced_conservatively():
    usage = {"input_tokens": 1_000_000, "output_tokens": 0}
    assert estimate_cost_usd("claude-something-new", usage) >= estimate_cost_usd(
        "claude-opus-5-5", usage
    )
    assert max_review_cost_usd("claude-something-new") >= max_review_cost_usd("claude-opus-5-5")


def test_candles_payload_accepts_objects_and_dicts():
    naive = datetime(2026, 10, 1, 0, 0)
    rows = candles_payload(
        [
            SimpleNamespace(timestamp=naive, open=1, high=2, low=0.5, close=1.5, volume=None),
            {"time": 1790000000, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 3},
        ],
        lookback=10,
    )
    assert rows[0]["time"] == int(naive.replace(tzinfo=UTC).timestamp())
    assert rows[0]["volume"] == 0.0
    assert rows[1]["time"] == 1790000000


def test_candles_payload_keeps_only_the_lookback():
    assert len(candles_payload(_candles(100), lookback=64)) == 64


def test_snapshot_copies_candidate_fields():
    account_id = uuid.uuid4()
    snapshot = _snapshot(account_id)
    assert snapshot.direction == "long"
    assert snapshot.final_confidence == pytest.approx(0.61)
    assert snapshot.market_regime == "TRENDING"
    assert snapshot.context["setup_reason"] == "demand zone retest"
    assert snapshot.context["context_timeframes"] == ["H1", "H4"]
    assert len(snapshot.candles) == 64


# ---------------------------------------------------------------------------
# run_shadow_opinion
# ---------------------------------------------------------------------------


async def test_agreeing_forecast_without_key_records_take_and_disabled_claude():
    account_id = await _account_id()
    seen: list[httpx.Request] = []
    opinion_id = uuid.uuid4()

    outcome = await run_shadow_opinion(
        opinion_id, _snapshot(account_id), kronos_client=_kronos_client(seen=seen)
    )

    assert outcome.kronos_status == "OK"
    assert outcome.kronos_verdict == "AGREE"
    assert outcome.claude_status == "DISABLED"
    assert outcome.shadow_verdict == "TAKE"

    request = seen[0]
    assert str(request.url) == "https://kronos.test/forecast"
    assert request.headers["X-Kronos-Key"] == "kronos-secret"
    body = json.loads(request.content)
    assert body["direction"] == "BUY"
    assert body["stop_loss"] == 2090.0 and body["take_profit"] == 2120.0
    assert len(body["candles"]) == 64

    row = await _stored(opinion_id)
    assert row.kronos_model == "NeoQuasar/Kronos-mini"
    assert row.kronos_win_probability == pytest.approx(2 / 3)
    assert row.shadow_verdict == "TAKE"
    assert row.claude_cost_usd == 0


async def test_short_candidates_are_sent_as_sell():
    account_id = await _account_id()
    seen: list[httpx.Request] = []
    await run_shadow_opinion(
        uuid.uuid4(),
        _snapshot(account_id, direction="short", stop_loss=2110.0, take_profit=2080.0),
        kronos_client=_kronos_client(seen=seen),
    )
    assert json.loads(seen[0].content)["direction"] == "SELL"


async def test_claude_review_is_recorded_with_cost():
    account_id = await _account_id()
    claude, messages = _claude_client("WAIT")
    opinion_id = uuid.uuid4()

    outcome = await run_shadow_opinion(
        opinion_id, _snapshot(account_id), kronos_client=_kronos_client(), claude_client=claude
    )

    assert outcome.claude_status == "OK"
    assert outcome.claude_verdict == "WAIT"
    assert outcome.shadow_verdict == "WAIT"

    request = messages.calls[0]
    assert request["model"] == "claude-opus-5-5"
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert "thinking" not in request  # Opus 5.5: thinking is always on
    assert json.loads(request["messages"][0]["content"])["kronos"]["p_take_profit_first"] == 0.6

    row = await _stored(opinion_id)
    # 1200 * $4/M + 400 * $20/M
    assert row.claude_cost_usd == Decimal("0.0128")
    assert row.claude_reasons == ["trend aligned", "RR pays for the probability"]
    assert row.claude_input_tokens == 1200


async def test_haiku_requests_carry_no_fallback(monkeypatch):
    monkeypatch.setattr(settings, "falcon_claude_model", "claude-haiku-5-5")
    account_id = await _account_id()
    claude, messages = _claude_client("TAKE", model="claude-haiku-5-5")

    await run_shadow_opinion(
        uuid.uuid4(), _snapshot(account_id), kronos_client=_kronos_client(), claude_client=claude
    )

    assert "fallbacks" not in messages.calls[0]
    assert "betas" not in messages.calls[0]


async def test_disagreeing_forecast_skips_claude():
    account_id = await _account_id()
    claude, messages = _claude_client("TAKE")
    payload = {
        "model": "k",
        "p_take_profit_first": 0.1,
        "p_stop_loss_first": 0.8,
        "p_unresolved": 0.1,
    }

    outcome = await run_shadow_opinion(
        uuid.uuid4(),
        _snapshot(account_id),
        kronos_client=_kronos_client(payload),
        claude_client=claude,
    )

    assert outcome.kronos_verdict == "DISAGREE"
    assert outcome.claude_status == "SKIPPED"
    assert outcome.shadow_verdict == "SKIP"
    assert messages.calls == []


async def test_kronos_failure_is_recorded_not_raised():
    account_id = await _account_id()
    opinion_id = uuid.uuid4()

    outcome = await run_shadow_opinion(
        opinion_id,
        _snapshot(account_id),
        kronos_client=_kronos_client({"detail": "boom"}, status=500),
    )

    assert outcome.kronos_status == "ERROR"
    assert outcome.kronos_verdict == "UNAVAILABLE"
    assert outcome.shadow_verdict == "WAIT"
    row = await _stored(opinion_id)
    assert "kronos" in (row.error or "")


async def test_kronos_timeout_is_recorded(monkeypatch):
    monkeypatch.setattr(settings, "kronos_timeout_seconds", 0.05)
    account_id = await _account_id()

    async def slow_handler(request):
        await asyncio.sleep(1)
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(slow_handler))
    outcome = await run_shadow_opinion(uuid.uuid4(), _snapshot(account_id), kronos_client=client)

    assert outcome.kronos_status == "TIMEOUT"
    assert outcome.shadow_verdict == "WAIT"


async def test_budget_exhausted_blocks_the_review(monkeypatch):
    # Less than one worst-case review is left for today.
    monkeypatch.setattr(settings, "falcon_claude_daily_budget_usd", 0.01)
    account_id = await _account_id()

    claude, messages = _claude_client("TAKE")
    outcome = await run_shadow_opinion(
        uuid.uuid4(), _snapshot(account_id), kronos_client=_kronos_client(), claude_client=claude
    )

    assert outcome.claude_status == "BUDGET"
    assert messages.calls == []
    assert outcome.shadow_verdict == "TAKE"  # Kronos alone still agrees


async def test_claude_refusal_and_errors_are_recorded():
    account_id = await _account_id()

    refusing, _ = _claude_client("TAKE", stop_reason="refusal")
    refused = await run_shadow_opinion(
        uuid.uuid4(), _snapshot(account_id), kronos_client=_kronos_client(), claude_client=refusing
    )
    assert refused.claude_status == "REFUSED"
    assert refused.claude_verdict is None
    assert refused.shadow_verdict == "TAKE"

    failing, _ = _claude_client(error=RuntimeError("network down"))
    failed = await run_shadow_opinion(
        uuid.uuid4(), _snapshot(account_id), kronos_client=_kronos_client(), claude_client=failing
    )
    assert failed.claude_status == "ERROR"
    assert "network down" in failed.errors[0]


async def test_unreadable_claude_output_is_an_error():
    account_id = await _account_id()
    claude, messages = _claude_client("TAKE")
    messages.response.content = [SimpleNamespace(type="text", text="not json")]

    outcome = await run_shadow_opinion(
        uuid.uuid4(), _snapshot(account_id), kronos_client=_kronos_client(), claude_client=claude
    )
    assert outcome.claude_status == "ERROR"
    assert outcome.shadow_verdict == "TAKE"


# ---------------------------------------------------------------------------
# scheduling and decision links
# ---------------------------------------------------------------------------


async def test_schedule_is_a_no_op_when_off(monkeypatch):
    monkeypatch.setattr(settings, "falcon_mode", "off")
    assert (
        falcon.schedule_shadow_opinion(
            account_id=uuid.uuid4(),
            symbol="XAUUSD",
            timeframe="H1",
            candle_time=None,
            candles=_candles(),
            candidate=_candidate(),
        )
        is None
    )


async def test_schedule_never_raises_on_a_broken_candidate():
    assert (
        falcon.schedule_shadow_opinion(
            account_id=uuid.uuid4(),
            symbol="XAUUSD",
            timeframe="H1",
            candle_time=None,
            candles=_candles(),
            candidate={"direction": "long"},  # no entry / stop / target
        )
        is None
    )


async def test_schedule_runs_in_the_background(monkeypatch):
    account_id = await _account_id()

    async def fake_forecast(snapshot, *, client=None):
        return {
            "model": "k",
            "p_take_profit_first": 0.6,
            "p_stop_loss_first": 0.3,
            "p_unresolved": 0.1,
        }

    monkeypatch.setattr(falcon, "fetch_kronos_forecast", fake_forecast)

    opinion_id = falcon.schedule_shadow_opinion(
        account_id=account_id,
        symbol="XAUUSD",
        timeframe="H1",
        candle_time=None,
        candles=_candles(),
        candidate=_candidate(),
    )
    assert opinion_id is not None
    await falcon.wait_for_pending(timeout=5)

    row = await _stored(uuid.UUID(opinion_id))
    assert row.shadow_verdict == "TAKE"
    assert row.mode == "shadow"


async def test_decision_link_before_and_after_the_row_exists():
    account_id = await _account_id()
    early_id, late_id = uuid.uuid4(), uuid.uuid4()
    early_decision, late_decision = uuid.uuid4(), uuid.uuid4()

    # Linked before the opinion row is written: applied on insert.
    await falcon.link_decision(early_id, early_decision)
    await run_shadow_opinion(early_id, _snapshot(account_id), kronos_client=_kronos_client())
    assert (await _stored(early_id)).decision_id == early_decision

    # Linked after: updates the existing row.
    await run_shadow_opinion(late_id, _snapshot(account_id), kronos_client=_kronos_client())
    await falcon.link_decision(str(late_id), late_decision)
    assert (await _stored(late_id)).decision_id == late_decision
    assert late_id not in falcon._pending_links


async def test_link_decision_later_is_fire_and_forget():
    account_id = await _account_id()
    opinion_id, decision_id = uuid.uuid4(), uuid.uuid4()
    await run_shadow_opinion(opinion_id, _snapshot(account_id), kronos_client=_kronos_client())

    assert falcon.link_decision_later(opinion_id, decision_id) is None
    falcon.link_decision_later(None, decision_id)  # no opinion -> nothing to do
    await falcon.wait_for_pending(timeout=5)

    assert (await _stored(opinion_id)).decision_id == decision_id


# ---------------------------------------------------------------------------
# admin API
# ---------------------------------------------------------------------------


def _register(client) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Falcon Admin",
            "email": f"falcon-admin-{uuid.uuid4()}@example.com",
            "password": "StrongPass1",
        },
    )
    assert response.status_code == 201
    return response.json()


async def _promote(user_id: str) -> None:
    async with AsyncSessionLocal() as db:
        user = await db.get(User, uuid.UUID(user_id))
        user.role = UserRole.ADMIN
        await db.commit()


async def _seed_traded_opinion() -> uuid.UUID:
    account_id = await _account_id()
    async with AsyncSessionLocal() as db:
        account = await db.get(MT5Account, account_id)
        decision = AITradeDecision(
            user_id=account.user_id,
            account_id=account_id,
            symbol="XAUUSD",
            timeframe="H1",
            strategy="gold_supply_demand",
            direction="BUY",
            status="CLOSED",
        )
        db.add(decision)
        await db.flush()
        db.add(
            AILearningSample(
                decision_id=decision.id,
                user_id=account.user_id,
                account_id=account_id,
                result="WIN",
                net_profit=Decimal("12.5"),
                closed_at=datetime.now(UTC),
            )
        )
        await db.commit()
        decision_id = decision.id

    opinion_id = uuid.uuid4()
    await falcon.link_decision(opinion_id, decision_id)
    await run_shadow_opinion(opinion_id, _snapshot(account_id), kronos_client=_kronos_client())
    return opinion_id


def test_falcon_endpoints_require_admin(client):
    user = _register(client)
    headers = {"Authorization": f"Bearer {user['tokens']['access_token']}"}
    assert client.get("/api/v1/admin/falcon/summary", headers=headers).status_code == 403
    assert client.get("/api/v1/admin/falcon/opinions", headers=headers).status_code == 403


def test_falcon_endpoints_report_opinions_and_results(client):
    admin = _register(client)
    asyncio.run(_promote(admin["user"]["id"]))
    opinion_id = asyncio.run(_seed_traded_opinion())
    headers = {"Authorization": f"Bearer {admin['tokens']['access_token']}"}

    summary = client.get("/api/v1/admin/falcon/summary", headers=headers)
    assert summary.status_code == 200
    body = summary.json()
    assert body["mode"] == "shadow"
    assert body["by_shadow_verdict"]["TAKE"] >= 1
    assert body["realised_by_shadow_verdict"]["TAKE"]["wins"] >= 1
    assert body["claude"]["daily_budget_usd"] == 0.65

    opinions = client.get("/api/v1/admin/falcon/opinions?symbol=xauusd", headers=headers)
    assert opinions.status_code == 200
    item = next(i for i in opinions.json()["items"] if i["id"] == str(opinion_id))
    assert item["kronos"]["verdict"] == "AGREE"
    assert item["trade_result"] == "WIN"
    assert item["trade_net_profit"] == 12.5
    assert item["decision_status"] == "CLOSED"
