from __future__ import annotations

import uuid

import pytest

from app.services import mt5_demo_execution as execmod
from app.services.mt5_demo_execution import (
    MT5DemoExecutionError,
    _claim_decision_execution,
    send_demo_market_order,
)


@pytest.fixture(autouse=True)
def _isolated_lock_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(execmod, "_IDEMPOTENCY_DIR", tmp_path / "execution_locks")


def test_claim_decision_execution_succeeds_once():
    decision_id = uuid.uuid4()
    lock_path = _claim_decision_execution(decision_id)
    assert lock_path.exists()


def test_claim_decision_execution_rejects_a_second_claim_for_the_same_decision():
    decision_id = uuid.uuid4()
    _claim_decision_execution(decision_id)

    with pytest.raises(MT5DemoExecutionError, match="already been executed"):
        _claim_decision_execution(decision_id)


def test_claim_decision_execution_is_independent_per_decision():
    first = _claim_decision_execution(uuid.uuid4())
    second = _claim_decision_execution(uuid.uuid4())
    assert first != second
    assert first.exists() and second.exists()


def test_send_demo_market_order_releases_the_lock_when_execution_fails(monkeypatch):
    decision_id = uuid.uuid4()

    def _fails(**kwargs):
        raise MT5DemoExecutionError("simulated: spread too wide")

    monkeypatch.setattr(execmod, "_send_demo_market_order_impl", _fails)

    with pytest.raises(MT5DemoExecutionError, match="spread too wide"):
        send_demo_market_order(
            decision_id=decision_id,
            symbol="XAUUSD",
            direction="BUY",
            volume=0.01,
            stop_loss=2400.0,
            take_profit=2420.0,
            expected_login=1,
            expected_server="Test-Server",
        )

    lock_path = execmod._IDEMPOTENCY_DIR / f"{decision_id.hex}.lock"
    assert not lock_path.exists(), "a failed attempt must release the lock so a legitimate retry can proceed"


def test_send_demo_market_order_keeps_the_lock_after_a_successful_execution(monkeypatch):
    decision_id = uuid.uuid4()
    sentinel = object()

    monkeypatch.setattr(
        execmod, "_send_demo_market_order_impl", lambda **kwargs: sentinel
    )

    result = send_demo_market_order(
        decision_id=decision_id,
        symbol="XAUUSD",
        direction="BUY",
        volume=0.01,
        stop_loss=2400.0,
        take_profit=2420.0,
        expected_login=1,
        expected_server="Test-Server",
    )

    assert result is sentinel
    lock_path = execmod._IDEMPOTENCY_DIR / f"{decision_id.hex}.lock"
    assert lock_path.exists(), "a successfully executed decision must never be executable again"


def test_send_demo_market_order_rejects_a_duplicate_call_without_touching_mt5(monkeypatch):
    decision_id = uuid.uuid4()
    impl_calls = []

    monkeypatch.setattr(
        execmod,
        "_send_demo_market_order_impl",
        lambda **kwargs: impl_calls.append(1) or object(),
    )

    send_demo_market_order(
        decision_id=decision_id,
        symbol="XAUUSD",
        direction="BUY",
        volume=0.01,
        stop_loss=2400.0,
        take_profit=2420.0,
        expected_login=1,
        expected_server="Test-Server",
    )
    assert len(impl_calls) == 1

    # A second call for the SAME decision_id - simulating a retry after a
    # lost response, or a race between two processes - must be rejected
    # before it ever reaches MT5, not just blocked by a later position check.
    with pytest.raises(MT5DemoExecutionError, match="already been executed"):
        send_demo_market_order(
            decision_id=decision_id,
            symbol="XAUUSD",
            direction="BUY",
            volume=0.01,
            stop_loss=2400.0,
            take_profit=2420.0,
            expected_login=1,
            expected_server="Test-Server",
        )
    assert len(impl_calls) == 1, "the duplicate call must never reach the actual execution path"
