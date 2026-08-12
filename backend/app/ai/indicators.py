from collections.abc import Sequence


def _require_period(values: Sequence[float], period: int) -> None:
    if period <= 0:
        raise ValueError("Indicator period must be positive.")
    if len(values) < period:
        raise ValueError(f"At least {period} values are required.")


def simple_moving_average(values: Sequence[float], period: int) -> float:
    _require_period(values, period)
    return sum(values[-period:]) / period


def exponential_moving_average(values: Sequence[float], period: int) -> float:
    _require_period(values, period)
    multiplier = 2.0 / (period + 1.0)
    ema_value = sum(values[:period]) / period
    for value in values[period:]:
        ema_value = value * multiplier + ema_value * (1.0 - multiplier)
    return ema_value


def relative_strength_index(values: Sequence[float], period: int = 14) -> float:
    if len(values) < period + 1:
        raise ValueError(f"At least {period + 1} values are required.")

    changes = [
        values[index] - values[index - 1]
        for index in range(1, len(values))
    ]
    recent_changes = changes[-period:]
    average_gain = sum(max(change, 0.0) for change in recent_changes) / period
    average_loss = sum(abs(min(change, 0.0)) for change in recent_changes) / period

    if average_loss == 0.0:
        return 100.0
    if average_gain == 0.0:
        return 0.0

    relative_strength = average_gain / average_loss
    return 100.0 - (100.0 / (1.0 + relative_strength))


def average_true_range(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> float:
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("High, low, and close data lengths must match.")
    if len(closes) < period + 1:
        raise ValueError(f"At least {period + 1} candles are required.")

    true_ranges: list[float] = []
    for index in range(1, len(closes)):
        true_ranges.append(
            max(
                highs[index] - lows[index],
                abs(highs[index] - closes[index - 1]),
                abs(lows[index] - closes[index - 1]),
            )
        )

    return sum(true_ranges[-period:]) / period
