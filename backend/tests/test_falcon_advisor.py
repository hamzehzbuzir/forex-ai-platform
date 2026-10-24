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
    # Generous by default: every test shares one database, and reviews that
    # keep their reservation would otherwise use up "today" for later tests.
    # Budget tests set their own limit relative to what is already spent.
    monkeypatch.setattr(settings, "falcon_claude_daily_budget_usd", 100.0)
    monkeypatch.setattr(settings, "falcon_agree_margin", 0.05)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    falcon._pending_links.clear()
    falcon._clients.clear()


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
    assert body["spread"] == 0.3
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
    assert "cache_control" not in request  # nothing shared is long enough to cache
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
    assert body["runner"]["mode"] == "shadow"
    assert body["runner"]["last_opinion_at"] is not None
    assert body["runner"]["config"]["claude_daily_budget_usd"] == 100.0
    assert body["runner"]["last_kronos_model"] == "NeoQuasar/Kronos-mini"
    assert body["by_shadow_verdict"]["TAKE"] >= 1
    assert body["realised_by_shadow_verdict"]["TAKE"]["wins"] >= 1
    assert body["api_process_config"]["claude_daily_budget_usd"] == 100.0
    assert body["claude_spend"]["today_usd"] >= 0

    opinions = client.get("/api/v1/admin/falcon/opinions?symbol=xauusd", headers=headers)
    assert opinions.status_code == 200
    item = next(i for i in opinions.json()["items"] if i["id"] == str(opinion_id))
    assert item["kronos"]["verdict"] == "AGREE"
    assert item["trade_result"] == "WIN"
    assert item["trade_net_profit"] == 12.5
    assert item["decision_status"] == "CLOSED"


# ---------------------------------------------------------------------------
# review fixes: fallback billing, late links, spend ledger
# ---------------------------------------------------------------------------


def test_model_price_prefers_the_longest_matching_id():
    assert falcon.model_price("claude-opus-5-5-20261001") == falcon.MODEL_PRICES["claude-opus-5-5"]
    assert falcon.model_price("claude-opus-5-20260601") == falcon.MODEL_PRICES["claude-opus-5"]


def test_fallback_billing_counts_the_declined_attempt():
    usage = SimpleNamespace(
        input_tokens=1400,
        output_tokens=150,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
        iterations=[
            SimpleNamespace(
                type="message",
                model=None,
                input_tokens=1400,
                output_tokens=900,
                cache_creation_input_tokens=0,
                cache_read_input_tokens=0,
            ),
            SimpleNamespace(
                type="fallback_message",
                model="claude-opus-4-8",
                input_tokens=1400,
                output_tokens=150,
                cache_creation_input_tokens=0,
                cache_read_input_tokens=0,
            ),
        ],
    )
    cost = estimate_cost_usd("claude-opus-4-8", usage, requested_model="claude-opus-5-5")
    # declined Opus 5.5 attempt: 1400*4 + 900*20; served Opus 4.8: 1400*5 + 150*25
    assert cost == Decimal(str(round((1400 * 4 + 900 * 20 + 1400 * 5 + 150 * 25) / 1e6, 6)))
    assert falcon.usage_tokens(usage) == (2800, 1050)


def test_input_tokens_include_cache_reads_and_writes():
    usage = {
        "input_tokens": 3,
        "output_tokens": 10,
        "cache_creation_input_tokens": 1400,
        "cache_read_input_tokens": 7,
    }
    assert falcon.usage_tokens(usage) == (1410, 10)


def test_budget_reserve_covers_a_fallback_attempt():
    single = Decimal(
        str(round(falcon._worst_attempt(falcon.MODEL_PRICES["claude-opus-5-5"]) / 1e6, 6))
    )
    assert max_review_cost_usd("claude-opus-5-5") > single
    haiku_single = falcon._worst_attempt(falcon.MODEL_PRICES["claude-haiku-5-5"]) / 1e6
    assert max_review_cost_usd("claude-haiku-5-5") == Decimal(str(round(haiku_single, 6)))


class _CommitHookSession:
    """AsyncSessionLocal wrapper that runs a hook just before each commit."""

    def __init__(self, before_commit=None, fail_commit=False):
        self.before_commit = before_commit
        self.fail_commit = fail_commit

    def __call__(self):
        outer = self

        class _Ctx:
            async def __aenter__(self):
                self.session = AsyncSessionLocal()
                real = await self.session.__aenter__()
                original_commit = real.commit

                async def commit():
                    if outer.before_commit:
                        hook, outer.before_commit = outer.before_commit, None
                        hook()
                    if outer.fail_commit:
                        raise RuntimeError("disk quota exceeded")
                    await original_commit()

                real.commit = commit
                return real

            async def __aexit__(self, *exc):
                return await self.session.__aexit__(*exc)

        return _Ctx()


async def test_link_arriving_while_the_insert_commits_is_not_lost():
    account_id = await _account_id()
    opinion_id, decision_id = uuid.uuid4(), uuid.uuid4()

    def link_arrives():
        # what link_decision does when its UPDATE ran before this commit
        falcon._pending_links[opinion_id] = decision_id

    await run_shadow_opinion(
        opinion_id,
        _snapshot(account_id),
        kronos_client=_kronos_client(),
        session_factory=_CommitHookSession(before_commit=link_arrives),
    )

    assert (await _stored(opinion_id)).decision_id == decision_id
    assert opinion_id not in falcon._pending_links


async def test_failed_insert_drops_its_pending_link():
    account_id = await _account_id()
    opinion_id = uuid.uuid4()
    falcon._pending_links[opinion_id] = uuid.uuid4()

    await run_shadow_opinion(
        opinion_id,
        _snapshot(account_id),
        kronos_client=_kronos_client(),
        session_factory=_CommitHookSession(fail_commit=True),
    )

    assert opinion_id not in falcon._pending_links


async def test_no_paid_review_without_a_saved_reservation():
    # The database answers reads but rejects writes: the review's budget
    # cannot be reserved, so Claude must not be called at all.
    account_id = await _account_id()
    claude, messages = _claude_client("TAKE")

    outcome = await run_shadow_opinion(
        uuid.uuid4(),
        _snapshot(account_id),
        kronos_client=_kronos_client(),
        claude_client=claude,
        session_factory=_CommitHookSession(fail_commit=True),
    )

    assert outcome.claude_status == "ERROR"
    assert outcome.claude_cost_usd == 0
    assert messages.calls == []
    assert outcome.shadow_verdict == "TAKE"  # Kronos alone still agrees


async def test_concurrent_reviews_cannot_share_the_last_reservation(monkeypatch):
    async with AsyncSessionLocal() as db:
        already = await falcon.claude_spent_today_usd(db)
    reserve = max_review_cost_usd("claude-opus-5-5")
    # room for exactly one reservation
    monkeypatch.setattr(
        settings, "falcon_claude_daily_budget_usd", float(already + reserve + Decimal("0.001"))
    )
    account_id = await _account_id()
    claude, messages = _claude_client("TAKE")
    real_create = messages.create

    async def slow_create(**kwargs):
        await asyncio.sleep(0.05)  # the second review checks while the first is in flight
        return await real_create(**kwargs)

    messages.create = slow_create
    first, second = await asyncio.gather(
        run_shadow_opinion(
            uuid.uuid4(),
            _snapshot(account_id),
            kronos_client=_kronos_client(),
            claude_client=claude,
        ),
        run_shadow_opinion(
            uuid.uuid4(),
            _snapshot(account_id),
            kronos_client=_kronos_client(),
            claude_client=claude,
        ),
    )

    assert sorted([first.claude_status, second.claude_status]) == ["BUDGET", "OK"]
    assert len(messages.calls) == 1


async def test_reserved_row_is_replaced_by_the_real_review():
    account_id = await _account_id()
    opinion_id = uuid.uuid4()
    claude, messages = _claude_client("TAKE")
    seen_during_call: list[AIShadowOpinion] = []
    real_create = messages.create

    async def create_and_peek(**kwargs):
        seen_during_call.append(await _stored(opinion_id))
        return await real_create(**kwargs)

    messages.create = create_and_peek
    await run_shadow_opinion(
        opinion_id, _snapshot(account_id), kronos_client=_kronos_client(), claude_client=claude
    )

    reserved = seen_during_call[0]
    assert reserved.claude_status == "PENDING"
    assert reserved.claude_cost_usd == max_review_cost_usd("claude-opus-5-5")
    final = await _stored(opinion_id)
    assert final.claude_status == "OK"
    assert final.claude_cost_usd == Decimal("0.0128")
    assert final.context["falcon"]["claude_model"] == "claude-opus-5-5"


async def test_timeouts_keep_their_reservation_other_errors_cost_nothing():
    account_id = await _account_id()

    class APITimeoutError(Exception):
        pass

    timing_out, _ = _claude_client(error=APITimeoutError("read timeout"))
    timed_out_id = uuid.uuid4()
    await run_shadow_opinion(
        timed_out_id,
        _snapshot(account_id),
        kronos_client=_kronos_client(),
        claude_client=timing_out,
    )
    assert (await _stored(timed_out_id)).claude_cost_usd == max_review_cost_usd("claude-opus-5-5")

    failing, _ = _claude_client(error=RuntimeError("connection refused"))
    failed_id = uuid.uuid4()
    await run_shadow_opinion(
        failed_id, _snapshot(account_id), kronos_client=_kronos_client(), claude_client=failing
    )
    assert (await _stored(failed_id)).claude_cost_usd == 0


async def test_kronos_busy_answers_are_retried(monkeypatch):
    monkeypatch.setattr(falcon, "KRONOS_BUSY_RETRY_SECONDS", 0.01)
    account_id = await _account_id()
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503, json={"detail": "busy"})
        return httpx.Response(
            200,
            json={
                "model": "k",
                "p_take_profit_first": 0.6,
                "p_stop_loss_first": 0.3,
                "p_unresolved": 0.1,
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    outcome = await run_shadow_opinion(uuid.uuid4(), _snapshot(account_id), kronos_client=client)

    assert calls["n"] == 3
    assert outcome.kronos_status == "OK"


async def test_shared_claude_client_is_reused(monkeypatch):
    built = []

    class FakeAnthropic:
        def is_closed(self):  # a method, as on the real SDK client
            return False

    monkeypatch.setattr(falcon, "_make_claude_client", lambda: built.append(1) or FakeAnthropic())
    first = await falcon._shared_claude_client()
    second = await falcon._shared_claude_client()
    assert first is second
    assert len(built) == 1


# ---------------------------------------------------------------------------
# third review: SDK retries, transport errors, links during a review
# ---------------------------------------------------------------------------


def test_claude_client_does_not_retry(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-test")
    client = falcon._make_claude_client()
    assert client.max_retries == 0  # one budget reservation covers one request


async def test_dropped_connection_keeps_its_reservation():
    import anthropic
    import httpx2

    account_id = await _account_id()
    error = anthropic.APIConnectionError(
        request=httpx2.Request("POST", "https://api.anthropic.com")
    )
    dropping, _ = _claude_client(error=error)
    opinion_id = uuid.uuid4()

    await run_shadow_opinion(
        opinion_id, _snapshot(account_id), kronos_client=_kronos_client(), claude_client=dropping
    )

    row = await _stored(opinion_id)
    assert row.claude_status == "ERROR"
    assert row.claude_cost_usd == max_review_cost_usd("claude-opus-5-5")


async def test_link_that_failed_during_the_review_is_applied_when_it_finishes():
    account_id = await _account_id()
    opinion_id, decision_id = uuid.uuid4(), uuid.uuid4()
    claude, messages = _claude_client("TAKE")
    real_create = messages.create

    class BrokenSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, *args, **kwargs):
            raise ConnectionError("database restarting")

    async def create_with_failed_link(**kwargs):
        # the decision is saved while Claude is thinking, but its UPDATE fails
        await falcon.link_decision(opinion_id, decision_id, session_factory=BrokenSession)
        return await real_create(**kwargs)

    messages.create = create_with_failed_link
    await run_shadow_opinion(
        opinion_id, _snapshot(account_id), kronos_client=_kronos_client(), claude_client=claude
    )

    assert (await _stored(opinion_id)).decision_id == decision_id
    assert opinion_id not in falcon._pending_links
