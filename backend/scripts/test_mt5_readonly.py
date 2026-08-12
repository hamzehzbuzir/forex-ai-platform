from datetime import datetime, timezone

import MetaTrader5 as mt5


TERMINAL_PATH = r"C:\Program Files\MetaTrader 5\terminal64.exe"


def main() -> None:
    print("Connecting to MetaTrader 5...")

    if not mt5.initialize(path=TERMINAL_PATH):
        code, message = mt5.last_error()
        raise SystemExit(
            f"MT5 initialization failed: {code} - {message}"
        )

    try:
        terminal = mt5.terminal_info()
        account = mt5.account_info()

        if terminal is None:
            raise RuntimeError(
                f"Terminal information unavailable: {mt5.last_error()}"
            )

        if account is None:
            raise RuntimeError(
                "No MT5 account is logged in. "
                f"MT5 error: {mt5.last_error()}"
            )

        login_text = str(account.login)
        masked_login = (
            "*" * max(0, len(login_text) - 4)
            + login_text[-4:]
        )

        print("MT5 connected successfully.")
        print(f"Terminal connected: {terminal.connected}")
        print(f"Account: {masked_login}")
        print(f"Server: {account.server}")
        print(f"Balance: {account.balance}")
        print(f"Currency: {account.currency}")

        symbols = mt5.symbols_get()

        if symbols is None:
            raise RuntimeError(
                f"Cannot read MT5 symbols: {mt5.last_error()}"
            )

        gold_symbols = [
            symbol.name
            for symbol in symbols
            if (
                "XAU" in symbol.name.upper()
                or "GOLD" in symbol.name.upper()
            )
        ]

        print(f"Gold symbols found: {gold_symbols[:20]}")

        symbol_name = next(
            (
                name
                for name in gold_symbols
                if name.upper() == "XAUUSD"
            ),
            gold_symbols[0] if gold_symbols else None,
        )

        if not symbol_name:
            raise RuntimeError(
                "No XAUUSD or Gold symbol was found "
                "on this broker account."
            )

        if not mt5.symbol_select(symbol_name, True):
            raise RuntimeError(
                f"Cannot select {symbol_name}: "
                f"{mt5.last_error()}"
            )

        # Start at position 1 to avoid using the current
        # unfinished M15 candle.
        rates = mt5.copy_rates_from_pos(
            symbol_name,
            mt5.TIMEFRAME_M15,
            1,
            80,
        )

        if rates is None:
            raise RuntimeError(
                f"Cannot read candles: {mt5.last_error()}"
            )

        if len(rates) < 60:
            raise RuntimeError(
                f"Only {len(rates)} candles were returned. "
                "At least 60 are required."
            )

        print(
            f"Received {len(rates)} real M15 candles "
            f"for {symbol_name}."
        )

        print("Latest completed candles:")

        for candle in rates[-3:]:
            candle_time = datetime.fromtimestamp(
                int(candle["time"]),
                tz=timezone.utc,
            )

            print(
                candle_time.isoformat(),
                f"O={candle['open']}",
                f"H={candle['high']}",
                f"L={candle['low']}",
                f"C={candle['close']}",
                f"Spread={candle['spread']}",
            )

        print("READ-ONLY TEST PASSED")

    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
