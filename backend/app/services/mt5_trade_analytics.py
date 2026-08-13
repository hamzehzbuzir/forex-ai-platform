from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

_EPSILON = 1e-10


class ClosedTradeLike(Protocol):
    position_id: int
    net_profit: float
    commission: float
    swap: float
    fee: float
    opened_at: datetime
    closed_at: datetime


@dataclass(frozen=True, slots=True)
class MT5BalancePoint:
    timestamp: datetime
    balance: float
    net_profit: float | None
    trade_count: int


@dataclass(frozen=True, slots=True)
class MT5DailyPerformance:
    date: date
    net_profit: float
    trades: int
    wins: int
    losses: int
    ending_balance: float | None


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

    starting_balance: float | None
    ending_balance: float | None
    maximum_drawdown: float
    maximum_drawdown_percent: float | None
    balance_curve: tuple[MT5BalancePoint, ...]
    daily_performance: tuple[MT5DailyPerformance, ...]


def calculate_trade_analytics(
    trades: Iterable[ClosedTradeLike],
    *,
    current_balance: float | None = None,
) -> MT5TradeAnalytics:

    trade_list = sorted(
        trades,
        key=lambda trade: (
            trade.closed_at,
            trade.position_id,
        ),
    )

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

    starting_balance = (
        float(current_balance) - net_profit
        if current_balance is not None
        else None
    )

    running_balance = starting_balance
    peak_balance = starting_balance
    maximum_drawdown = 0.0
    maximum_drawdown_percent: float | None = None
    balance_curve: list[MT5BalancePoint] = []
    daily_rows: dict[date, dict[str, float | int]] = {}

    if trade_list and starting_balance is not None:
        balance_curve.append(
            MT5BalancePoint(
                timestamp=min(
                    trade.opened_at
                    for trade in trade_list
                ),
                balance=starting_balance,
                net_profit=None,
                trade_count=0,
            )
        )

    for trade_count, trade in enumerate(trade_list, start=1):
        pnl = float(trade.net_profit)

        if running_balance is not None:
            running_balance += pnl
            peak_balance = max(
                peak_balance
                if peak_balance is not None
                else running_balance,
                running_balance,
            )

            drawdown = max(
                0.0,
                peak_balance - running_balance,
            )

            if drawdown > maximum_drawdown:
                maximum_drawdown = drawdown
                maximum_drawdown_percent = (
                    drawdown / peak_balance * 100.0
                    if peak_balance > _EPSILON
                    else None
                )

            balance_curve.append(
                MT5BalancePoint(
                    timestamp=trade.closed_at,
                    balance=running_balance,
                    net_profit=pnl,
                    trade_count=trade_count,
                )
            )

        day = trade.closed_at.date()
        daily = daily_rows.setdefault(
            day,
            {
                "net_profit": 0.0,
                "trades": 0,
                "wins": 0,
                "losses": 0,
            },
        )
        daily["net_profit"] = float(daily["net_profit"]) + pnl
        daily["trades"] = int(daily["trades"]) + 1

        if pnl > _EPSILON:
            daily["wins"] = int(daily["wins"]) + 1
        elif pnl < -_EPSILON:
            daily["losses"] = int(daily["losses"]) + 1

        if running_balance is not None:
            daily["ending_balance"] = running_balance

    daily_performance = tuple(
        MT5DailyPerformance(
            date=day,
            net_profit=float(row["net_profit"]),
            trades=int(row["trades"]),
            wins=int(row["wins"]),
            losses=int(row["losses"]),
            ending_balance=(
                float(row["ending_balance"])
                if "ending_balance" in row
                else None
            ),
        )
        for day, row in sorted(daily_rows.items())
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

        starting_balance=(
            starting_balance
        ),

        ending_balance=(
            float(current_balance)
            if current_balance is not None
            else None
        ),

        maximum_drawdown=(
            maximum_drawdown
        ),

        maximum_drawdown_percent=(
            maximum_drawdown_percent
        ),

        balance_curve=tuple(
            balance_curve
        ),

        daily_performance=(
            daily_performance
        ),
    )
