from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import MetaTrader5 as mt5
from dotenv import load_dotenv
from sqlalchemy import select

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKER_ENV_PATH = BACKEND_ROOT / ".env.production-worker"

if not WORKER_ENV_PATH.is_file():
    raise RuntimeError(
        "Missing .env.production-worker. Create the secure local worker "
        "profile before linking MT5 to production."
    )

load_dotenv(WORKER_ENV_PATH, override=True)
os.environ["DEBUG"] = "false"

from app.api.routes.mt5_accounts import (  # noqa: E402
    apply_mt5_snapshot,
    sync_mt5_deals,
    sync_mt5_position_snapshots,
)
from app.core.enums import (  # noqa: E402
    ConnectionStatus,
    TradingMode,
    UserRole,
    UserStatus,
)
from app.core.security import (  # noqa: E402
    encrypt_text,
    fingerprint_mt5_account,
)
from app.database.session import AsyncSessionLocal  # noqa: E402
from app.models.mt5_account import MT5Account  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.mt5_service import _deal_from_mt5  # noqa: E402
from scripts.ai_demo_learning_runner import (  # noqa: E402
    DEFAULT_ACCOUNT_ID,
    TERMINAL_PATH,
    read_runtime_mt5_snapshot,
)


def _read_demo_terminal_identity() -> tuple[int, str, str]:
    if not mt5.initialize(path=TERMINAL_PATH):
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")

    try:
        terminal = mt5.terminal_info()
        account = mt5.account_info()

        if terminal is None or account is None:
            raise RuntimeError("MT5 terminal or account information is unavailable.")
        if not bool(terminal.connected):
            raise RuntimeError("MT5 terminal is disconnected.")
        if int(account.trade_mode) != int(mt5.ACCOUNT_TRADE_MODE_DEMO):
            raise RuntimeError("HARD BLOCK: the active MT5 account is not DEMO.")

        return (
            int(account.login),
            str(account.server).strip(),
            str(account.company or "MetaQuotes").strip(),
        )
    finally:
        mt5.shutdown()


def _read_deal_history(
    *,
    expected_login: int,
    expected_server: str,
):
    if not mt5.initialize(path=TERMINAL_PATH):
        raise RuntimeError(f"MT5 history initialize failed: {mt5.last_error()}")

    try:
        account = mt5.account_info()
        if account is None:
            raise RuntimeError("MT5 account information is unavailable.")
        if int(account.login) != expected_login:
            raise RuntimeError("HARD BLOCK: MT5 login changed during worker linking.")
        if str(account.server).strip() != expected_server:
            raise RuntimeError("HARD BLOCK: MT5 server changed during worker linking.")
        if int(account.trade_mode) != int(mt5.ACCOUNT_TRADE_MODE_DEMO):
            raise RuntimeError("HARD BLOCK: MT5 account changed away from DEMO.")

        captured_at = datetime.now(UTC)
        history = mt5.history_deals_get(
            datetime(2000, 1, 1, tzinfo=UTC),
            captured_at,
        )
        if history is None:
            raise RuntimeError(f"MT5 deal history failed: {mt5.last_error()}")

        return tuple(_deal_from_mt5(deal, captured_at) for deal in history)
    finally:
        mt5.shutdown()


async def link_worker() -> None:
    admin_email = os.getenv(
        "AI_PRODUCTION_ADMIN_EMAIL",
        "hamzehabuzir@gmail.com",
    ).strip().lower()

    login, server, broker = await asyncio.to_thread(
        _read_demo_terminal_identity
    )
    snapshot = await asyncio.to_thread(
        read_runtime_mt5_snapshot,
        expected_login=login,
        expected_server=server,
    )
    deals = await asyncio.to_thread(
        _read_deal_history,
        expected_login=login,
        expected_server=server,
    )

    account_id = UUID(DEFAULT_ACCOUNT_ID)
    fingerprint = fingerprint_mt5_account(
        server_name=server,
        account_number=str(login),
    )

    async with AsyncSessionLocal() as db:
        user_result = await db.execute(
            select(User).where(User.email == admin_email)
        )
        user = user_result.scalar_one_or_none()

        if user is None:
            raise RuntimeError("Production admin account was not found.")
        if user.role != UserRole.ADMIN or user.status != UserStatus.ACTIVE:
            raise RuntimeError("Production worker owner must be an active admin.")

        account_result = await db.execute(
            select(MT5Account).where(
                MT5Account.user_id == user.id,
                MT5Account.account_fingerprint == fingerprint,
            )
        )
        account = account_result.scalar_one_or_none()

        if account is None:
            occupied = await db.get(MT5Account, account_id)
            if occupied is not None:
                raise RuntimeError(
                    "Configured production worker account ID is already occupied."
                )

            account = MT5Account(
                id=account_id,
                user_id=user.id,
                account_name="ForexAI Admin Demo",
                broker_name=broker,
                server_name=server,
                encrypted_account_number=encrypt_text(str(login)),
                account_fingerprint=fingerprint,
                trading_mode=TradingMode.DEMO,
                connection_status=ConnectionStatus.CONNECTED,
                maximum_open_trades=10,
                risk_per_trade_percent=0.25,
                maximum_daily_loss_percent=2.0,
                ai_trading_enabled=True,
            )
            db.add(account)
        else:
            if account.id != account_id:
                raise RuntimeError(
                    "The existing production Demo account uses a different "
                    "worker ID. Refusing to create a duplicate."
                )
            account.account_name = "ForexAI Admin Demo"
            account.broker_name = broker
            account.server_name = server
            account.encrypted_account_number = encrypt_text(str(login))
            account.trading_mode = TradingMode.DEMO
            account.connection_status = ConnectionStatus.CONNECTED
            account.maximum_open_trades = 10
            account.risk_per_trade_percent = 0.25
            account.maximum_daily_loss_percent = 2.0
            account.ai_trading_enabled = True

        apply_mt5_snapshot(account, snapshot)
        await db.flush()

        await sync_mt5_position_snapshots(
            db,
            account=account,
            user_id=user.id,
            positions=snapshot.positions,
        )
        await sync_mt5_deals(
            db,
            account=account,
            user_id=user.id,
            deals=deals,
        )
        await db.commit()

        print("Production admin Demo worker linked.")
        print(f"Account ID: {account.id}")
        print(f"MT5 login: ****{str(login)[-4:]}")
        print(f"Server: {server}")
        print(f"Open positions synced: {len(snapshot.positions)}")
        print(f"Historical deals synced: {len(deals)}")
        print("Maximum simultaneous trades: 10")
        print("Risk per trade: 0.25%")
        print("Daily loss limit: 2.00%")
        print("Trading mode: DEMO ONLY")


if __name__ == "__main__":
    asyncio.run(link_worker())
