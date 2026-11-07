"""The live snapshot loop must keep account.last_synced_at moving.

It used to persist a snapshot only when its signature (balance, equity,
positions, prices) changed. An idle but healthy runner - flat account, no
open positions - therefore never wrote, last_synced_at froze, and the app
could not tell it apart from a dead runner. It now also persists at least
every APP_SNAPSHOT_HEARTBEAT_SECONDS.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest


@pytest.fixture
def runner():
    # The runner imports the Windows-only MetaTrader5 package.
    pytest.importorskip("MetaTrader5")
    from scripts import ai_demo_learning_runner

    return ai_demo_learning_runner


def test_persist_due_on_first_snapshot(runner):
    assert runner.snapshot_persist_due(
        signature=(1,), last_signature=None, last_persisted_at=None, now=0.0
    )


def test_persist_due_when_signature_changes(runner):
    assert runner.snapshot_persist_due(
        signature=(2,), last_signature=(1,), last_persisted_at=100.0, now=100.5
    )


def test_unchanged_snapshot_waits_for_the_heartbeat(runner):
    heartbeat = runner.APP_SNAPSHOT_HEARTBEAT_SECONDS

    assert not runner.snapshot_persist_due(
        signature=(1,),
        last_signature=(1,),
        last_persisted_at=100.0,
        now=100.0 + heartbeat - 0.1,
    )
    assert runner.snapshot_persist_due(
        signature=(1,),
        last_signature=(1,),
        last_persisted_at=100.0,
        now=100.0 + heartbeat,
    )


def test_heartbeat_is_one_minute(runner):
    assert runner.APP_SNAPSHOT_HEARTBEAT_SECONDS == 60.0


def _snapshot(balance: float = 1000.0):
    return SimpleNamespace(
        balance=balance,
        equity=balance,
        profit=0.0,
        margin=0.0,
        margin_free=balance,
        positions_count=0,
        positions=[],
    )


async def test_idle_loop_persists_once_a_minute(runner, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    persisted: list[float] = []
    balances = iter([1000.0] * 7)

    async def fake_mt5_to_thread(func, **kwargs):
        # Each read is 20 s after the previous one.
        clock.now += 20.0
        try:
            return _snapshot(next(balances))
        except StopIteration:
            raise asyncio.CancelledError from None

    async def fake_persist(*, account_info, snapshot):
        persisted.append(clock.now)

    monkeypatch.setattr(runner, "mt5_to_thread", fake_mt5_to_thread)
    monkeypatch.setattr(runner, "persist_runtime_mt5_snapshot", fake_persist)
    monkeypatch.setattr(
        runner, "time", SimpleNamespace(monotonic=lambda: clock.now)
    )
    monkeypatch.setattr(runner, "APP_SYNC_SECONDS", 0)

    with pytest.raises(asyncio.CancelledError):
        await runner.app_live_snapshot_loop(
            account_info={"login": 1, "server": "Demo"}
        )

    # Reads at 20, 40, ..., 140 s with nothing changing: the first read
    # persists, then one write per 60 s instead of none at all.
    assert persisted == [20.0, 80.0, 140.0]


async def test_changed_snapshot_still_persists_immediately(runner, monkeypatch):
    clock = SimpleNamespace(now=0.0)
    persisted: list[float] = []
    balances = iter([1000.0, 1000.0, 1005.0])

    async def fake_mt5_to_thread(func, **kwargs):
        clock.now += 1.0
        try:
            return _snapshot(next(balances))
        except StopIteration:
            raise asyncio.CancelledError from None

    async def fake_persist(*, account_info, snapshot):
        persisted.append(clock.now)

    monkeypatch.setattr(runner, "mt5_to_thread", fake_mt5_to_thread)
    monkeypatch.setattr(runner, "persist_runtime_mt5_snapshot", fake_persist)
    monkeypatch.setattr(
        runner, "time", SimpleNamespace(monotonic=lambda: clock.now)
    )
    monkeypatch.setattr(runner, "APP_SYNC_SECONDS", 0)

    with pytest.raises(asyncio.CancelledError):
        await runner.app_live_snapshot_loop(
            account_info={"login": 1, "server": "Demo"}
        )

    assert persisted == [1.0, 3.0]
