from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from ai_trading_engine.indicators.technical import atr as _atr
from ai_trading_engine.indicators.technical import rsi as _rsi
from app.integrations.mt5 import mt5

MAGIC = 560011

# Position management (break-even, profit protection) used to HARD BLOCK
# any position above a fixed volume ceiling (first 0.01, then updated to
# track Dynamic Lot Sizing's top tier at 0.05). Both versions caused the
# same real failure twice in testing: a legitimately-sized position
# (opened through the normal, already-safety-checked order path) would
# sit completely unmanaged for its entire lifetime - no break-even, no
# profit protection - because this second, redundant ceiling rejected it
# on every single check.
#
# Volume is not a safety property to re-enforce here. It is already
# bounded at ORDER-OPEN time by dynamic_max_lot(), the broker's own
# volume_max, and the risk_percent gate - by the time a position exists,
# its size has already passed every check that matters. What actually
# scopes this function to positions it should touch is the ownership
# check right above (MAGIC + "AI_DEMO_" comment prefix): only positions
# this system itself opened are ever managed, regardless of their size.
#
# This sanity ceiling exists only to catch obviously corrupted data (a
# garbage/overflowed volume field), not to enforce trading policy - it is
# set far above anything a real account could ever legitimately trade.
MAX_MANAGED_VOLUME_SANITY_CEILING = 1_000.0

BREAK_EVEN_TRIGGER = 50.0

LEVEL_70_PEAK = 70.0
LEVEL_70_EXIT = 60.0

LEVEL_80_PEAK = 80.0
LEVEL_80_EXIT = 60.0

LEVEL_90_PEAK = 90.0
LEVEL_90_EXIT = 70.0

# --------------------------------------------------------
# Market-aware reversal detection (2026-08-21).
#
# The peak-retracement rule above (progress% falling back from its
# peak) has no idea what the market is actually doing - it fires on a
# fixed percentage giveback whether that giveback is a real reversal
# or ordinary noise. This checks real price action instead: a break
# of the recent swing level *confirmed* by RSI momentum having also
# turned, or a single candle's range spiking well past normal
# volatility in the adverse direction. Either is treated as a genuine
# reversal. The peak-retracement rule stays wired in as a fallback
# safety net (user's explicit choice) for when candle data isn't
# available or a slow bleed never produces a clean break/spike.
# --------------------------------------------------------

REVERSAL_TIMEFRAME_MINUTES = 1
REVERSAL_CANDLE_COUNT = 90

REVERSAL_SWING_LOOKBACK = 20
REVERSAL_RSI_PERIOD = 14
REVERSAL_RSI_LONG_WEAK = 45.0
REVERSAL_RSI_SHORT_WEAK = 55.0
REVERSAL_ATR_PERIOD = 14
REVERSAL_VOLATILITY_SPIKE_MULT = 2.0

REVERSAL_MIN_CANDLES = (
    max(REVERSAL_SWING_LOOKBACK, REVERSAL_RSI_PERIOD, REVERSAL_ATR_PERIOD) + 5
)


# One state file PER ACCOUNT, not one shared file. MT5 ticket numbers are
# only unique within a single broker/terminal - two different accounts can
# easily hold a position with the same ticket number, so a single shared
# file (keyed only by ticket) risks one account's break-even/profit-
# protection state silently clobbering another's. Partitioning by account
# also sidesteps needing a cross-process lock here: the multi-tenant
# runner architecture is one OS process per account, so each account's
# file only ever has one writer.
STATE_DIR = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "learning"
    / "trade_management_state"
)


def _state_path(account_id: str) -> Path:
    return STATE_DIR / f"{account_id}.json"


class MT5DemoTradeManagementError(RuntimeError):
    pass


@dataclass(frozen=True)
class TradeManagementResult:
    position_open: bool
    ticket: int
    symbol: str | None

    progress_percent: float | None
    peak_progress_percent: float | None

    break_even_active: bool

    event: str | None = None
    close_reason: str | None = None

    # Full chronological history of management actions taken on this
    # position so far (break-even move, profit-protection close, ...).
    # Unlike `event` (only this call's action, if any), this is the
    # complete list accumulated across every manage_demo_position() call
    # for the ticket - used to enrich the post-trade learning sample.
    management_actions: tuple[dict[str, Any], ...] = ()

    # Executable market observation used by the
    # post-trade MAE/MFE tracker.
    #
    # BUY  -> BID
    # SELL -> ASK
    current_price: float | None = None

    # Actual MT5 position geometry.
    entry_price: float | None = None
    take_profit: float | None = None


# ==========================================================
# PURE CALCULATION
# ==========================================================

def calculate_progress_percent(
    *,
    side: str,
    entry_price: float,
    current_price: float,
    take_profit: float,
) -> float:

    side = side.strip().upper()

    if side == "BUY":

        distance = (
            take_profit
            - entry_price
        )

        if distance <= 0.0:
            raise MT5DemoTradeManagementError(
                "Invalid BUY TP geometry."
            )

        return (
            (
                current_price
                - entry_price
            )
            / distance
            * 100.0
        )


    if side == "SELL":

        distance = (
            entry_price
            - take_profit
        )

        if distance <= 0.0:
            raise MT5DemoTradeManagementError(
                "Invalid SELL TP geometry."
            )

        return (
            (
                entry_price
                - current_price
            )
            / distance
            * 100.0
        )


    raise MT5DemoTradeManagementError(
        f"Unsupported side: {side}"
    )


def profit_protection_reason(
    *,
    peak_progress_percent: float,
    current_progress_percent: float,
    floating_profit: float,
) -> str | None:

    # User rule:
    # close only while trade is still profitable.

    if floating_profit <= 0.0:
        return None


    # Highest protection level first.

    if (
        peak_progress_percent >= 90.0
        and current_progress_percent <= 70.0
        and current_progress_percent > 0.0
    ):
        return (
            "PROFIT_PROTECTION_90_TO_70"
        )


    if (
        peak_progress_percent >= 80.0
        and current_progress_percent <= 60.0
        and current_progress_percent > 0.0
    ):
        return (
            "PROFIT_PROTECTION_80_TO_60"
        )


    if (
        peak_progress_percent >= 70.0
        and current_progress_percent <= 60.0
        and current_progress_percent > 0.0
    ):
        return (
            "PROFIT_PROTECTION_70_TO_60"
        )


    return None


def market_reversal_reason(
    *,
    side: str,
    candles: pd.DataFrame,
) -> str | None:
    """Real price-action reversal check, evaluated against the position's
    OWN direction. `candles` must be closed candles (oldest first, most
    recent last) with open/high/low/close columns. Returns None if there
    isn't enough data yet or nothing qualifies - callers fall back to
    profit_protection_reason() in that case.
    """

    side = side.strip().upper()

    if side not in {"BUY", "SELL"}:
        raise MT5DemoTradeManagementError(
            f"Unsupported side: {side}"
        )

    if len(candles) < REVERSAL_MIN_CANDLES:
        return None

    closes = candles["close"]
    opens = candles["open"]
    highs = candles["high"]
    lows = candles["low"]

    rsi_series = _rsi(closes, REVERSAL_RSI_PERIOD)
    atr_series = _atr(candles, REVERSAL_ATR_PERIOD)

    cur_rsi = float(rsi_series.iloc[-1])
    cur_atr = float(atr_series.iloc[-1])

    if pd.isna(cur_rsi) or pd.isna(cur_atr) or cur_atr <= 0.0:
        return None

    cur_open = float(opens.iloc[-1])
    cur_close = float(closes.iloc[-1])
    cur_high = float(highs.iloc[-1])
    cur_low = float(lows.iloc[-1])
    cur_range = cur_high - cur_low

    # Swing level from bars strictly BEFORE the current one, so the
    # current bar's own extreme can never inflate the level it's being
    # tested against.
    swing_low = float(
        lows.iloc[-(REVERSAL_SWING_LOOKBACK + 1):-1].min()
    )
    swing_high = float(
        highs.iloc[-(REVERSAL_SWING_LOOKBACK + 1):-1].max()
    )

    volatility_spike = (
        cur_range >= REVERSAL_VOLATILITY_SPIKE_MULT * cur_atr
    )

    if side == "BUY":

        if cur_close < swing_low and cur_rsi < REVERSAL_RSI_LONG_WEAK:
            return "REVERSAL_SWING_BREAK_RSI_CONFIRMED"

        if volatility_spike and cur_close < cur_open:
            return "REVERSAL_VOLATILITY_SPIKE"

        return None

    if cur_close > swing_high and cur_rsi > REVERSAL_RSI_SHORT_WEAK:
        return "REVERSAL_SWING_BREAK_RSI_CONFIRMED"

    if volatility_spike and cur_close > cur_open:
        return "REVERSAL_VOLATILITY_SPIKE"

    return None


# ==========================================================
# STATE
#
# Peak progress is persisted so runner restart does not
# immediately forget the highest profit level seen.
# ==========================================================

def _utc_iso() -> str:

    return datetime.now(
        UTC
    ).isoformat()


def _load_state(
    account_id: str,
) -> dict[str, dict[str, Any]]:

    try:

        raw = _state_path(account_id).read_text(
            encoding="utf-8"
        )

    except FileNotFoundError:

        return {}


    if not raw.strip():

        return {}


    data = json.loads(
        raw
    )


    if not isinstance(
        data,
        dict,
    ):

        raise MT5DemoTradeManagementError(
            "Invalid trade-management state."
        )


    return data


def _save_state(
    account_id: str,
    state: dict[str, dict[str, Any]],
) -> None:

    state_path = _state_path(account_id)

    state_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )


    temp = state_path.with_suffix(
        ".tmp"
    )


    temp.write_text(
        json.dumps(
            state,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )


    temp.replace(
        state_path
    )


def get_management_actions(
    account_id: str,
    position_ticket: int,
) -> list[dict[str, Any]]:
    """Read-only lookup of the accumulated management-action history for
    a ticket, for enriching a closed trade's learning sample. This never
    touches the state file's contents - it only reads what
    manage_demo_position() already persisted while the position was open.
    """

    all_state = _load_state(account_id)

    key = str(int(position_ticket))

    state = all_state.get(key, {})

    return list(state.get("management_actions", []))


# ==========================================================
# SAFETY
# ==========================================================

def _require_demo_switch() -> None:

    enabled = (
        os.getenv(
            "ALLOW_DEMO_ORDERS",
            "",
        )
        .strip()
        .lower()
        in {
            "1",
            "true",
            "yes",
            "on",
        }
    )


    if not enabled:

        raise MT5DemoTradeManagementError(
            "Trade management blocked: "
            "ALLOW_DEMO_ORDERS is OFF."
        )


def _accepted_retcode(
    retcode: int,
) -> bool:

    accepted = {
        int(
            mt5.TRADE_RETCODE_DONE
        ),
        int(
            mt5.TRADE_RETCODE_DONE_PARTIAL
        ),
        int(
            mt5.TRADE_RETCODE_PLACED
        ),
    }


    no_changes = getattr(
        mt5,
        "TRADE_RETCODE_NO_CHANGES",
        None,
    )


    if no_changes is not None:

        accepted.add(
            int(
                no_changes
            )
        )


    return (
        int(
            retcode
        )
        in accepted
    )


def _validate_identity(
    *,
    expected_login: int,
    expected_server: str,
):

    terminal = (
        mt5.terminal_info()
    )


    if terminal is None:

        raise MT5DemoTradeManagementError(
            "terminal_info unavailable."
        )


    if not bool(
        getattr(
            terminal,
            "connected",
            False,
        )
    ):

        raise MT5DemoTradeManagementError(
            "MT5 terminal not connected."
        )


    if not bool(
        getattr(
            terminal,
            "trade_allowed",
            False,
        )
    ):

        raise MT5DemoTradeManagementError(
            "MT5 Algo Trading is OFF."
        )


    if bool(
        getattr(
            terminal,
            "tradeapi_disabled",
            False,
        )
    ):

        raise MT5DemoTradeManagementError(
            "Python trading API disabled."
        )


    account = (
        mt5.account_info()
    )


    if account is None:

        raise MT5DemoTradeManagementError(
            "account_info unavailable."
        )


    if (
        int(
            account.login
        )
        != int(
            expected_login
        )
    ):

        raise MT5DemoTradeManagementError(
            "HARD BLOCK: MT5 login mismatch."
        )


    if (
        str(
            account.server
        )
        != str(
            expected_server
        )
    ):

        raise MT5DemoTradeManagementError(
            "HARD BLOCK: MT5 server mismatch."
        )


    if (
        int(
            account.trade_mode
        )
        != int(
            mt5.ACCOUNT_TRADE_MODE_DEMO
        )
    ):

        raise MT5DemoTradeManagementError(
            "HARD BLOCK: account is not DEMO."
        )


    if not bool(
        account.trade_allowed
    ):

        raise MT5DemoTradeManagementError(
            "Account trading not allowed."
        )


    if not bool(
        account.trade_expert
    ):

        raise MT5DemoTradeManagementError(
            "Expert trading not allowed."
        )


    return account


def _position_side(
    position,
) -> str:

    value = int(
        position.type
    )


    if value == int(
        mt5.POSITION_TYPE_BUY
    ):

        return "BUY"


    if value == int(
        mt5.POSITION_TYPE_SELL
    ):

        return "SELL"


    raise MT5DemoTradeManagementError(
        "Unsupported MT5 position type."
    )


# ==========================================================
# BREAK EVEN
# ==========================================================

def _break_even_or_better(
    *,
    side: str,
    stop_loss: float,
    entry_price: float,
    point: float,
) -> bool:

    if stop_loss <= 0.0:

        return False


    tolerance = max(
        point * 0.5,
        1e-12,
    )


    if side == "BUY":

        return (
            stop_loss
            >= entry_price
            - tolerance
        )


    return (
        stop_loss
        <= entry_price
        + tolerance
    )


def _can_move_to_entry(
    *,
    current_price: float,
    entry_price: float,
    point: float,
    info,
) -> bool:

    distance_points = (
        abs(
            current_price
            - entry_price
        )
        / point
    )


    minimum_stop = float(
        getattr(
            info,
            "trade_stops_level",
            0,
        )
        or 0
    )


    freeze_level = float(
        getattr(
            info,
            "trade_freeze_level",
            0,
        )
        or 0
    )


    required = max(
        minimum_stop,
        freeze_level,
    )


    if required <= 0.0:

        return True


    return (
        distance_points
        >= required
        + 1.0
    )


def _move_sl_to_entry(
    *,
    position,
    side: str,
    current_price: float,
    info,
) -> bool:

    entry = round(
        float(
            position.price_open
        ),
        int(
            info.digits
        ),
    )


    tp = round(
        float(
            position.tp
        ),
        int(
            info.digits
        ),
    )


    point = float(
        info.point
    )


    if not _can_move_to_entry(
        current_price=(
            current_price
        ),
        entry_price=(
            entry
        ),
        point=point,
        info=info,
    ):

        # Broker stop/freeze distance.
        # Try again on the next management cycle.

        return False


    request = {
        "action": (
            mt5.TRADE_ACTION_SLTP
        ),

        "position": int(
            position.ticket
        ),

        "symbol": str(
            position.symbol
        ),

        "sl": entry,

        "tp": tp,
    }


    result = (
        mt5.order_send(
            request
        )
    )


    if result is None:

        raise MT5DemoTradeManagementError(
            "Break-even SL update failed: "
            f"{mt5.last_error()}"
        )


    if not _accepted_retcode(
        int(
            result.retcode
        )
    ):

        raise MT5DemoTradeManagementError(
            "Break-even rejected: "
            f"retcode={int(result.retcode)}, "
            f"comment={str(result.comment or '')}"
        )


    return True


# ==========================================================
# PROFIT PROTECTION CLOSE
# ==========================================================

def _filling_modes() -> list[int]:

    result: list[int] = []


    for name in (
        "ORDER_FILLING_FOK",
        "ORDER_FILLING_IOC",
        "ORDER_FILLING_RETURN",
    ):

        value = getattr(
            mt5,
            name,
            None,
        )


        if value is None:

            continue


        value = int(
            value
        )


        if value not in result:

            result.append(
                value
            )


    return result


def _close_request(
    *,
    position,
    side: str,
    current_price: float,
    info,
    filling_mode: int,
    reason: str,
) -> dict[str, Any]:

    order_type = (
        mt5.ORDER_TYPE_SELL
        if side == "BUY"
        else mt5.ORDER_TYPE_BUY
    )


    request: dict[str, Any] = {

        "action": (
            mt5.TRADE_ACTION_DEAL
        ),

        "position": int(
            position.ticket
        ),

        "symbol": str(
            position.symbol
        ),

        "volume": float(
            position.volume
        ),

        "type": int(
            order_type
        ),

        "deviation": 20,

        "magic": MAGIC,

        "comment": (
            reason[:31]
        ),

        "type_time": (
            mt5.ORDER_TIME_GTC
        ),

        "type_filling": int(
            filling_mode
        ),
    }


    market_execution = int(
        getattr(
            mt5,
            "SYMBOL_TRADE_EXECUTION_MARKET",
            2,
        )
    )


    if (
        int(
            info.trade_exemode
        )
        != market_execution
    ):

        request[
            "price"
        ] = float(
            current_price
        )


    return request


def _close_in_profit(
    *,
    position,
    side: str,
    current_price: float,
    info,
    reason: str,
):

    selected = None
    errors: list[str] = []


    for filling_mode in (
        _filling_modes()
    ):

        request = (
            _close_request(
                position=position,
                side=side,
                current_price=(
                    current_price
                ),
                info=info,
                filling_mode=(
                    filling_mode
                ),
                reason=reason,
            )
        )


        check = (
            mt5.order_check(
                request
            )
        )


        if check is None:

            errors.append(
                f"fill={filling_mode}: "
                f"check=None"
            )

            continue


        if int(
            check.retcode
        ) == 0:

            selected = request

            break


        errors.append(
            f"fill={filling_mode}: "
            f"retcode={int(check.retcode)} "
            f"{str(check.comment or '')}"
        )


    if selected is None:

        raise MT5DemoTradeManagementError(
            "Profit close order_check failed: "
            + " | ".join(
                errors
            )
        )


    result = (
        mt5.order_send(
            selected
        )
    )


    if result is None:

        raise MT5DemoTradeManagementError(
            "Profit close order_send failed: "
            f"{mt5.last_error()}"
        )


    if not _accepted_retcode(
        int(
            result.retcode
        )
    ):

        raise MT5DemoTradeManagementError(
            "Profit close rejected: "
            f"retcode={int(result.retcode)}, "
            f"comment={str(result.comment or '')}"
        )


    return result


# ==========================================================
# MAIN POSITION MANAGER
# ==========================================================

def manage_demo_position(
    *,
    account_id: str,
    terminal_path: str,
    position_ticket: int,
    expected_login: int,
    expected_server: str,
    hold_to_target: bool = False,
) -> TradeManagementResult:
    """Read one AI position and apply the management rules to it.

    hold_to_target=True is for a strategy whose validated backtest held
    every trade until its own stop-loss or take-profit (the runner's
    HOLD_TO_TARGET_STRATEGIES). For such a position the break-even move,
    the M1 reversal close and the peak-retracement close are all skipped,
    because none of them was part of the evidence the strategy passed on.
    The identity, ownership and volume checks still run, and the peak
    progress is still tracked. Once a ticket has been managed as
    hold-to-target the flag is kept in its state file, so a later call
    that could not tell the strategy does not start managing it.
    """

    if not mt5.initialize(
        path=str(
            terminal_path
        )
    ):

        raise MT5DemoTradeManagementError(
            "MT5 initialize failed: "
            f"{mt5.last_error()}"
        )


    try:

        _validate_identity(
            expected_login=(
                expected_login
            ),
            expected_server=(
                expected_server
            ),
        )


        positions = (
            mt5.positions_get(
                ticket=int(
                    position_ticket
                )
            )
        )


        if positions is None:

            raise MT5DemoTradeManagementError(
                "positions_get failed: "
                f"{mt5.last_error()}"
            )


        if not positions:

            return TradeManagementResult(
                position_open=False,
                ticket=int(
                    position_ticket
                ),
                symbol=None,
                progress_percent=None,
                peak_progress_percent=None,
                break_even_active=False,
            )


        if len(
            positions
        ) != 1:

            raise MT5DemoTradeManagementError(
                "Expected one MT5 position."
            )


        position = (
            positions[0]
        )


        # --------------------------------------------------
        # HARD AI OWNERSHIP
        # --------------------------------------------------

        if (
            int(
                getattr(
                    position,
                    "magic",
                    0,
                )
            )
            != MAGIC
        ):

            raise MT5DemoTradeManagementError(
                "HARD BLOCK: position magic "
                "is not AI owned."
            )


        comment = str(
            getattr(
                position,
                "comment",
                "",
            )
            or ""
        )


        if not comment.startswith(
            "AI_DEMO_"
        ):

            raise MT5DemoTradeManagementError(
                "HARD BLOCK: not an "
                "AI_DEMO position."
            )


        volume = float(
            position.volume
        )


        if (
            volume <= 0.0
            or volume
            > MAX_MANAGED_VOLUME_SANITY_CEILING
        ):

            raise MT5DemoTradeManagementError(
                "HARD BLOCK: position volume "
                f"({volume}) is zero, negative, or "
                "implausibly large - refusing to "
                "manage what looks like corrupted "
                "position data."
            )


        symbol = str(
            position.symbol
        ).upper()


        info = (
            mt5.symbol_info(
                symbol
            )
        )


        if info is None:

            raise MT5DemoTradeManagementError(
                f"No symbol_info for {symbol}."
            )


        point = float(
            info.point
        )


        if point <= 0.0:

            raise MT5DemoTradeManagementError(
                "Invalid symbol point size."
            )


        tick = (
            mt5.symbol_info_tick(
                symbol
            )
        )


        if tick is None:

            raise MT5DemoTradeManagementError(
                f"No live tick for {symbol}."
            )


        bid = float(
            tick.bid
        )


        ask = float(
            tick.ask
        )


        if (
            bid <= 0.0
            or ask <= 0.0
            or bid > ask
        ):

            raise MT5DemoTradeManagementError(
                "Invalid live bid/ask."
            )


        side = (
            _position_side(
                position
            )
        )


        # IMPORTANT:
        # BUY closes on BID.
        # SELL closes on ASK.

        current_price = (
            bid
            if side == "BUY"
            else ask
        )


        entry = float(
            position.price_open
        )


        tp = float(
            position.tp
        )


        sl = float(
            position.sl
        )


        if (
            entry <= 0.0
            or tp <= 0.0
        ):

            raise MT5DemoTradeManagementError(
                "Entry and TP are required."
            )


        progress = (
            calculate_progress_percent(
                side=side,
                entry_price=entry,
                current_price=(
                    current_price
                ),
                take_profit=tp,
            )
        )


        existing_be = (
            _break_even_or_better(
                side=side,
                stop_loss=sl,
                entry_price=entry,
                point=point,
            )
        )


        all_state = (
            _load_state(account_id)
        )


        key = str(
            int(
                position_ticket
            )
        )


        state = dict(
            all_state.get(
                key,
                {},
            )
        )


        management_actions: list[dict[str, Any]] = list(
            state.get(
                "management_actions",
                [],
            )
        )


        old_peak = float(
            state.get(
                "peak_progress_percent",
                progress,
            )
        )


        peak = max(
            old_peak,
            progress,
        )


        state[
            "peak_progress_percent"
        ] = peak


        state[
            "break_even_active"
        ] = bool(
            state.get(
                "break_even_active",
                False,
            )
            or existing_be
        )


        state[
            "symbol"
        ] = symbol


        state[
            "updated_at"
        ] = _utc_iso()


        # Sticky per ticket: once known to be hold-to-target it stays so.
        hold_to_target = bool(
            hold_to_target
            or state.get(
                "hold_to_target",
                False,
            )
        )

        state[
            "hold_to_target"
        ] = hold_to_target


        event = None


        # --------------------------------------------------
        # RULE 1:
        # 50% → SL TO ENTRY
        # (never for a hold-to-target position)
        # --------------------------------------------------

        if (
            not hold_to_target
            and progress
            >= BREAK_EVEN_TRIGGER
            and not bool(
                state[
                    "break_even_active"
                ]
            )
        ):

            _require_demo_switch()


            moved = (
                _move_sl_to_entry(
                    position=position,
                    side=side,
                    current_price=(
                        current_price
                    ),
                    info=info,
                )
            )


            if moved:

                state[
                    "break_even_active"
                ] = True

                state[
                    "last_action"
                ] = "BREAK_EVEN_50"

                state[
                    "updated_at"
                ] = _utc_iso()

                management_actions.append(
                    {
                        "action": "BREAK_EVEN_50",
                        "at": _utc_iso(),
                        "progress_percent": progress,
                    }
                )

                event = (
                    "BREAK_EVEN_50"
                )


        # --------------------------------------------------
        # RULE 2:
        # Market-aware reversal (primary) - a real break of
        # the recent swing level confirmed by RSI, or a
        # volatility spike against the position, evaluated
        # against actual M1 candles.
        # (never for a hold-to-target position)
        # --------------------------------------------------

        close_reason = None

        if (
            not hold_to_target
            and float(position.profit) > 0.0
        ):

            reversal_candles = mt5.copy_rates_from_pos(
                symbol,
                mt5.TIMEFRAME_M1,
                1,
                REVERSAL_CANDLE_COUNT,
            )

            if reversal_candles is not None and len(reversal_candles) >= REVERSAL_MIN_CANDLES:

                candles_df = pd.DataFrame(reversal_candles)

                close_reason = market_reversal_reason(
                    side=side,
                    candles=candles_df,
                )

        # --------------------------------------------------
        # RULE 3:
        # Peak retracement profit protection - fallback
        # safety net only, when the market-aware check above
        # found no reversal (or candle data wasn't available).
        # (never for a hold-to-target position)
        # --------------------------------------------------

        if (
            close_reason is None
            and not hold_to_target
        ):

            close_reason = (
                profit_protection_reason(
                    peak_progress_percent=(
                        peak
                    ),
                    current_progress_percent=(
                        progress
                    ),
                    floating_profit=float(
                        position.profit
                    ),
                )
            )


        if close_reason is not None:

            _require_demo_switch()


            _close_in_profit(
                position=position,
                side=side,
                current_price=(
                    current_price
                ),
                info=info,
                reason=(
                    close_reason
                ),
            )


            state[
                "last_action"
            ] = close_reason


            state[
                "closed_by_manager"
            ] = True


            state[
                "updated_at"
            ] = _utc_iso()


            management_actions.append(
                {
                    "action": close_reason,
                    "at": _utc_iso(),
                    "progress_percent": progress,
                    "peak_progress_percent": peak,
                }
            )


            state[
                "management_actions"
            ] = management_actions


            all_state[
                key
            ] = state


            _save_state(
                account_id,
                all_state,
            )


            return TradeManagementResult(
                position_open=False,
                ticket=int(
                    position_ticket
                ),
                symbol=symbol,
                progress_percent=(
                    progress
                ),
                peak_progress_percent=(
                    peak
                ),
                break_even_active=bool(
                    state[
                        "break_even_active"
                    ]
                ),
                event=(
                    close_reason
                ),
                close_reason=(
                    close_reason
                ),

                current_price=float(
                    current_price
                ),

                entry_price=float(
                    entry
                ),

                take_profit=float(
                    tp
                ),

                management_actions=tuple(
                    management_actions
                ),
            )


        state[
            "management_actions"
        ] = management_actions


        all_state[
            key
        ] = state


        _save_state(
            account_id,
            all_state,
        )


        return TradeManagementResult(
            position_open=True,
            ticket=int(
                position_ticket
            ),
            symbol=symbol,
            progress_percent=(
                progress
            ),
            peak_progress_percent=(
                peak
            ),
            break_even_active=bool(
                state[
                    "break_even_active"
                ]
            ),
            event=event,

            current_price=float(
                current_price
            ),

            entry_price=float(
                entry
            ),

            take_profit=float(
                tp
            ),

            management_actions=tuple(
                management_actions
            ),
        )


    finally:

        mt5.shutdown()
