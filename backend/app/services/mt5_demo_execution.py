from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, time
from pathlib import Path
from threading import Lock
from uuid import UUID

from app.core.trading_limits import (
    MAXIMUM_OPEN_TRADES_PER_ACCOUNT,
    MINIMUM_OPEN_TRADES_PER_ACCOUNT,
)
from app.integrations.mt5 import mt5
from app.services.instrument_access_policy import (
    gold_account_access_decision,
)
from app.services.mt5_demo_order_check import (
    _select_filling_mode,
    _validate_volume,
)
from app.services.mt5_quote_validation import live_quote_available, quote_spread


class MT5DemoExecutionError(RuntimeError):
    """
    Raised when DEMO execution is blocked,
    rejected, or cannot be verified safely.
    """


_MT5_DEMO_EXECUTION_LOCK = Lock()

# Per-decision execution idempotency.
#
# _MT5_DEMO_EXECUTION_LOCK above only serializes calls within this one
# Python process. It does nothing if two separate processes both call
# send_demo_market_order() for the same decision_id around the same time
# (e.g. the runner script launched twice outside the API's own single-
# instance lock in runner_control.py, or a caller retrying after a lost
# response). decision_id is the caller's mandatory, persisted identifier
# for one specific intended trade, so it is the correct key to guarantee
# "this exact decision is executed at most once" - independent of process
# boundaries, and independent of (complementary to) the existing same-
# symbol/open-position checks below, which guard portfolio exposure
# rather than a specific decision's execution count.
_IDEMPOTENCY_DIR = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "learning"
    / "execution_locks"
)


def _claim_decision_execution(decision_id: UUID) -> Path:
    """Atomically claim the right to execute this decision_id exactly once.

    The lock file is a tombstone: a decision that already executed
    successfully must never execute again, so callers only remove it on
    failure (see send_demo_market_order() below), never on success.
    """
    _IDEMPOTENCY_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = _IDEMPOTENCY_DIR / f"{decision_id.hex}.lock"

    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise MT5DemoExecutionError(
            f"Decision {decision_id} has already been executed or is "
            "currently being executed - refusing to send a duplicate order."
        ) from exc

    os.write(fd, datetime.now(UTC).isoformat().encode("utf-8"))
    os.close(fd)
    return lock_path


@dataclass(frozen=True)
class DemoExecutionResult:

    accepted: bool
    execution_state: str

    decision_id: UUID

    login_masked: str
    server: str

    symbol: str
    direction: str

    volume: float

    requested_price: float
    executed_price: float

    stop_loss: float
    take_profit: float

    spread_points: float

    order_check_retcode: int
    order_check_comment: str

    retcode: int
    comment: str

    order_ticket: int | None
    deal_ticket: int | None
    position_ticket: int | None

    order_sent: bool = True

    mode: str = "DEMO_EXECUTION"


def _terminal_path() -> str:

    return os.getenv(
        "MT5_TERMINAL_PATH",
        r"C:\Program Files\MetaTrader 5\terminal64.exe",
    )


def _demo_orders_enabled() -> bool:

    return (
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


def _mask_login(
    login: int,
) -> str:

    value = str(login)

    if len(value) >= 4:
        return "****" + value[-4:]

    return "****"


def _direction(
    value: str,
) -> str:

    value = (
        str(value)
        .strip()
        .lower()
    )

    if value in {
        "long",
        "buy",
    }:
        return "long"

    if value in {
        "short",
        "sell",
    }:
        return "short"

    raise MT5DemoExecutionError(
        "Direction must be long/buy "
        "or short/sell."
    )


def _daily_realized_loss_percent(
    *,
    current_balance: float,
    now: datetime | None = None,
) -> float:
    """Calculate today's realized trading loss from fresh MT5 deal history."""
    if current_balance <= 0.0:
        raise MT5DemoExecutionError(
            "Daily loss could not be verified because account balance is invalid."
        )

    checked_at = now or datetime.now(UTC)
    day_start = datetime.combine(
        checked_at.date(),
        time.min,
        tzinfo=UTC,
    )
    deals = mt5.history_deals_get(day_start, checked_at)

    if deals is None:
        raise MT5DemoExecutionError(
            "Daily loss could not be verified from MT5 deal history."
        )

    trading_deal_types = {
        int(getattr(mt5, "DEAL_TYPE_BUY", 0)),
        int(getattr(mt5, "DEAL_TYPE_SELL", 1)),
    }
    realized_net = sum(
        float(getattr(deal, "profit", 0.0) or 0.0)
        + float(getattr(deal, "commission", 0.0) or 0.0)
        + float(getattr(deal, "swap", 0.0) or 0.0)
        + float(getattr(deal, "fee", 0.0) or 0.0)
        for deal in deals
        if int(getattr(deal, "type", -1)) in trading_deal_types
    )

    if realized_net >= 0.0:
        return 0.0

    start_of_day_balance = current_balance - realized_net
    if start_of_day_balance <= 0.0:
        raise MT5DemoExecutionError(
            "Daily loss could not be verified from the start-of-day balance."
        )

    return -realized_net / start_of_day_balance * 100.0


def _existing_open_risk_percent(
    *,
    positions: list,
    equity: float,
) -> float:
    """Estimate stop-loss risk for every existing AI position."""
    if not positions:
        return 0.0
    if equity <= 0.0:
        raise MT5DemoExecutionError(
            "Open portfolio risk could not be verified because equity is invalid."
        )

    risk_amount = 0.0
    for position in positions:
        symbol = str(getattr(position, "symbol", "") or "")
        entry = float(getattr(position, "price_open", 0.0) or 0.0)
        stop_loss = float(getattr(position, "sl", 0.0) or 0.0)
        volume = float(getattr(position, "volume", 0.0) or 0.0)

        if not symbol or entry <= 0.0 or stop_loss <= 0.0 or volume <= 0.0:
            raise MT5DemoExecutionError(
                "Existing position risk is unverifiable; every AI position must have a stop-loss."
            )

        info = mt5.symbol_info(symbol)
        if info is None:
            raise MT5DemoExecutionError(
                f"Existing position risk is unverifiable for {symbol}."
            )

        tick_size = float(
            getattr(info, "trade_tick_size", 0.0)
            or getattr(info, "point", 0.0)
            or 0.0
        )
        tick_value = float(
            getattr(info, "trade_tick_value_loss", 0.0)
            or getattr(info, "trade_tick_value", 0.0)
            or 0.0
        )
        if tick_size <= 0.0 or tick_value <= 0.0:
            raise MT5DemoExecutionError(
                f"Existing position tick risk is unverifiable for {symbol}."
            )

        risk_amount += abs(entry - stop_loss) / tick_size * tick_value * volume

    return risk_amount / equity * 100.0


def send_demo_market_order(
    *,
    decision_id: UUID,

    symbol: str,
    direction: str,

    volume: float,

    stop_loss: float,
    take_profit: float,

    expected_login: int,
    expected_server: str,

    max_open_positions: int = 1,

    max_volume_lots: float = 0.01,

    max_spread_fraction_of_stop: float = 0.15,

    # Final safety recheck against the fresh
    # executable MT5 quote.
    min_risk_reward: float = 1.50,
    max_risk_percent: float = 0.25,
    maximum_daily_loss_percent: float = 2.0,
    maximum_total_open_risk_percent: float = 1.0,

    deviation_points: int = 20,

    magic: int = 560011,
) -> DemoExecutionResult:
    """Claim decision_id exactly once (see _claim_decision_execution), then
    run the actual execution. The lock is released only if execution fails,
    since a decision that already executed must never execute again.
    """

    decision_uuid = UUID(str(decision_id))
    lock_path = _claim_decision_execution(decision_uuid)

    try:
        return _send_demo_market_order_impl(
            decision_id=decision_id,
            symbol=symbol,
            direction=direction,
            volume=volume,
            stop_loss=stop_loss,
            take_profit=take_profit,
            expected_login=expected_login,
            expected_server=expected_server,
            max_open_positions=max_open_positions,
            max_volume_lots=max_volume_lots,
            max_spread_fraction_of_stop=max_spread_fraction_of_stop,
            min_risk_reward=min_risk_reward,
            max_risk_percent=max_risk_percent,
            maximum_daily_loss_percent=maximum_daily_loss_percent,
            maximum_total_open_risk_percent=maximum_total_open_risk_percent,
            deviation_points=deviation_points,
            magic=magic,
        )
    except Exception:
        lock_path.unlink(missing_ok=True)
        raise


def _send_demo_market_order_impl(
    *,
    decision_id: UUID,

    symbol: str,
    direction: str,

    volume: float,

    stop_loss: float,
    take_profit: float,

    expected_login: int,
    expected_server: str,

    max_open_positions: int = 1,

    max_volume_lots: float = 0.01,

    max_spread_fraction_of_stop: float = 0.15,

    # Final safety recheck against the fresh
    # executable MT5 quote.
    min_risk_reward: float = 1.50,
    max_risk_percent: float = 0.25,
    maximum_daily_loss_percent: float = 2.0,
    maximum_total_open_risk_percent: float = 1.0,

    deviation_points: int = 20,

    magic: int = 560011,
) -> DemoExecutionResult:
    """
    Execute one protected MT5 DEMO market request.

    REQUIRED:
    - ALLOW_DEMO_ORDERS=true
    - valid persisted decision_id
    - DEMO MT5 account
    - correct login/server
    - terminal trading enabled
    - Python API enabled
    - account/expert trading enabled
    - no existing position
    - no existing active order
    - valid live Bid/Ask
    - mandatory SL + TP
    - broker volume rules
    - spread safety
    - successful order_check immediately before order_send

    This function NEVER accepts a LIVE account.
    """

    # ------------------------------------------------
    # MASTER SAFETY SWITCH
    #
    # Must be explicitly enabled by the runner.
    # Default is OFF.
    # ------------------------------------------------

    if not _demo_orders_enabled():

        raise MT5DemoExecutionError(
            "DEMO execution disabled. "
            "ALLOW_DEMO_ORDERS is not enabled."
        )


    try:

        decision_id = UUID(
            str(decision_id)
        )

    except Exception as exc:

        raise MT5DemoExecutionError(
            "A valid persisted decision_id "
            "is mandatory before execution."
        ) from exc


    symbol = (
        str(symbol)
        .strip()
        .upper()
    )

    if not symbol:

        raise MT5DemoExecutionError(
            "Symbol is required."
        )


    direction = _direction(
        direction
    )


    max_open_positions = int(
        max_open_positions
    )

    if not (
        MINIMUM_OPEN_TRADES_PER_ACCOUNT
        <= max_open_positions
        <= MAXIMUM_OPEN_TRADES_PER_ACCOUNT
    ):

        raise MT5DemoExecutionError(
            "DEMO learning runner allows between "
            f"{MINIMUM_OPEN_TRADES_PER_ACCOUNT} and "
            f"{MAXIMUM_OPEN_TRADES_PER_ACCOUNT} open positions."
        )


    if max_volume_lots <= 0:

        raise MT5DemoExecutionError(
            "Invalid maximum volume."
        )


    min_risk_reward = float(
        min_risk_reward
    )

    max_risk_percent = float(
        max_risk_percent
    )

    maximum_daily_loss_percent = float(
        maximum_daily_loss_percent
    )

    maximum_total_open_risk_percent = float(
        maximum_total_open_risk_percent
    )


    if min_risk_reward <= 0.0:

        raise MT5DemoExecutionError(
            "Invalid minimum risk/reward."
        )


    if not 0.25 <= max_risk_percent <= 1.0:

        raise MT5DemoExecutionError(
            "Maximum risk per trade must be between 0.25% and 1.00%."
        )


    if not 1.0 <= maximum_daily_loss_percent <= 10.0:

        raise MT5DemoExecutionError(
            "Maximum daily loss must be between 1.00% and 10.00%."
        )


    if not 0.25 <= maximum_total_open_risk_percent <= 10.0:

        raise MT5DemoExecutionError(
            "Maximum total open risk must be between 0.25% and 10.00%."
        )


    with _MT5_DEMO_EXECUTION_LOCK:

        if not mt5.initialize(
            path=_terminal_path()
        ):

            raise MT5DemoExecutionError(
                "MT5 initialize failed: "
                f"{mt5.last_error()}"
            )


        try:

            terminal = (
                mt5.terminal_info()
            )

            account = (
                mt5.account_info()
            )


            if terminal is None:

                raise MT5DemoExecutionError(
                    "terminal_info unavailable."
                )


            if account is None:

                raise MT5DemoExecutionError(
                    "account_info unavailable."
                )


            # ========================================
            # TERMINAL HARD GATES
            # ========================================

            if not bool(
                terminal.connected
            ):

                raise MT5DemoExecutionError(
                    "MT5 terminal is disconnected."
                )


            if not bool(
                terminal.trade_allowed
            ):

                raise MT5DemoExecutionError(
                    "Algorithmic trading is "
                    "disabled in MT5 terminal."
                )


            if bool(
                terminal.tradeapi_disabled
            ):

                raise MT5DemoExecutionError(
                    "External Python trading API "
                    "is disabled."
                )


            # ========================================
            # ACCOUNT IDENTITY
            # ========================================

            login = int(
                account.login
            )

            server = str(
                account.server or ""
            )


            if login != int(
                expected_login
            ):

                raise MT5DemoExecutionError(
                    "HARD BLOCK: active MT5 login "
                    "does not match selected account."
                )


            if server != str(
                expected_server
            ):

                raise MT5DemoExecutionError(
                    "HARD BLOCK: active MT5 server "
                    "does not match selected account."
                )


            # ========================================
            # DEMO ONLY
            # ========================================

            if int(
                account.trade_mode
            ) != int(
                mt5.ACCOUNT_TRADE_MODE_DEMO
            ):

                raise MT5DemoExecutionError(
                    "HARD BLOCK: LIVE/REAL "
                    "account execution prohibited."
                )


            if not bool(
                account.trade_allowed
            ):

                raise MT5DemoExecutionError(
                    "Account trading disabled."
                )


            if not bool(
                account.trade_expert
            ):

                raise MT5DemoExecutionError(
                    "Expert/API trading disabled."
                )


            instrument_access = gold_account_access_decision(
                symbol=symbol,
                balance=getattr(account, "balance", None),
                equity=getattr(account, "equity", None),
                currency=getattr(account, "currency", None),
            )


            if not instrument_access.allowed:

                raise MT5DemoExecutionError(
                    "HARD BLOCK: "
                    f"{instrument_access.reason_code}. "
                    f"{instrument_access.message}"
                )


            daily_loss_percent = _daily_realized_loss_percent(
                current_balance=float(
                    getattr(account, "balance", 0.0) or 0.0
                )
            )


            if daily_loss_percent >= maximum_daily_loss_percent:

                raise MT5DemoExecutionError(
                    "HARD BLOCK: DAILY_LOSS_LIMIT_REACHED. "
                    f"Today's realized loss is {daily_loss_percent:.4f}% "
                    f"and the account limit is {maximum_daily_loss_percent:.4f}%."
                )


            # ========================================
            # EXISTING EXPOSURE
            # ========================================

            positions_before = (
                mt5.positions_get()
            )

            if positions_before is None:

                raise MT5DemoExecutionError(
                    "Could not read open positions."
                )


            foreign_positions = [
                position
                for position in positions_before
                if int(
                    getattr(
                        position,
                        "magic",
                        0,
                    )
                )
                != int(
                    magic
                )
            ]


            if foreign_positions:

                raise MT5DemoExecutionError(
                    "Non-AI/manual MT5 position "
                    "detected. New AI execution "
                    "blocked for safety."
                )


            same_symbol_positions = [
                position
                for position in positions_before
                if str(
                    getattr(
                        position,
                        "symbol",
                        "",
                    )
                ).upper()
                == symbol
            ]


            if same_symbol_positions:

                raise MT5DemoExecutionError(
                    f"An AI position for {symbol} "
                    "is already open."
                )


            if len(
                positions_before
            ) >= max_open_positions:

                raise MT5DemoExecutionError(
                    "Maximum simultaneous "
                    "AI position limit reached."
                )


            existing_open_risk_percent = _existing_open_risk_percent(
                positions=positions_before,
                equity=float(getattr(account, "equity", 0.0) or 0.0),
            )


            active_orders = (
                mt5.orders_get()
            )

            if active_orders is None:

                raise MT5DemoExecutionError(
                    "Could not read active orders."
                )


            if len(
                active_orders
            ) > 0:

                raise MT5DemoExecutionError(
                    "Active MT5 order already exists. "
                    "New execution blocked."
                )


            # ========================================
            # SYMBOL
            # ========================================

            if not mt5.symbol_select(
                symbol,
                True,
            ):

                raise MT5DemoExecutionError(
                    f"Could not select {symbol}."
                )


            info = mt5.symbol_info(
                symbol
            )

            if info is None:

                raise MT5DemoExecutionError(
                    f"symbol_info unavailable "
                    f"for {symbol}."
                )


            trade_mode = int(
                info.trade_mode
            )


            if trade_mode in {
                int(
                    getattr(
                        mt5,
                        "SYMBOL_TRADE_MODE_DISABLED",
                        0,
                    )
                ),
                int(
                    getattr(
                        mt5,
                        "SYMBOL_TRADE_MODE_CLOSEONLY",
                        3,
                    )
                ),
            }:

                raise MT5DemoExecutionError(
                    f"{symbol} does not allow "
                    "new positions."
                )


            # ========================================
            # BROKER VOLUME
            # ========================================

            volume = _validate_volume(
                volume=float(
                    volume
                ),

                minimum=float(
                    info.volume_min
                ),

                maximum=float(
                    info.volume_max
                ),

                step=float(
                    info.volume_step
                ),
            )


            # First unattended DEMO run:
            # hard cap.
            if (
                volume
                > float(
                    max_volume_lots
                )
                + 1e-9
            ):

                raise MT5DemoExecutionError(
                    "Volume exceeds first-run "
                    f"DEMO hard cap "
                    f"({max_volume_lots} lots)."
                )


            # ========================================
            # LIVE QUOTE
            # ========================================

            tick = mt5.symbol_info_tick(
                symbol
            )

            if tick is None:

                raise MT5DemoExecutionError(
                    "Live tick unavailable."
                )


            bid = float(
                tick.bid
            )

            ask = float(
                tick.ask
            )


            if not live_quote_available(bid=bid, ask=ask):

                raise MT5DemoExecutionError(
                    "Invalid live Bid/Ask."
                )


            point = float(
                info.point
            )

            digits = int(
                info.digits
            )


            if point <= 0.0:

                raise MT5DemoExecutionError(
                    "Invalid symbol point size."
                )


            if direction == "long":

                order_type = (
                    mt5.ORDER_TYPE_BUY
                )

                current_price = ask

            else:

                order_type = (
                    mt5.ORDER_TYPE_SELL
                )

                current_price = bid


            current_price = round(
                current_price,
                digits,
            )

            stop_loss = round(
                float(
                    stop_loss
                ),
                digits,
            )

            take_profit = round(
                float(
                    take_profit
                ),
                digits,
            )


            # ========================================
            # SL / TP MANDATORY
            # ========================================

            if (
                stop_loss <= 0.0
                or take_profit <= 0.0
            ):

                raise MT5DemoExecutionError(
                    "SL and TP are mandatory."
                )


            if direction == "long":

                if not (
                    stop_loss
                    < current_price
                    < take_profit
                ):

                    raise MT5DemoExecutionError(
                        "Invalid LONG geometry."
                    )

            else:

                if not (
                    take_profit
                    < current_price
                    < stop_loss
                ):

                    raise MT5DemoExecutionError(
                        "Invalid SHORT geometry."
                    )


            stop_distance_points = (
                abs(
                    current_price
                    - stop_loss
                )
                / point
            )


            tp_distance_points = (
                abs(
                    take_profit
                    - current_price
                )
                / point
            )


            # ========================================
            # FINAL LIVE R:R + RISK HARD GATE
            #
            # Uses the fresh executable price:
            # BUY  -> ASK
            # SELL -> BID
            #
            # IMPORTANT:
            # This gate NEVER changes SL or TP.
            # It can only block the order.
            # ========================================

            if (
                stop_distance_points <= 0.0
                or tp_distance_points <= 0.0
            ):

                raise MT5DemoExecutionError(
                    "Invalid live SL/TP distance."
                )


            live_risk_reward = (
                tp_distance_points
                / stop_distance_points
            )


            if (
                live_risk_reward
                + 1e-12
                < min_risk_reward
            ):

                raise MT5DemoExecutionError(
                    "Live risk/reward fell below "
                    f"the DEMO minimum: "
                    f"{live_risk_reward:.4f} < "
                    f"{min_risk_reward:.4f}."
                )


            live_stop_distance_price = abs(
                current_price
                - stop_loss
            )


            risk_tick_size = float(
                getattr(
                    info,
                    "trade_tick_size",
                    0.0,
                )
                or point
            )


            # Prefer loss-side tick value when the
            # broker exposes it.
            risk_tick_value = float(
                getattr(
                    info,
                    "trade_tick_value_loss",
                    0.0,
                )
                or getattr(
                    info,
                    "trade_tick_value",
                    0.0,
                )
                or 0.0
            )


            live_equity = float(
                getattr(
                    account,
                    "equity",
                    0.0,
                )
                or 0.0
            )


            if (
                live_stop_distance_price <= 0.0
                or risk_tick_size <= 0.0
                or risk_tick_value <= 0.0
                or live_equity <= 0.0
            ):

                raise MT5DemoExecutionError(
                    "Live risk could not be "
                    "verified safely."
                )


            live_risk_per_lot = (
                live_stop_distance_price
                / risk_tick_size
                * risk_tick_value
            )


            live_risk_amount = (
                live_risk_per_lot
                * float(
                    volume
                )
            )


            live_risk_percent = (
                live_risk_amount
                / live_equity
                * 100.0
            )


            if (
                live_risk_percent
                > max_risk_percent
                + 1e-12
            ):

                raise MT5DemoExecutionError(
                    "Live estimated risk exceeds "
                    f"the DEMO hard limit: "
                    f"{live_risk_percent:.4f}% > "
                    f"{max_risk_percent:.4f}%."
                )


            total_open_risk_percent = (
                existing_open_risk_percent
                + live_risk_percent
            )


            if (
                total_open_risk_percent
                > maximum_total_open_risk_percent
                + 1e-12
            ):

                raise MT5DemoExecutionError(
                    "Total open stop-loss risk exceeds the DEMO portfolio limit: "
                    f"{total_open_risk_percent:.4f}% > "
                    f"{maximum_total_open_risk_percent:.4f}%."
                )


            minimum_stop = float(
                info.trade_stops_level
            )


            if (
                minimum_stop > 0.0
                and stop_distance_points
                < minimum_stop
            ):

                raise MT5DemoExecutionError(
                    "SL violates broker "
                    "minimum stop distance."
                )


            if (
                minimum_stop > 0.0
                and tp_distance_points
                < minimum_stop
            ):

                raise MT5DemoExecutionError(
                    "TP violates broker "
                    "minimum stop distance."
                )


            # ========================================
            # SPREAD SAFETY
            # ========================================

            spread_points = quote_spread(bid=bid, ask=ask) / point


            if stop_distance_points <= 0:

                raise MT5DemoExecutionError(
                    "Invalid stop distance."
                )


            spread_fraction = (
                spread_points
                / stop_distance_points
            )


            if (
                spread_fraction
                > max_spread_fraction_of_stop
            ):

                raise MT5DemoExecutionError(
                    "Spread too large relative "
                    "to Stop Loss distance."
                )


            # ========================================
            # FILLING
            # ========================================

            filling_mode = (
                _select_filling_mode(
                    info
                )
            )


            comment = (
                "AI_DEMO_"
                + decision_id.hex[:8]
            )


            request = {
                "action": (
                    mt5.TRADE_ACTION_DEAL
                ),

                "symbol": symbol,

                "volume": volume,

                "type": order_type,

                "sl": stop_loss,

                "tp": take_profit,

                "deviation": int(
                    deviation_points
                ),

                "magic": int(
                    magic
                ),

                "comment": comment,

                "type_time": (
                    mt5.ORDER_TIME_GTC
                ),

                "type_filling": (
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


            # For non-Market Execution modes,
            # include the requested current price.
            if int(
                info.trade_exemode
            ) != market_execution:

                request[
                    "price"
                ] = current_price


            # ========================================
            # FINAL BROKER ORDER CHECK
            # ========================================

            check = mt5.order_check(
                request
            )


            if check is None:

                raise MT5DemoExecutionError(
                    "order_check returned None: "
                    f"{mt5.last_error()}"
                )


            check_retcode = int(
                check.retcode
            )

            check_comment = str(
                check.comment or ""
            )


            if check_retcode != 0:

                raise MT5DemoExecutionError(
                    "Final order_check rejected: "
                    f"{check_retcode} "
                    f"{check_comment}"
                )


            # ========================================
            # ACTUAL DEMO ORDER SEND
            # ========================================

            result = mt5.order_send(
                request
            )


            if result is None:

                raise MT5DemoExecutionError(
                    "order_send returned None: "
                    f"{mt5.last_error()}"
                )


            retcode = int(
                result.retcode
            )

            result_comment = str(
                result.comment or ""
            )


            accepted_codes = {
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


            accepted = (
                retcode
                in accepted_codes
            )


            if not accepted:

                raise MT5DemoExecutionError(
                    "DEMO order_send rejected: "
                    f"retcode={retcode}, "
                    f"comment={result_comment}"
                )


            order_ticket = (
                int(
                    result.order
                )
                if int(
                    result.order
                ) > 0
                else None
            )


            deal_ticket = (
                int(
                    result.deal
                )
                if int(
                    result.deal
                ) > 0
                else None
            )


            # ========================================
            # IDENTIFY POSITION
            #
            # There were ZERO positions before send,
            # therefore a new position is unambiguous.
            # ========================================

            position_ticket = None

            positions_after = (
                mt5.positions_get()
            )


            if positions_after is not None:

                matching = [
                    position
                    for position
                    in positions_after
                    if (
                        str(
                            position.symbol
                        ).upper()
                        == symbol
                        and int(
                            getattr(
                                position,
                                "magic",
                                0,
                            )
                        )
                        == int(
                            magic
                        )
                    )
                ]


                if len(
                    matching
                ) == 1:

                    position_ticket = int(
                        matching[0].ticket
                    )


                elif len(
                    positions_after
                ) == 1:

                    position_ticket = int(
                        positions_after[
                            0
                        ].ticket
                    )


            if (
                retcode
                == int(
                    mt5.TRADE_RETCODE_PLACED
                )
            ):

                execution_state = (
                    "PLACED"
                )

            elif (
                retcode
                == int(
                    mt5.TRADE_RETCODE_DONE_PARTIAL
                )
            ):

                execution_state = (
                    "PARTIAL"
                )

            elif position_ticket is not None:

                execution_state = (
                    "OPEN"
                )

            else:

                # Could have opened and closed
                # immediately at broker side.
                execution_state = (
                    "EXECUTED_NO_OPEN_POSITION"
                )


            executed_price = float(
                getattr(
                    result,
                    "price",
                    0.0,
                )
                or 0.0
            )


            return DemoExecutionResult(
                accepted=True,

                execution_state=(
                    execution_state
                ),

                decision_id=(
                    decision_id
                ),

                login_masked=(
                    _mask_login(
                        login
                    )
                ),

                server=server,

                symbol=symbol,
                direction=direction,

                volume=float(
                    volume
                ),

                requested_price=float(
                    current_price
                ),

                executed_price=(
                    executed_price
                ),

                stop_loss=(
                    stop_loss
                ),

                take_profit=(
                    take_profit
                ),

                spread_points=float(
                    spread_points
                ),

                order_check_retcode=(
                    check_retcode
                ),

                order_check_comment=(
                    check_comment
                ),

                retcode=retcode,

                comment=(
                    result_comment
                ),

                order_ticket=(
                    order_ticket
                ),

                deal_ticket=(
                    deal_ticket
                ),

                position_ticket=(
                    position_ticket
                ),

                order_sent=True,

                mode=(
                    "DEMO_EXECUTION"
                ),
            )


        finally:

            mt5.shutdown()
