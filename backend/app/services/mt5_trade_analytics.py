from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

_EPSILON = 1e-10


class ClosedTradeLike(Protocol):
    net_profit: float
    commission: float
    swap: float
    fee: float


@dataclass(frozen=True, slots=True)
class MT5TradeAnalytics:
    total_trades: int

    wins: int
    losses: int
    break_even: int

    win_rate: float | None

    net_profit: float

    winning_profit: float
    losing_profit: float

    average_win: float | None
    average_loss: float | None

    profit_factor: float | None

    commission: float
    swap: float
    fee: float
    trading_costs: float


def calculate_trade_analytics(
    trades: Iterable[ClosedTradeLike],
) -> MT5TradeAnalytics:

    trade_list = list(trades)

    total_trades = len(trade_list)

    winning_values: list[float] = []
    losing_values: list[float] = []

    break_even = 0

    commission = 0.0
    swap = 0.0
    fee = 0.0

    for trade in trade_list:

        pnl = float(
            trade.net_profit
        )

        commission += float(
            trade.commission
        )

        swap += float(
            trade.swap
        )

        fee += float(
            trade.fee
        )

        if pnl > _EPSILON:

            winning_values.append(
                pnl
            )

        elif pnl < -_EPSILON:

            losing_values.append(
                pnl
            )

        else:

            break_even += 1

    wins = len(
        winning_values
    )

    losses = len(
        losing_values
    )

    decided_trades = (
        wins + losses
    )

    win_rate = (
        (wins / decided_trades) * 100.0
        if decided_trades > 0
        else None
    )

    winning_profit = sum(
        winning_values
    )

    losing_profit = sum(
        losing_values
    )

    net_profit = sum(
        float(trade.net_profit)
        for trade in trade_list
    )

    average_win = (
        winning_profit / wins
        if wins > 0
        else None
    )

    average_loss = (
        losing_profit / losses
        if losses > 0
        else None
    )

    profit_factor = (
        winning_profit
        / abs(losing_profit)
        if losses > 0
        and abs(losing_profit) > _EPSILON
        else None
    )

    trading_costs = (
        commission
        + swap
        + fee
    )

    return MT5TradeAnalytics(
        total_trades=total_trades,

        wins=wins,
        losses=losses,
        break_even=break_even,

        win_rate=win_rate,

        net_profit=net_profit,

        winning_profit=(
            winning_profit
        ),

        losing_profit=(
            losing_profit
        ),

        average_win=(
            average_win
        ),

        average_loss=(
            average_loss
        ),

        profit_factor=(
            profit_factor
        ),

        commission=commission,
        swap=swap,
        fee=fee,

        trading_costs=(
            trading_costs
        ),
    )
