from datetime import datetime, timedelta, timezone
from math import sin

from app.schemas.ai_analysis import Candle


def build_demo_candles(
    *,
    count: int = 90,
    start_price: float = 2300.0,
) -> list[Candle]:
    if count < 60:
        raise ValueError("Demo data requires at least 60 candles.")

    now = datetime.now(timezone.utc)
    candles: list[Candle] = []
    previous_close = start_price

    for index in range(count):
        drift = 0.42
        wave = sin(index / 4.5) * 0.55
        move = drift + wave

        open_price = previous_close
        close_price = max(0.01, open_price + move)
        high_price = max(open_price, close_price) + 0.45 + abs(wave) * 0.20
        low_price = min(open_price, close_price) - 0.40 - abs(wave) * 0.15

        candles.append(
            Candle(
                timestamp=now - timedelta(minutes=15 * (count - index)),
                open=round(open_price, 5),
                high=round(high_price, 5),
                low=round(max(0.01, low_price), 5),
                close=round(close_price, 5),
                volume=1000.0 + index * 7.0,
            )
        )

        previous_close = close_price

    return candles
