from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import MetaTrader5 as mt5

from sqlalchemy import select

from app.core.security import decrypt_text
from app.database.session import AsyncSessionLocal
from app.models.mt5_account import MT5Account
from app.models.mt5_deal import MT5Deal


ACCOUNT_ID = "14c447f0-134a-4219-a4a7-0f6dcb7cb73e"

TERMINAL_PATH = (
    r"C:\Program Files\MetaTrader 5\terminal64.exe"
)


async def main():
    from uuid import UUID

    account_uuid = UUID(
        ACCOUNT_ID
    )


    async with AsyncSessionLocal() as db:

        account = await db.get(
            MT5Account,
            account_uuid,
        )

        if account is None:
            raise RuntimeError(
                "MT5 account not found."
            )

        login = int(
            decrypt_text(
                account.encrypted_account_number
            )
        )

        expected_server = str(
            account.server_name
        )

        user_id = account.user_id


    if not mt5.initialize(
        path=TERMINAL_PATH
    ):
        raise RuntimeError(
            f"MT5 initialize failed: {mt5.last_error()}"
        )


    try:

        mt5_account = mt5.account_info()

        if mt5_account is None:
            raise RuntimeError(
                "MT5 account_info unavailable."
            )


        if int(mt5_account.login) != login:
            raise RuntimeError(
                "HARD BLOCK: MT5 login mismatch."
            )


        if str(mt5_account.server) != expected_server:
            raise RuntimeError(
                "HARD BLOCK: MT5 server mismatch."
            )


        if int(mt5_account.trade_mode) != int(
            mt5.ACCOUNT_TRADE_MODE_DEMO
        ):
            raise RuntimeError(
                "HARD BLOCK: account is not DEMO."
            )


        now = datetime.now(
            timezone.utc
        )

        deals = mt5.history_deals_get(
            now - timedelta(days=30),
            now + timedelta(minutes=5),
        )


        if deals is None:
            raise RuntimeError(
                "history_deals_get failed: "
                f"{mt5.last_error()}"
            )


        raw_deals = list(
            deals
        )


    finally:

        mt5.shutdown()


    print(
        "MT5 DEALS FOUND:",
        len(raw_deals),
    )


    async with AsyncSessionLocal() as db:

        result = await db.execute(
            select(MT5Deal).where(
                MT5Deal.user_id == user_id,
                MT5Deal.account_id == account_uuid,
            )
        )

        existing = {
            row.deal_ticket: row
            for row in result.scalars().all()
        }


        inserted = 0
        updated = 0

        captured_at = datetime.now(
            timezone.utc
        )


        for deal in raw_deals:

            timestamp = int(
                getattr(
                    deal,
                    "time",
                    0,
                )
                or 0
            )

            if timestamp <= 0:
                continue


            ticket = int(
                deal.ticket
            )

            row = existing.get(
                ticket
            )


            if row is None:

                row = MT5Deal(
                    user_id=user_id,
                    account_id=account_uuid,
                    deal_ticket=ticket,
                )

                db.add(row)

                inserted += 1

            else:

                updated += 1


            row.order_ticket = (
                int(deal.order)
                if int(deal.order or 0) != 0
                else None
            )

            row.position_id = (
                int(deal.position_id)
                if int(deal.position_id or 0) != 0
                else None
            )

            row.time_msc = (
                int(deal.time_msc)
                if int(deal.time_msc or 0) != 0
                else None
            )

            row.deal_type = int(
                deal.type
            )

            row.entry_type = int(
                deal.entry
            )

            row.magic = int(
                getattr(
                    deal,
                    "magic",
                    0,
                )
                or 0
            )

            row.reason = int(
                getattr(
                    deal,
                    "reason",
                    0,
                )
                or 0
            )

            symbol = str(
                getattr(
                    deal,
                    "symbol",
                    "",
                )
                or ""
            ).strip()

            row.symbol = (
                symbol or None
            )

            row.volume = Decimal(
                str(
                    float(
                        getattr(
                            deal,
                            "volume",
                            0.0,
                        )
                        or 0.0
                    )
                )
            )

            row.price = Decimal(
                str(
                    float(
                        getattr(
                            deal,
                            "price",
                            0.0,
                        )
                        or 0.0
                    )
                )
            )

            row.commission = Decimal(
                str(
                    float(
                        getattr(
                            deal,
                            "commission",
                            0.0,
                        )
                        or 0.0
                    )
                )
            )

            row.swap = Decimal(
                str(
                    float(
                        getattr(
                            deal,
                            "swap",
                            0.0,
                        )
                        or 0.0
                    )
                )
            )

            row.profit = Decimal(
                str(
                    float(
                        getattr(
                            deal,
                            "profit",
                            0.0,
                        )
                        or 0.0
                    )
                )
            )

            row.fee = Decimal(
                str(
                    float(
                        getattr(
                            deal,
                            "fee",
                            0.0,
                        )
                        or 0.0
                    )
                )
            )

            comment = str(
                getattr(
                    deal,
                    "comment",
                    "",
                )
                or ""
            ).strip()

            row.comment = (
                comment or None
            )

            external_id = str(
                getattr(
                    deal,
                    "external_id",
                    "",
                )
                or ""
            ).strip()

            row.external_id = (
                external_id or None
            )

            row.executed_at = (
                datetime.fromtimestamp(
                    timestamp,
                    tz=timezone.utc,
                )
            )

            row.captured_at = (
                captured_at
            )


        await db.commit()


    print(
        "INSERTED:",
        inserted,
    )

    print(
        "UPDATED :",
        updated,
    )

    print("")
    print(
        "REAL MT5 HISTORY SYNC = PASS"
    )

    print(
        "NO ORDER_CHECK."
    )

    print(
        "NO ORDER_SEND."
    )

    print(
        "NO TRADE CHANGED."
    )


if __name__ == "__main__":
    asyncio.run(main())