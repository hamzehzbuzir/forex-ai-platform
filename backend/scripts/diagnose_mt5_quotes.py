from app.integrations.mt5 import mt5
from app.services.mt5_multi_timeframe import DEFAULT_TERMINAL_PATH


def main() -> None:
    if not mt5.initialize(path=DEFAULT_TERMINAL_PATH):
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        for symbol in ("EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "XAUUSD"):
            info = mt5.symbol_info(symbol)
            tick = mt5.symbol_info_tick(symbol)
            if info is None or tick is None:
                print(f"{symbol}: unavailable")
                continue
            print(
                f"{symbol}: bid={tick.bid} ask={tick.ask} last={tick.last} "
                f"point={info.point} spread={info.spread} "
                f"spread_float={info.spread_float} time_msc={tick.time_msc}"
            )
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
