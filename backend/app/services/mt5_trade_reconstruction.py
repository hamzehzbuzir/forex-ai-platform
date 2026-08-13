from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

# MT5 deal constants.
DEAL_TYPE_BUY = 0
DEAL_TYPE_SELL = 1

DEAL_ENTRY_IN = 0
DEAL_ENTRY_OUT = 1
DEAL_ENTRY_INOUT = 2
DEAL_ENTRY_OUT_BY = 3


_EPSILON = 1e-10


class DealLike(Protocol):
    deal_ticket: int
    position_id: int | None
    time_msc: int | None

    deal_type: int
    entry_type: int

    symbol: str | None

    volume: float
    price: float

    commission: float
    swap: float
    profit: float
    fee: float

    executed_at: datetime


@dataclass(frozen=True, slots=True)
class MT5ClosedTrade:
    position_id: int
    symbol: str
    side: str

    volume: float

    average_entry_price: float
    average_exit_price: float

    opened_at: datetime
    closed_at: datetime

    gross_profit: float
    commission: float
    swap: float
    fee: float
    net_profit: float

    deal_tickets: tuple[int, ...]
    close_deal_tickets: tuple[int, ...]


@dataclass(slots=True)
class _OpenTradeState:
    position_id: int
    symbol: str
    side: str

    open_volume: float = 0.0

    opened_volume_total: float = 0.0
    closed_volume_total: float = 0.0

    entry_value_total: float = 0.0
    exit_value_total: float = 0.0

    gross_profit: float = 0.0
    commission: float = 0.0
    swap: float = 0.0
    fee: float = 0.0

    opened_at: datetime | None = None
    closed_at: datetime | None = None

    deal_tickets: list[int] | None = None
    close_deal_tickets: list[int] | None = None

    def __post_init__(self) -> None:
        if self.deal_tickets is None:
            self.deal_tickets = []

        if self.close_deal_tickets is None:
            self.close_deal_tickets = []


def _side_from_deal_type(
    deal_type: int,
) -> str | None:

    if deal_type == DEAL_TYPE_BUY:
        return "BUY"

    if deal_type == DEAL_TYPE_SELL:
        return "SELL"

    return None


def _is_trade_deal(
    deal: DealLike,
) -> bool:

    if deal.deal_type not in (
        DEAL_TYPE_BUY,
        DEAL_TYPE_SELL,
    ):
        return False

    if deal.entry_type not in (
        DEAL_ENTRY_IN,
        DEAL_ENTRY_OUT,
        DEAL_ENTRY_INOUT,
        DEAL_ENTRY_OUT_BY,
    ):
        return False

    if not deal.position_id:
        return False

    if float(deal.volume) <= _EPSILON:
        return False

    return True


def _sort_key(
    deal: DealLike,
) -> tuple[datetime, int, int]:

    return (
        deal.executed_at,
        int(deal.time_msc or 0),
        int(deal.deal_ticket),
    )


def _add_ticket(
    state: _OpenTradeState,
    ticket: int,
) -> None:

    assert state.deal_tickets is not None

    if ticket not in state.deal_tickets:
        state.deal_tickets.append(ticket)


def _add_close_ticket(
    state: _OpenTradeState,
    ticket: int,
) -> None:

    assert state.close_deal_tickets is not None

    if ticket not in state.close_deal_tickets:
        state.close_deal_tickets.append(ticket)


def _new_state(
    *,
    deal: DealLike,
    side: str,
    volume: float,
    commission: float | None = None,
    fee: float | None = None,
) -> _OpenTradeState:

    state = _OpenTradeState(
        position_id=int(deal.position_id),
        symbol=(deal.symbol or "").strip(),
        side=side,
        open_volume=volume,
        opened_volume_total=volume,
        entry_value_total=(
            float(deal.price) * volume
        ),
        commission=(
            float(deal.commission)
            if commission is None
            else commission
        ),
        swap=0.0,
        fee=(
            float(deal.fee)
            if fee is None
            else fee
        ),
        gross_profit=0.0,
        opened_at=deal.executed_at,
    )

    _add_ticket(
        state,
        int(deal.deal_ticket),
    )

    return state


def _apply_entry(
    state: _OpenTradeState,
    deal: DealLike,
) -> None:

    volume = float(deal.volume)

    state.open_volume += volume
    state.opened_volume_total += volume

    state.entry_value_total += (
        float(deal.price) * volume
    )

    state.gross_profit += float(
        deal.profit
    )

    state.commission += float(
        deal.commission
    )

    state.swap += float(
        deal.swap
    )

    state.fee += float(
        deal.fee
    )

    if (
        state.opened_at is None
        or deal.executed_at < state.opened_at
    ):
        state.opened_at = deal.executed_at

    _add_ticket(
        state,
        int(deal.deal_ticket),
    )


def _apply_exit(
    state: _OpenTradeState,
    deal: DealLike,
    *,
    closing_volume: float,
    commission: float | None = None,
    swap: float | None = None,
    profit: float | None = None,
    fee: float | None = None,
) -> None:

    if closing_volume <= _EPSILON:
        return

    state.open_volume -= closing_volume

    if state.open_volume < _EPSILON:
        state.open_volume = 0.0

    state.closed_volume_total += (
        closing_volume
    )

    state.exit_value_total += (
        float(deal.price)
        * closing_volume
    )

    state.gross_profit += (
        float(deal.profit)
        if profit is None
        else profit
    )

    state.commission += (
        float(deal.commission)
        if commission is None
        else commission
    )

    state.swap += (
        float(deal.swap)
        if swap is None
        else swap
    )

    state.fee += (
        float(deal.fee)
        if fee is None
        else fee
    )

    state.closed_at = deal.executed_at

    _add_ticket(
        state,
        int(deal.deal_ticket),
    )

    _add_close_ticket(
        state,
        int(deal.deal_ticket),
    )


def _finalize(
    state: _OpenTradeState,
) -> MT5ClosedTrade:

    if state.opened_at is None:
        raise ValueError(
            "Closed trade has no opening time."
        )

    if state.closed_at is None:
        raise ValueError(
            "Closed trade has no closing time."
        )

    if (
        state.opened_volume_total
        <= _EPSILON
    ):
        raise ValueError(
            "Closed trade has no opening volume."
        )

    if (
        state.closed_volume_total
        <= _EPSILON
    ):
        raise ValueError(
            "Closed trade has no closing volume."
        )

    average_entry_price = (
        state.entry_value_total
        / state.opened_volume_total
    )

    average_exit_price = (
        state.exit_value_total
        / state.closed_volume_total
    )

    net_profit = (
        state.gross_profit
        + state.commission
        + state.swap
        + state.fee
    )

    return MT5ClosedTrade(
        position_id=state.position_id,
        symbol=state.symbol,
        side=state.side,

        volume=state.closed_volume_total,

        average_entry_price=(
            average_entry_price
        ),

        average_exit_price=(
            average_exit_price
        ),

        opened_at=state.opened_at,
        closed_at=state.closed_at,

        gross_profit=state.gross_profit,
        commission=state.commission,
        swap=state.swap,
        fee=state.fee,
        net_profit=net_profit,

        deal_tickets=tuple(
            state.deal_tickets or []
        ),

        close_deal_tickets=tuple(
            state.close_deal_tickets
            or []
        ),
    )


def reconstruct_closed_trades(
    deals: Iterable[DealLike],
) -> list[MT5ClosedTrade]:

    filtered = [
        deal
        for deal in deals
        if _is_trade_deal(deal)
    ]

    filtered.sort(
        key=_sort_key
    )

    states: dict[
        int,
        _OpenTradeState,
    ] = {}

    closed: list[MT5ClosedTrade] = []

    for deal in filtered:

        position_id = int(
            deal.position_id
        )

        side = _side_from_deal_type(
            int(deal.deal_type)
        )

        if side is None:
            continue

        entry_type = int(
            deal.entry_type
        )

        volume = float(
            deal.volume
        )

        state = states.get(
            position_id
        )

        # ----------------------------------------------------
        # Normal entry / scale-in
        # ----------------------------------------------------

        if entry_type == DEAL_ENTRY_IN:

            if state is None:

                states[position_id] = (
                    _new_state(
                        deal=deal,
                        side=side,
                        volume=volume,
                    )
                )

                continue

            if state.side == side:

                _apply_entry(
                    state,
                    deal,
                )

                continue

            # Defensive fallback:
            # if MT5 supplies an opposite IN while a
            # state is still open, do not invent a close.
            # Keep both semantics safe by ignoring it here.
            continue

        # ----------------------------------------------------
        # Normal exit / partial exit / close-by
        # ----------------------------------------------------

        if entry_type in (
            DEAL_ENTRY_OUT,
            DEAL_ENTRY_OUT_BY,
        ):

            if state is None:
                continue

            closing_volume = min(
                state.open_volume,
                volume,
            )

            _apply_exit(
                state,
                deal,
                closing_volume=(
                    closing_volume
                ),
            )

            if (
                state.open_volume
                <= _EPSILON
            ):

                closed.append(
                    _finalize(state)
                )

                states.pop(
                    position_id,
                    None,
                )

            continue

        # ----------------------------------------------------
        # INOUT = close old position and potentially open
        # reverse position with remaining execution volume.
        # ----------------------------------------------------

        if entry_type == DEAL_ENTRY_INOUT:

            if state is None:

                states[position_id] = (
                    _new_state(
                        deal=deal,
                        side=side,
                        volume=volume,
                    )
                )

                continue

            old_open_volume = (
                state.open_volume
            )

            closing_volume = min(
                old_open_volume,
                volume,
            )

            remaining_volume = max(
                0.0,
                volume - closing_volume,
            )

            if volume > _EPSILON:

                closing_ratio = (
                    closing_volume
                    / volume
                )

                opening_ratio = (
                    remaining_volume
                    / volume
                )
            else:
                closing_ratio = 0.0
                opening_ratio = 0.0

            # Profit and swap belong to the
            # position being closed.
            #
            # Commission/fee may cover the entire
            # reversal execution, so split those
            # proportionally by volume.
            close_commission = (
                float(deal.commission)
                * closing_ratio
            )

            close_fee = (
                float(deal.fee)
                * closing_ratio
            )

            _apply_exit(
                state,
                deal,
                closing_volume=(
                    closing_volume
                ),
                commission=(
                    close_commission
                ),
                swap=float(
                    deal.swap
                ),
                profit=float(
                    deal.profit
                ),
                fee=close_fee,
            )

            if (
                state.open_volume
                <= _EPSILON
            ):

                closed.append(
                    _finalize(state)
                )

                states.pop(
                    position_id,
                    None,
                )

            if (
                remaining_volume
                > _EPSILON
            ):

                opening_commission = (
                    float(
                        deal.commission
                    )
                    * opening_ratio
                )

                opening_fee = (
                    float(deal.fee)
                    * opening_ratio
                )

                states[position_id] = (
                    _new_state(
                        deal=deal,
                        side=side,
                        volume=(
                            remaining_volume
                        ),
                        commission=(
                            opening_commission
                        ),
                        fee=opening_fee,
                    )
                )

    closed.sort(
        key=lambda trade: (
            trade.closed_at,
            trade.position_id,
        ),
        reverse=True,
    )

    return closed
