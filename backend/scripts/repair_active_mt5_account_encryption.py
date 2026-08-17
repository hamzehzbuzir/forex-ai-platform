from __future__ import annotations

import asyncio

import MetaTrader5 as mt5
from sqlalchemy import select

from app.api.routes.mt5_accounts import account_response
from app.core.security import (
    EncryptionError,
    decrypt_text,
    encrypt_text,
    fingerprint_mt5_account,
)
from app.database.session import AsyncSessionLocal, dispose_engine
from app.models.mt5_account import MT5Account


def active_demo_identity() -> tuple[int, str]:
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")

    try:
        account = mt5.account_info()
        if account is None:
            raise RuntimeError("MT5 account information is unavailable.")
        if int(account.trade_mode) != int(mt5.ACCOUNT_TRADE_MODE_DEMO):
            raise RuntimeError("HARD BLOCK: the active MT5 account is not DEMO.")
        return int(account.login), str(account.server).strip()
    finally:
        mt5.shutdown()


async def repair() -> None:
    login, server = await asyncio.to_thread(active_demo_identity)
    fingerprint = fingerprint_mt5_account(
        server_name=server,
        account_number=str(login),
    )

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(MT5Account).where(
                MT5Account.account_fingerprint == fingerprint
            )
        )
        matches = list(result.scalars().all())
        if len(matches) != 1:
            raise RuntimeError(
                "Expected exactly one saved account matching the active "
                f"DEMO terminal; found {len(matches)}. No changes made."
            )

        account = matches[0]
        try:
            saved_login = decrypt_text(account.encrypted_account_number)
        except EncryptionError:
            saved_login = None

        if saved_login == str(login):
            print("The matching MT5 account already uses the active key.")
        else:
            account.encrypted_account_number = encrypt_text(str(login))
            await db.commit()
            print("Re-encrypted the matching MT5 DEMO account successfully.")

        all_accounts_result = await db.execute(
            select(MT5Account).where(MT5Account.user_id == account.user_id)
        )
        responses = [
            account_response(saved_account)
            for saved_account in all_accounts_result.scalars().all()
        ]
        unavailable = sum(
            item.masked_account_number == "Not available"
            for item in responses
        )

        print(f"Account ID: {account.id}")
        print(f"MT5 login: ****{str(login)[-4:]}")
        print(f"Server: {server}")
        print(f"Settings accounts serialized: {len(responses)}")
        print(f"Accounts requiring reconnect: {unavailable}")


async def main() -> None:
    try:
        await repair()
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
