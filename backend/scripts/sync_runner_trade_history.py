from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import MetaTrader5 as mt5

from app.api.routes.mt5_accounts import sync_mt5_deals
from app.database.session import AsyncSessionLocal, dispose_engine
from app.models.mt5_account import MT5Account
from app.services.mt5_service import _deal_from_mt5
from scripts.ai_demo_learning_runner import TERMINAL_PATH

ACCOUNT_ID = "14c447f0-134a-4219-a4a7-0f6dcb7cb73e"
USER_ID = "9de6e0e0-13d2-4f42-bd29-a017a9353dfa"
POSITION_TICKET = 10019179416


def read_deals():
    if not mt5.initialize(path=TERMINAL_PATH):
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        deals = mt5.history_deals_get(position=POSITION_TICKET)
        if deals is None:
            raise RuntimeError(f"MT5 history read failed: {mt5.last_error()}")
        captured_at = datetime.now(UTC)
        return tuple(_deal_from_mt5(deal, captured_at) for deal in deals)
    finally:
        mt5.shutdown()


async def main() -> None:
    deals = await asyncio.to_thread(read_deals)
    if not deals:
        raise RuntimeError("No MT5 deals found for the selected position.")

    async with AsyncSessionLocal() as db:
        account = await db.get(MT5Account, ACCOUNT_ID)
        if account is None:
            raise RuntimeError("Configured account was not found.")
        await sync_mt5_deals(
            db,
            account=account,
            user_id=USER_ID,
            deals=deals,
        )
        await db.commit()
        print(f"Synchronized {len(deals)} MT5 deals for position {POSITION_TICKET}.")

    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
