"""The live snapshot loop must keep account.last_synced_at moving.

It used to persist a snapshot only when its signature (balance, equity,
positions, prices) changed. An idle but healthy runner - flat account, no
open positions - therefore never wrote, last_synced_at froze, and the app
could not tell it apart from a dead runner. It now also refreshes the sync
time at least every APP_SNAPSHOT_HEARTBEAT_SECONDS.

That heartbeat must move last_synced_at only. A full snapshot persist goes
through apply_mt5_snapshot, which sets connection_status to CONNECTED; doing
that every minute would undo a Disconnect the user clicked in Settings.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.enums import ConnectionStatus, TradingMode
from app.database.session import AsyncSessionLocal, create_tables
from app.models.mt5_account import MT5Account
from app.models.user import User


@pytest.fixture
def runner():
    # The runner imports the Windows-only MetaTrader5 package.
    pytest.importorskip("MetaTrader5")
    from scripts import ai_demo_learning_runner

    return ai_demo_learning_runner


def test_persist_due_on_first_snapshot(runner):
    assert (
        runner.snapshot_persist_due(
            signature=(1,), last_signature=None, last_persisted_at=None, now=0.0
        )
        == runner.SNAPSHOT_PERSIST_FULL
    )


def test_persist_due_when_signature_changes(runner):
    assert (
        runner.snapshot_persist_due(
            signature=(2,), last_signature=(1,), last_persisted_at=100.0, now=100.5
        )
        == runner.SNAPSHOT_PERSIST_FULL
    )


def test_unchanged_snapshot_waits_for_the_heartbeat(runner):
    heartbeat = runner.APP_SNAPSHOT_HEARTBEAT_SECONDS

    assert (
        runner.snapshot_persist_due(
            signature=(1,),
            last_signature=(1,),
            last_persisted_at=100.0,
            now=100.0 + heartbeat - 0.1,
        )
        is None
    )
    assert (
        runner.snapshot_persist_due(
            signature=(1,),
            last_signature=(1,),
            last_persisted_at=100.0,
            now=100.0 + heartbeat,
        )
        == runner.SNAPSHOT_PERSIST_HEARTBEAT
    )


def test_heartbeat_is_one_minute(runner):
    assert runner.APP_SNAPSHOT_HEARTBEAT_SECONDS == 60.0


def _snapshot(balance: float = 1000.0, synced_at: float = 0.0):
    return SimpleNamespace(
        balance=balance,
        equity=balance,
        profit=0.0,
        margin=0.0,
        margin_free=balance,
        positions_count=0,
        positions=[],
        synced_at=synced_at,
    )


def _patch_loop(runner, monkeypatch, *, clock, step: float, balances: list[float]):
    writes: list[tuple[str, float]] = []
    readings = iter(balances)

    async def fake_mt5_to_thread(func, **kwargs):
        clock.now += step
        try:
            return _snapshot(next(readings), synced_at=clock.now)
        except StopIteration:
            raise asyncio.CancelledError from None

    async def fake_persist(*, account_info, snapshot):
        writes.append(("full", clock.now))

    async def fake_heartbeat(*, account_info, synced_at):
        writes.append(("heartbeat", synced_at))
        return True

    monkeypatch.setattr(runner, "mt5_to_thread", fake_mt5_to_thread)
    monkeypatch.setattr(runner, "persist_runtime_mt5_snapshot", fake_persist)
    monkeypatch.setattr(runner, "persist_runtime_mt5_heartbeat", fake_heartbeat)
    monkeypatch.setattr(
        runner, "time", SimpleNamespace(monotonic=lambda: clock.now)
    )
    monkeypatch.setattr(runner, "APP_SYNC_SECONDS", 0)
    return writes


async def test_idle_loop_writes_a_heartbeat_once_a_minute(runner, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    # Each read is 20 s after the previous one, nothing changing.
    writes = _patch_loop(
        runner, monkeypatch, clock=clock, step=20.0, balances=[1000.0] * 7
    )

    with pytest.raises(asyncio.CancelledError):
        await runner.app_live_snapshot_loop(
            account_info={"login": 1, "server": "Demo"}
        )

    # Reads at 20, 40, ..., 140 s: the first read is a full persist, then
    # one sync-time-only heartbeat per 60 s instead of nothing at all.
    assert writes == [("full", 20.0), ("heartbeat", 80.0), ("heartbeat", 140.0)]


async def test_changed_snapshot_still_persists_immediately(runner, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    writes = _patch_loop(
        runner,
        monkeypatch,
        clock=clock,
        step=1.0,
        balances=[1000.0, 1000.0, 1005.0],
    )

    with pytest.raises(asyncio.CancelledError):
        await runner.app_live_snapshot_loop(
            account_info={"login": 1, "server": "Demo"}
        )

    assert writes == [("full", 1.0), ("full", 3.0)]


async def test_skipped_heartbeat_still_waits_a_minute(runner, monkeypatch):
    # A DISCONNECTED account makes the heartbeat a no-op; the loop must
    # not then retry it on every 0.5 s read.
    clock = SimpleNamespace(now=0.0)
    writes = _patch_loop(
        runner, monkeypatch, clock=clock, step=20.0, balances=[1000.0] * 7
    )
    attempts: list[float] = []

    async def refused_heartbeat(*, account_info, synced_at):
        attempts.append(synced_at)
        return False

    monkeypatch.setattr(runner, "persist_runtime_mt5_heartbeat", refused_heartbeat)

    with pytest.raises(asyncio.CancelledError):
        await runner.app_live_snapshot_loop(
            account_info={"login": 1, "server": "Demo"}
        )

    assert writes == [("full", 20.0)]
    assert attempts == [80.0, 140.0]


# --------------------------------------------------------------------
# persist_runtime_mt5_heartbeat against the test database.
# --------------------------------------------------------------------


async def _account(status: ConnectionStatus, synced_at: datetime) -> dict:
    await create_tables()

    async with AsyncSessionLocal() as db:
        user = User(
            full_name="Heartbeat Test User",
            email=f"heartbeat-{uuid.uuid4()}@example.com",
            password_hash="not-a-real-hash",
        )
        db.add(user)
        await db.flush()

        account = MT5Account(
            user_id=user.id,
            account_name="Heartbeat Test Account",
            broker_name="Test Broker",
            server_name="Test-Server",
            encrypted_account_number="fake-blob",
            account_fingerprint=f"heartbeat-fp-{uuid.uuid4()}",
            trading_mode=TradingMode.DEMO,
            connection_status=status,
            last_synced_at=synced_at,
        )
        db.add(account)
        await db.commit()

        return {"account_id": account.id, "user_id": user.id}


async def _reload(account_id) -> MT5Account:
    async with AsyncSessionLocal() as db:
        return await db.get(MT5Account, account_id)


def _naive(value: datetime) -> datetime:
    # SQLite hands datetimes back without tzinfo.
    return value.replace(tzinfo=None)


async def test_heartbeat_does_not_override_a_user_disconnect(runner):
    earlier = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)
    account_info = await _account(ConnectionStatus.DISCONNECTED, earlier)

    written = await runner.persist_runtime_mt5_heartbeat(
        account_info=account_info,
        synced_at=earlier + timedelta(minutes=5),
    )

    account = await _reload(account_info["account_id"])
    assert written is False
    assert account.connection_status == ConnectionStatus.DISCONNECTED
    assert _naive(account.last_synced_at) == _naive(earlier)


async def test_heartbeat_moves_only_the_sync_time_on_a_connected_account(runner):
    earlier = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)
    account_info = await _account(ConnectionStatus.CONNECTED, earlier)
    before = await _reload(account_info["account_id"])
    later = earlier + timedelta(minutes=1)

    written = await runner.persist_runtime_mt5_heartbeat(
        account_info=account_info, synced_at=later
    )

    account = await _reload(account_info["account_id"])
    assert written is True
    assert account.connection_status == ConnectionStatus.CONNECTED
    assert _naive(account.last_synced_at) == _naive(later)
    assert account.last_connected_at == before.last_connected_at
    assert account.balance == before.balance


async def test_heartbeat_refuses_another_users_account(runner):
    earlier = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)
    account_info = await _account(ConnectionStatus.CONNECTED, earlier)

    with pytest.raises(RuntimeError, match="ownership mismatch"):
        await runner.persist_runtime_mt5_heartbeat(
            account_info={**account_info, "user_id": uuid.uuid4()},
            synced_at=earlier + timedelta(minutes=1),
        )

    account = await _reload(account_info["account_id"])
    assert _naive(account.last_synced_at) == _naive(earlier)
