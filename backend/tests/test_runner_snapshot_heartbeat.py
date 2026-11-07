"""The live snapshot loop must keep account.last_synced_at moving.

It used to persist a snapshot only when its signature (balance, equity,
positions, prices) changed. An idle but healthy runner - flat account, no
open positions - therefore never wrote, last_synced_at froze, and the app
could not tell it apart from a dead runner. It now also refreshes the sync
time at least every APP_SNAPSHOT_HEARTBEAT_SECONDS.

That heartbeat must move last_synced_at only. A full snapshot persist goes
through apply_mt5_snapshot, which sets connection_status to CONNECTED; doing
that every minute would undo a Disconnect the user clicked in Settings.

The full persist has the same problem, and with an open position it runs on
nearly every 0.5 s read, so it also leaves an account that is not CONNECTED
untouched. A disconnected account is looked up at most once a minute, and a
write that raises backs off instead of retrying on every read.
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
from app.services.mt5_service import MT5AccountSnapshot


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
        return True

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


async def _run_loop(runner):
    with pytest.raises(asyncio.CancelledError):
        await runner.app_live_snapshot_loop(
            account_info={"login": 1, "server": "Demo"}
        )


async def test_disconnected_account_with_an_open_position_is_checked_once_a_minute(
    runner, monkeypatch
):
    # An open position changes the snapshot on every read. While the account
    # is DISCONNECTED the full persist is refused, and the loop must not ask
    # again on every read.
    clock = SimpleNamespace(now=0.0)
    _patch_loop(
        runner,
        monkeypatch,
        clock=clock,
        step=10.0,
        balances=[1000.0 + i for i in range(10)],
    )
    attempts: list[float] = []

    async def refused_persist(*, account_info, snapshot):
        attempts.append(clock.now)
        return False

    monkeypatch.setattr(runner, "persist_runtime_mt5_snapshot", refused_persist)

    await _run_loop(runner)

    # Reads at 10, 20, ..., 100 s: one lookup, then the next a minute later.
    assert attempts == [10.0, 70.0]


async def test_full_writes_resume_once_the_account_is_connected_again(
    runner, monkeypatch
):
    clock = SimpleNamespace(now=0.0)
    _patch_loop(
        runner,
        monkeypatch,
        clock=clock,
        step=10.0,
        balances=[1000.0 + i for i in range(10)],
    )
    answers = iter([False, True, True, True, True])
    attempts: list[tuple[float, bool]] = []

    async def persist(*, account_info, snapshot):
        written = next(answers)
        attempts.append((clock.now, written))
        return written

    monkeypatch.setattr(runner, "persist_runtime_mt5_snapshot", persist)

    await _run_loop(runner)

    assert attempts == [
        (10.0, False),
        (70.0, True),
        (80.0, True),
        (90.0, True),
        (100.0, True),
    ]


async def test_failing_heartbeat_backs_off_instead_of_retrying_every_read(
    runner, monkeypatch, capsys
):
    clock = SimpleNamespace(now=0.0)
    writes = _patch_loop(
        runner, monkeypatch, clock=clock, step=5.0, balances=[1000.0] * 26
    )
    attempts: list[float] = []

    async def broken_heartbeat(*, account_info, synced_at):
        attempts.append(clock.now)
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(runner, "persist_runtime_mt5_heartbeat", broken_heartbeat)

    await _run_loop(runner)

    # Reads every 5 s up to 130 s. Without a backoff the heartbeat would be
    # retried on every read from 65 s on.
    assert writes == [("full", 5.0)]
    assert attempts == [65.0, 125.0]
    assert capsys.readouterr().out.count("APP LIVE SYNC WARNING") == 2


async def test_failing_full_write_backs_off(runner, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    _patch_loop(
        runner,
        monkeypatch,
        clock=clock,
        step=1.0,
        balances=[1000.0 + i for i in range(25)],
    )
    attempts: list[float] = []

    async def broken_persist(*, account_info, snapshot):
        attempts.append(clock.now)
        raise RuntimeError("database unreachable")

    monkeypatch.setattr(runner, "persist_runtime_mt5_snapshot", broken_persist)

    await _run_loop(runner)

    backoff = runner.APP_SNAPSHOT_FAILURE_BACKOFF_SECONDS
    assert attempts == [1.0, 1.0 + backoff, 1.0 + 2 * backoff]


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


# --------------------------------------------------------------------
# persist_runtime_mt5_snapshot against the test database.
# --------------------------------------------------------------------


def _changed_snapshot(synced_at: datetime) -> MT5AccountSnapshot:
    return MT5AccountSnapshot(
        connected_at=synced_at,
        synced_at=synced_at,
        balance=1234.56,
        equity=1240.0,
        profit=5.44,
        positions_count=0,
        positions=(),
    )


async def test_changed_snapshot_does_not_override_a_user_disconnect(runner):
    earlier = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)
    account_info = await _account(ConnectionStatus.DISCONNECTED, earlier)
    before = await _reload(account_info["account_id"])

    written = await runner.persist_runtime_mt5_snapshot(
        account_info=account_info,
        snapshot=_changed_snapshot(earlier + timedelta(seconds=30)),
    )

    account = await _reload(account_info["account_id"])
    assert written is False
    assert account.connection_status == ConnectionStatus.DISCONNECTED
    assert _naive(account.last_synced_at) == _naive(earlier)
    assert account.last_connected_at == before.last_connected_at
    assert account.balance == before.balance


async def test_changed_snapshot_is_written_to_a_connected_account(runner):
    earlier = datetime(2026, 11, 7, 9, 0, tzinfo=UTC)
    account_info = await _account(ConnectionStatus.CONNECTED, earlier)
    later = earlier + timedelta(seconds=30)

    written = await runner.persist_runtime_mt5_snapshot(
        account_info=account_info,
        snapshot=_changed_snapshot(later),
    )

    account = await _reload(account_info["account_id"])
    assert written is True
    assert account.connection_status == ConnectionStatus.CONNECTED
    assert _naive(account.last_synced_at) == _naive(later)
    assert float(account.balance) == pytest.approx(1234.56)


# --------------------------------------------------------------------
# load_dynamic_risk_limits: a disconnected account never trades.
# --------------------------------------------------------------------


async def _risk_limits_for(runner, monkeypatch, *, status: ConnectionStatus, ai_on: bool):
    account_info = await _account(status, datetime(2026, 11, 7, 9, 0, tzinfo=UTC))
    async with AsyncSessionLocal() as db:
        account = await db.get(MT5Account, account_info["account_id"])
        account.ai_trading_enabled = ai_on
        await db.commit()

    monkeypatch.setenv("AI_MT5_ACCOUNT_ID", str(account_info["account_id"]))
    return await runner.load_dynamic_risk_limits()


async def test_disconnected_account_never_trades_even_with_ai_on(runner, monkeypatch):
    limits = await _risk_limits_for(
        runner, monkeypatch, status=ConnectionStatus.DISCONNECTED, ai_on=True
    )

    assert limits["ai_trading_enabled"] is False
    assert limits["account_connected"] is False
    assert "not marked CONNECTED" in runner.ai_paused_reason(limits)


async def test_connected_account_keeps_its_ai_switch(runner, monkeypatch):
    on = await _risk_limits_for(
        runner, monkeypatch, status=ConnectionStatus.CONNECTED, ai_on=True
    )
    off = await _risk_limits_for(
        runner, monkeypatch, status=ConnectionStatus.CONNECTED, ai_on=False
    )

    assert on["ai_trading_enabled"] is True
    assert off["ai_trading_enabled"] is False
    assert "safety switch is off" in runner.ai_paused_reason(off)


def test_account_is_connected_accepts_enum_or_text(runner):
    assert runner.account_is_connected(
        SimpleNamespace(connection_status=ConnectionStatus.CONNECTED)
    )
    assert runner.account_is_connected(SimpleNamespace(connection_status="connected"))
    assert not runner.account_is_connected(
        SimpleNamespace(connection_status=ConnectionStatus.DISCONNECTED)
    )
    assert not runner.account_is_connected(SimpleNamespace(connection_status=None))
    assert not runner.account_is_connected(SimpleNamespace())
