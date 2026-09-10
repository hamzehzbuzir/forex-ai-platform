"""The contract that matters here is that logging can never break
trading, so most of these tests are about malformed input surviving
rather than about happy-path correctness."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.services.ai_signal_evaluation_log import (
    OUTCOMES,
    build_evaluation_row,
    record_signal_evaluation,
)

ACCOUNT = uuid4()


def base_kwargs(**overrides):
    kwargs = {
        "account_id": ACCOUNT,
        "symbol": "AUDJPY",
        "strategy": "carry_trade",
        "timeframe": "H1",
        "direction": "long",
        "outcome": "ACCEPTED",
    }
    kwargs.update(overrides)
    return kwargs


def test_accepted_signal_row_carries_every_level() -> None:
    row = build_evaluation_row(
        **base_kwargs(
            decision_id=uuid4(),
            candle_time=datetime(2026, 9, 10, 12, 0, tzinfo=UTC),
            market_regime="trending",
            session="london",
            bid=95.100,
            ask=95.130,
            spread_price=0.03,
            raw_entry=95.130,
            raw_stop_loss=94.800,
            raw_take_profit=95.790,
            final_entry=95.130,
            final_stop_loss=94.750,
            final_take_profit=95.890,
            final_risk_reward=2.0,
            executed=True,
            meta={"favored_direction": "up", "swap_long": 5.6},
        )
    )

    assert row["outcome"] == "ACCEPTED"
    assert row["executed"] is True
    assert row["final_stop_loss"] == Decimal("94.750")
    assert row["final_risk_reward"] == Decimal("2.0")
    assert row["meta"]["swap_long"] == 5.6
    assert isinstance(row["id"], UUID)


def test_rejected_signal_keeps_the_reason_and_is_not_executed() -> None:
    # This is the whole point of the table: the rejected rows are the
    # ones that were previously printed and thrown away.
    row = build_evaluation_row(
        **base_kwargs(
            outcome="PRECISION_PLAN",
            reject_reason="STOP_TOO_FAR_WAIT_OR_REJECT",
            raw_entry=95.13,
            raw_stop_loss=94.80,
        )
    )

    assert row["outcome"] == "PRECISION_PLAN"
    assert row["reject_reason"] == "STOP_TOO_FAR_WAIT_OR_REJECT"
    assert row["executed"] is False
    assert row["decision_id"] is None
    assert row["final_stop_loss"] is None


def test_unknown_outcome_becomes_error_rather_than_an_unqueryable_row() -> None:
    row = build_evaluation_row(**base_kwargs(outcome="something_new", reject_reason="ctx"))

    assert row["outcome"] == "ERROR"
    assert "unknown outcome" in row["reject_reason"]
    assert "ctx" in row["reject_reason"]


@pytest.mark.parametrize("bad_price", [None, float("nan"), "not-a-number", object()])
def test_unusable_prices_are_dropped_not_raised(bad_price) -> None:
    # MT5 structures and strategy metadata really do produce all of these.
    # A row missing a price is still worth keeping.
    row = build_evaluation_row(**base_kwargs(bid=bad_price, raw_entry=bad_price))

    assert row["bid"] is None
    assert row["raw_entry"] is None


def test_meta_values_that_cannot_be_serialised_are_stringified() -> None:
    row = build_evaluation_row(**base_kwargs(meta={"ts": datetime(2026, 9, 10, tzinfo=UTC), "n": 3}))

    assert row["meta"]["n"] == 3
    assert isinstance(row["meta"]["ts"], str)


def test_every_outcome_the_runner_can_emit_is_accepted() -> None:
    for outcome in OUTCOMES:
        assert build_evaluation_row(**base_kwargs(outcome=outcome))["outcome"] == outcome


class _ExplodingSession:
    """Stands in for a database that is down mid-session."""

    async def execute(self, *args, **kwargs):
        raise RuntimeError("connection reset")

    async def commit(self):
        raise RuntimeError("connection reset")

    async def rollback(self):
        return None


class _RecordingSession:
    def __init__(self) -> None:
        self.executed = []
        self.committed = False

    async def execute(self, statement):
        self.executed.append(statement)
        return None

    async def commit(self):
        self.committed = True

    async def rollback(self):
        return None


@pytest.mark.asyncio
async def test_a_database_failure_returns_false_instead_of_raising() -> None:
    # If this ever raises, a dead database takes the trading loop down
    # with it - which is far worse than losing an analytics row.
    written = await record_signal_evaluation(_ExplodingSession(), **base_kwargs())

    assert written is False


@pytest.mark.asyncio
async def test_malformed_input_returns_false_instead_of_raising() -> None:
    written = await record_signal_evaluation(
        _RecordingSession(), **base_kwargs(account_id="not-a-uuid")
    )

    assert written is False


@pytest.mark.asyncio
async def test_a_good_row_is_inserted_and_committed() -> None:
    session = _RecordingSession()

    written = await record_signal_evaluation(session, **base_kwargs())

    assert written is True
    assert session.committed is True
    assert len(session.executed) == 1
