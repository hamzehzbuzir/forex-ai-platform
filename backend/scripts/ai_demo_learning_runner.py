from __future__ import annotations

import argparse
import asyncio
import inspect
import math
import os
import time
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

import MetaTrader5 as mt5
from sqlalchemy import select

from ai_trading_engine.indicators.technical import (
    clear_indicator_cache,
)
from app.services.lot_sizing import (
    dynamic_max_lot,
)
from app.api.routes.mt5_accounts import (
    apply_mt5_snapshot,
    sync_mt5_deals,
    sync_mt5_position_snapshots,
)
from app.core.security import decrypt_text
from app.database.session import (
    AsyncSessionLocal,
)
from app.models.ai_learning_sample import (
    AILearningSample,
)
from app.models.ai_trade_decision import (
    AITradeDecision,
)
from app.models.mt5_account import (
    MT5Account,
)
from app.models.user import (
    User,
)
from app.services.ai_decision_explanation import (
    DecisionExplanation,
)
from app.services.ai_engine_adapter import (
    AIEngineAdapter,
)
from app.services.ai_learning_service import (
    attach_mt5_trade_ticket,
    mark_decision_status,
    save_ai_trade_decision,
)
from app.services.ai_model_training import (
    maybe_train_candidate,
)
from app.services.notification_service import (
    create_notification,
)
from app.services.ai_cold_start_confidence import (
    cold_start_confidence,
    load_strategy_regime_history,
)
from app.services.ai_post_trade_diagnosis import (
    diagnose_closed_trade,
)
from app.services.ai_strategy_schedule import (
    STRATEGY_SCHEDULES,
    StrategySchedule,
    select_required_context,
    strategies_due_for,
    validate_live_zone_entry,
    validate_strategy_schedules,
    watcher_timeframes,
)
from app.services.ai_trade_excursion_recovery import (
    PARTIAL_RECOVERED_TRADE,
    apply_excursion_recovery_policy,
    classify_excursion_recovery,
)
from app.services.ai_trade_excursion_state import (
    clear_trade_excursion_state,
    load_trade_excursion_state,
    save_trade_excursion_state,
)
from app.services.ai_trade_excursion_tracker import (
    TradeExcursionTracker,
)
from app.services.economic_news_calendar_ingestion import (
    refresh_or_use_valid_calendar,
)
from app.services.economic_news_calendar_refresh import (
    EconomicCalendarRefreshScheduler,
)
from app.services.economic_news_guard import (
    EconomicNewsGuard,
)
from app.services.mt5_closed_candle_watcher import (
    NewClosedCandleWatcher,
)
from app.services.mt5_demo_execution import send_demo_market_order
from app.services.mt5_demo_trade_management import (
    get_management_actions,
    manage_demo_position,
)
from app.services.mt5_multi_timeframe import (
    MT5MultiTimeframeError,
    read_multi_timeframe_candles,
)
from app.services.mt5_service import (
    MT5AccountSnapshot,
    MT5PositionData,
    _deal_from_mt5,
)
from app.services.ai_signal_evaluation_log import (
    record_signal_evaluation,
)
from app.services.precision_sl_tp import (
    build_precision_sl_tp_plan,
    build_strategy_own_plan,
    uses_precision_plan,
)
from app.services.runner_heartbeat import (
    RunnerHeartbeat,
)
from app.services.subscription_entitlements import (
    entitlements_for,
    is_demo_approved,
    strategy_access_decision,
)
from app.services.windows_named_mutex import (
    WindowsNamedMutex,
)

# ==================================================
# FIRST-NIGHT CONTROL
# ==================================================

DEFAULT_ACCOUNT_ID = (
    "14c447f0-134a-4219-a4a7-0f6dcb7cb73e"
)

# GBPAUD and AUDJPY joined 2026-09-06: both passed carry_trade's full
# validation gate on real H1 history and both beat AUDUSD doing it
# (PF 1.686 and 1.539 vs 1.322) - see ai_strategy_schedule.py's
# carry_trade entry. A symbol listed here is only actually traded by a
# strategy whose schedule allows it, so widening this tuple never
# silently exposes a strategy to a symbol it wasn't measured on.
SYMBOLS = (
    "GBPUSD",
    "EURUSD",
    "USDJPY",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "NZDUSD",
    "XAUUSD",
    "GBPAUD",
    "AUDJPY",
)


# The cadence registry is validated against every AI strategy at import time.
# A strategy is scanned only on the close of its configured primary timeframe.
validate_strategy_schedules()

WATCH_TIMEFRAMES = watcher_timeframes()

# Account-scoped so two different accounts' processes never contend for
# the same mutex - runner_control.py sets AI_MT5_ACCOUNT_ID in the child
# process's env before spawning it, i.e. before this module is even
# imported, so this always reflects the account this process belongs to.
# Still blocks a *second* process for the *same* account from starting
# (the actual safety property this mutex exists for).
#
# Global\, not Local\: the autostart task runs the supervised runner in
# session 0 (it starts before anyone logs on), while a runner started from
# the app's Run button lives in the desktop session. Local\ is per-session,
# so those two would never see each other and both would trade.
RUNNER_MUTEX_NAME = (
    r"Global\ForexAIPlatformDemoLearningRunner_"
    + os.getenv("AI_MT5_ACCOUNT_ID", DEFAULT_ACCOUNT_ID).strip()
)

PRIMARY_CANDLES = 320

# Broker execution is fail-closed when the trusted economic calendar is
# missing, malformed, stale, or inside a configured news blackout window.
NEWS_GUARD = EconomicNewsGuard.from_env()

# Fetches the next calendar while the runner stays up (lead time + interval,
# backoff on failure). It never allows a trade itself - NEWS_GUARD decides.
NEWS_CALENDAR_REFRESH = EconomicCalendarRefreshScheduler.from_env(
    NEWS_GUARD.calendar_path
)

CONTEXT_CANDLES = 160

POLL_SECONDS = 10

HEARTBEAT_SECONDS = 300


def env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


# Explicit research collection mode. This only bypasses strategy validation;
# load_demo_account still hard-blocks every non-DEMO account.
ALLOW_RESEARCH_DEMO_STRATEGIES = env_flag("ALLOW_RESEARCH_DEMO_STRATEGIES")


# Fallback only: real trades size against
# app.services.lot_sizing.dynamic_max_lot(balance) per candidate/order
# now (see build_candidate / candidate["volume_ceiling"]). This constant
# is just what's used if that lookup is unavailable for some reason.
MAX_LOT = 0.01

MAX_OPEN_POSITIONS = 10

DEFAULT_RISK_PER_TRADE_PERCENT = 0.25

MAX_RISK_PERCENT = 1.00

MAX_TOTAL_RISK_PERCENT = 1.00

MIN_RISK_REWARD = 1.50

# Strategies validated on their own SL/TP must not be gated on a ratio their
# backtest never used. gold_2_zero_reversal passed at a fixed 1.3:1 target;
# 1.25 leaves room for the quote moving between candle close and order.
STRATEGY_MIN_RISK_REWARD = {
    "gold_2_zero_reversal": 1.25,
}

# Strategies whose validated backtest held every trade until its own
# stop-loss or take-profit. BacktestEngine has no break-even move, no M1
# reversal close and no peak-retracement close, so the live trade manager
# must not apply them either: for these positions monitor_until_closed asks
# manage_demo_position to keep only MAE/MFE tracking. carry_trade's AUDJPY
# evidence exited 99 times at the stop and 59 times at the target, held a
# median of about 4 days, and swap was a large part of its profit; cutting
# winners on the first M1 reversal turns that into a different, unvalidated
# strategy.
HOLD_TO_TARGET_STRATEGIES = frozenset({"carry_trade"})


def holds_to_target(strategy: str | None) -> bool:
    """True when this strategy's positions must run to their own SL/TP.

    A missing or unknown strategy returns False, which keeps the normal
    break-even and profit-protection management.
    """

    if not strategy:
        return False

    return str(strategy).strip().lower() in HOLD_TO_TARGET_STRATEGIES

MAX_SPREAD_STOP_FRACTION = 0.15

# Candidate ranking granularity for risk.
#
# Candidates were previously ranked by raw float risk_percent, with
# risk_reward as a secondary key. Because risk_percent is a continuous
# float, two candidates practically never tie exactly - so the secondary
# risk_reward key never actually broke anything, and a candidate risking
# 0.2401% would lose to one risking 0.2400% (a difference of well under
# one cent on a small account) no matter how much better its reward was.
#
# Rounding risk into 0.01%-wide buckets restores the original intent:
# genuinely different risk levels still rank by safety first, but
# candidates whose risk is economically indistinguishable are decided by
# reward instead of by float noise.
RISK_RANKING_BUCKET_PERCENT = 0.01


def candidate_rank_key(
    candidate: dict[str, Any],
) -> tuple[float, float]:
    """Ranking key: safest risk bucket first, then highest reward.

    Deliberately does NOT consider strategy_raw_score - raw scores are
    not calibrated and are not comparable across different strategies.
    """

    risk_percent = float(
        candidate.get(
            "risk_percent",
            0.0,
        )
    )

    risk_reward = float(
        candidate.get(
            "risk_reward",
            0.0,
        )
    )

    risk_bucket = (
        math.floor(
            risk_percent
            / RISK_RANKING_BUCKET_PERCENT
            + 1e-9
        )
        * RISK_RANKING_BUCKET_PERCENT
    )

    return (
        risk_bucket,
        -risk_reward,
    )


TERMINAL_PATH = os.getenv(
    "MT5_TERMINAL_PATH",
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
)



# ==================================================
# GLOBAL MT5 ACCESS SERIALIZER
#
# Multiple positions may coexist, but Python/MT5
# terminal API calls are serialized to prevent
# initialize/shutdown collisions between:
#
# - watcher
# - scanner
# - execution
# - trade monitors
# ==================================================

MT5_ASYNC_LOCK = asyncio.Lock()


async def mt5_to_thread(
    func,
    *args,
    **kwargs,
):

    async with MT5_ASYNC_LOCK:

        return await asyncio.to_thread(
            func,
            *args,
            **kwargs,
        )


def utc_now() -> datetime:

    return datetime.now(
        UTC
    )


def decimal_or_none(
    value: Any,
) -> Decimal | None:

    if value is None:
        return None

    return Decimal(
        str(value)
    )


def account_id_from_env() -> UUID:

    value = os.getenv(
        "AI_MT5_ACCOUNT_ID",
        DEFAULT_ACCOUNT_ID,
    ).strip()

    return UUID(
        value
    )


async def load_dynamic_max_open_positions() -> int:
    """
    Load the trader-selected account limit.

    PostgreSQL is authoritative.

    MAX_OPEN_POSITIONS remains a hard application
    ceiling and safe fallback. The database value
    can only reduce/equal that ceiling, never
    increase beyond 10.
    """

    account_id = account_id_from_env()

    async with AsyncSessionLocal() as db:

        account = await db.get(
            MT5Account,
            account_id,
        )

        if account is None:

            raise RuntimeError(
                "Configured MT5 account "
                "does not exist in PostgreSQL."
            )

        user = await db.get(
            User,
            account.user_id,
        )

        if user is None:

            raise RuntimeError(
                "Configured MT5 account owner does not exist."
            )

        raw_value = getattr(
            account,
            "maximum_open_trades",
            MAX_OPEN_POSITIONS,
        )

        try:
            value = int(raw_value)

        except (TypeError, ValueError):
            value = MAX_OPEN_POSITIONS

        return max(
            1,
            min(
                MAX_OPEN_POSITIONS,
                value,
            ),
        )


def account_is_connected(account) -> bool:
    """True only when the account row says CONNECTED.

    Accepts the ConnectionStatus enum or its plain string value. Anything
    else - DISCONNECTED, a missing value - is not connected.
    """

    connection_status = getattr(
        account,
        "connection_status",
        None,
    )

    connection_status = getattr(
        connection_status,
        "value",
        connection_status,
    )

    return str(
        connection_status
    ).strip().upper() == "CONNECTED"


async def load_dynamic_risk_limits() -> dict[str, float]:
    """Load durable account risk limits from PostgreSQL.

    ai_trading_enabled is False for an account that is not CONNECTED.
    """
    async with AsyncSessionLocal() as db:
        account = await db.get(
            MT5Account,
            account_id_from_env(),
        )

        if account is None:
            raise RuntimeError(
                "Configured MT5 account does not exist in PostgreSQL."
            )

        risk_per_trade = float(
            getattr(
                account,
                "risk_per_trade_percent",
                DEFAULT_RISK_PER_TRADE_PERCENT,
            )
        )
        maximum_daily_loss = float(
            getattr(
                account,
                "maximum_daily_loss_percent",
                2.0,
            )
        )
        ai_trading_enabled = bool(
            getattr(
                account,
                "ai_trading_enabled",
                False,
            )
        )

        # Defence in depth: load_demo_account only checks CONNECTED at
        # startup. An account the user disconnected afterwards must never
        # trade, even if its AI switch was left (or later turned) on.
        account_connected = account_is_connected(account)

        if not account_connected:
            ai_trading_enabled = False

        if not 0.25 <= risk_per_trade <= MAX_RISK_PERCENT:
            raise RuntimeError(
                "Stored risk per trade is outside the enforced 0.25%-1.00% range."
            )
        if not 1.0 <= maximum_daily_loss <= 10.0:
            raise RuntimeError(
                "Stored daily loss limit is outside the enforced 1.00%-10.00% range."
            )

        return {
            "risk_per_trade_percent": risk_per_trade,
            "maximum_daily_loss_percent": maximum_daily_loss,
            "ai_trading_enabled": ai_trading_enabled,
            "account_connected": account_connected,
        }


def ai_paused_reason(risk_limits: dict[str, Any]) -> str:
    """Log text for why load_dynamic_risk_limits said not to trade."""

    if risk_limits.get("account_connected", True) is False:
        return "account is not marked CONNECTED in PostgreSQL."

    return "PostgreSQL account safety switch is off."


async def load_demo_account():

    account_id = (
        account_id_from_env()
    )

    async with AsyncSessionLocal() as db:

        result = await db.execute(
            select(
                MT5Account
            ).where(
                MT5Account.id
                == account_id
            )
        )

        account = (
            result.scalar_one_or_none()
        )

        if account is None:

            raise RuntimeError(
                "Configured MT5 account "
                "does not exist in PostgreSQL."
            )

        user = await db.get(
            User,
            account.user_id,
        )

        if user is None:

            raise RuntimeError(
                "Configured MT5 account owner does not exist."
            )

        if not entitlements_for(
            user.plan
        ).automated_demo_trading:

            raise RuntimeError(
                f"HARD BLOCK: {user.plan.value} does not include "
                "automated DEMO trading."
            )


        mode = getattr(
            account.trading_mode,
            "value",
            account.trading_mode,
        )


        if str(
            mode
        ).upper() != "DEMO":

            raise RuntimeError(
                "HARD BLOCK: configured "
                "database account is not DEMO."
            )


        connection_status = getattr(
            account.connection_status,
            "value",
            account.connection_status,
        )


        if str(
            connection_status
        ).upper() != "CONNECTED":

            raise RuntimeError(
                "Saved MT5 account is not "
                "marked CONNECTED."
            )


        login = int(
            decrypt_text(
                account.encrypted_account_number
            )
        )


        return {
            "account_id": account.id,

            "user_id": account.user_id,

            "login": login,

            "server": str(
                account.server_name
            ),

            "currency": (
                account.currency
            ),

            "plan": user.plan,
        }


async def load_current_subscription_plan():

    async with AsyncSessionLocal() as db:

        account = await db.get(
            MT5Account,
            account_id_from_env(),
        )

        if account is None:

            raise RuntimeError(
                "Configured MT5 account does not exist in PostgreSQL."
            )

        user = await db.get(
            User,
            account.user_id,
        )

        if user is None:

            raise RuntimeError(
                "Configured MT5 account owner does not exist."
            )

        return user.plan


# A just-launched MT5 terminal needs a few seconds to finish handshaking
# with the broker server. If ensure_terminal_identity() is called right
# as the terminal is starting up (e.g. mt5.initialize() auto-launching
# it), a single immediate attempt can hit a transient
# "(-6, 'Authorization failed')" even though the terminal is perfectly
# fine seconds later - this previously killed the whole runner process
# on startup for no real reason. Retry with backoff instead of treating
# every transient hiccup as fatal.
TERMINAL_IDENTITY_MAX_ATTEMPTS = 10
TERMINAL_IDENTITY_RETRY_SECONDS = 5.0


def _ensure_terminal_identity_once(
    *,
    expected_login: int,
    expected_server: str,
) -> None:

    if not mt5.initialize(
        path=TERMINAL_PATH
    ):

        raise RuntimeError(
            f"MT5 initialize failed: "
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
            raise RuntimeError(
                "terminal_info unavailable."
            )


        if account is None:
            raise RuntimeError(
                "account_info unavailable."
            )


        if not terminal.connected:

            raise RuntimeError(
                "MT5 terminal disconnected."
            )


        if not terminal.trade_allowed:

            raise RuntimeError(
                "MT5 Algo Trading disabled."
            )


        if terminal.tradeapi_disabled:

            raise RuntimeError(
                "External Python trading "
                "API disabled."
            )


        if (
            int(account.login)
            != int(expected_login)
        ):

            raise RuntimeError(
                "HARD BLOCK: terminal login "
                "does not match selected account."
            )


        if (
            str(account.server)
            != str(expected_server)
        ):

            raise RuntimeError(
                "HARD BLOCK: terminal server "
                "does not match selected account."
            )


        if (
            int(account.trade_mode)
            != int(
                mt5.ACCOUNT_TRADE_MODE_DEMO
            )
        ):

            raise RuntimeError(
                "HARD BLOCK: active MT5 "
                "account is not DEMO."
            )


        if not account.trade_allowed:

            raise RuntimeError(
                "Account trading disabled."
            )


        if not account.trade_expert:

            raise RuntimeError(
                "Expert/API trading disabled."
            )


    finally:

        mt5.shutdown()


def ensure_terminal_identity(
    *,
    expected_login: int,
    expected_server: str,
) -> None:

    last_error: Exception | None = None

    for attempt in range(
        1,
        TERMINAL_IDENTITY_MAX_ATTEMPTS + 1,
    ):

        try:

            _ensure_terminal_identity_once(
                expected_login=expected_login,
                expected_server=expected_server,
            )

            return

        except RuntimeError as exc:

            last_error = exc

            # HARD BLOCK conditions (wrong account/server/mode, trading
            # disabled) are configuration problems, not startup timing
            # issues - retrying won't fix them, so fail immediately.
            if "HARD BLOCK" in str(exc):
                raise

            if attempt >= TERMINAL_IDENTITY_MAX_ATTEMPTS:
                break

            print(
                f"MT5 terminal not ready yet "
                f"(attempt {attempt}/"
                f"{TERMINAL_IDENTITY_MAX_ATTEMPTS}): "
                f"{exc}. Retrying in "
                f"{TERMINAL_IDENTITY_RETRY_SECONDS}s..."
            )

            time.sleep(
                TERMINAL_IDENTITY_RETRY_SECONDS
            )

    raise RuntimeError(
        "MT5 terminal identity check failed after "
        f"{TERMINAL_IDENTITY_MAX_ATTEMPTS} attempts: "
        f"{last_error}"
    )


def analysis_to_dict(
    analysis,
) -> dict[str, Any]:

    to_dict = getattr(
        analysis,
        "to_dict",
        None,
    )

    if callable(
        to_dict
    ):
        return dict(
            to_dict()
        )

    return dict(
        vars(analysis)
    )


def missing_context_timeframes(
    context,
    schedules: tuple[StrategySchedule, ...],
) -> tuple[str, ...]:

    available = {
        str(key).strip().upper()
        for key, candles in (
            context.items()
            if isinstance(context, dict)
            else []
        )
        if candles
    }

    required = {
        timeframe
        for schedule in schedules
        for timeframe in schedule.context_timeframes
    }

    return tuple(
        sorted(required - available)
    )


# ==================================================
# CARRY TRADE: LIVE BROKER SWAPS
#
# carry_trade picks its direction from the broker's
# overnight swap, and its validated edge (AUDJPY,
# 158 trades over ~4 years, PF 1.212) includes that
# swap income. Built without swap data it falls back
# to a static table that has no AUDJPY entry and
# never fires. So the runner reads the live swap for
# the exact symbol it is scanning and passes it in,
# in the same raw MT5 points that
# scripts/backtest_carry_trade.py passes.
#
# Every other constructor argument stays at the
# CarryTrade default, which is what the validated
# run used: stop_atr_mult=4.5, reward_risk=2.0,
# pullback_recency_bars=1, min_carry_points=2.0.
# ==================================================

CARRY_TRADE_STRATEGY = "carry_trade"

# A swap-free (Islamic) account reports 0 both ways,
# or a DISABLED swap_mode (below); either one skips.
# Real carry on the validated pair is several points,
# so this only has to separate "zero" from "not zero".
SWAP_FREE_TOLERANCE_POINTS = 1e-6

# MT5's SYMBOL_SWAP_MODE_DISABLED: the account is charged and paid no
# swap on this symbol, whatever swap_long/swap_short still report. Kept
# as a literal so the check does not depend on the installed package.
SYMBOL_SWAP_MODE_DISABLED = 0

# MT5's SYMBOL_SWAP_MODE_POINTS: swap_long/swap_short are in points. This is
# the only unit carry_trade was validated in - the backtest and
# min_carry_points=2.0 both use raw points - so every other mode (currency,
# interest percent, reopen) or an unreadable mode is skipped, not guessed.
SYMBOL_SWAP_MODE_POINTS = 1

# Signal-evaluation outcome for a carry_trade skip caused by the account's
# swap terms (swap-free, or swap not quoted in points). It is not
# NOT_VALIDATED: the strategy is approved, this account just cannot run it.
CARRY_SWAP_SKIP_OUTCOME = "SWAP_UNSUITABLE"


def read_symbol_swaps(
    *,
    symbol: str,
    expected_login: int,
    expected_server: str,
) -> dict[str, Any]:
    """Read the broker's live swap for one symbol, in raw MT5 points.

    Never raises. On any failure - MT5 not initialising, a different
    account in the terminal, symbol_info() returning None, or a swap
    field that is missing or not a finite number - it returns a dict
    whose "error" says why, and the caller skips the trade. It never
    falls back to a static swap table.
    """

    try:

        if not mt5.initialize(
            path=TERMINAL_PATH
        ):

            return {
                "error": (
                    "MT5 initialize failed: "
                    f"{mt5.last_error()}"
                ),
            }

    except Exception as exc:  # noqa: BLE001 - must not break the scan

        return {
            "error": (
                "MT5 initialize raised "
                f"{type(exc).__name__}: {exc}"
            ),
        }


    try:

        account = mt5.account_info()

        if account is None:

            return {"error": "account_info unavailable."}

        if int(account.login) != int(expected_login):

            return {"error": "MT5 login changed."}

        if (
            str(account.server).strip().casefold()
            != str(expected_server).strip().casefold()
        ):

            return {"error": "MT5 server changed."}

        info = mt5.symbol_info(symbol)

        if info is None:

            return {
                "error": (
                    f"symbol_info({symbol}) returned None: "
                    f"{mt5.last_error()}"
                ),
            }

        swap_long = getattr(info, "swap_long", None)
        swap_short = getattr(info, "swap_short", None)

        try:

            swap_long = float(swap_long)
            swap_short = float(swap_short)

        except (TypeError, ValueError):

            return {
                "error": (
                    f"{symbol} swap is not a number: "
                    f"long={swap_long!r} short={swap_short!r}"
                ),
            }

        if not (
            math.isfinite(swap_long)
            and math.isfinite(swap_short)
        ):

            return {
                "error": (
                    f"{symbol} swap is not finite: "
                    f"long={swap_long} short={swap_short}"
                ),
            }

        swap_mode = getattr(info, "swap_mode", None)

        return {
            "error": None,
            "swap_long": swap_long,
            "swap_short": swap_short,
            "swap_mode": (
                int(swap_mode)
                if isinstance(swap_mode, (int, float))
                else None
            ),
        }

    except Exception as exc:  # noqa: BLE001 - must not break the scan

        return {
            "error": (
                f"swap read raised {type(exc).__name__}: {exc}"
            ),
        }

    finally:

        try:
            mt5.shutdown()
        except Exception:  # noqa: BLE001 - shutdown failure is not fatal
            pass


def carry_trade_swap_decision(
    *,
    symbol: str,
    swap_read: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Turn a live swap read into carry_trade's constructor inputs.

    Returns (strategy_kwargs, None) when the strategy may be evaluated,
    or (None, evaluation) when it must be skipped. The evaluation holds
    the outcome, reject_reason and meta to record, so the Diagnostics
    page can say why carry_trade did not trade.
    """

    error = swap_read.get("error")

    if error:

        return None, {
            "outcome": "ERROR",
            "reject_reason": "SWAP_INFO_UNAVAILABLE",
            "meta": {"error": str(error)},
        }

    swap_long = float(swap_read["swap_long"])
    swap_short = float(swap_read["swap_short"])

    meta = {
        "swap_long": swap_long,
        "swap_short": swap_short,
        "swap_mode": swap_read.get("swap_mode"),
    }

    swaps_disabled = (
        swap_read.get("swap_mode") == SYMBOL_SWAP_MODE_DISABLED
    )

    swaps_zero = (
        abs(swap_long) <= SWAP_FREE_TOLERANCE_POINTS
        and abs(swap_short) <= SWAP_FREE_TOLERANCE_POINTS
    )

    if swaps_disabled or swaps_zero:

        # Swap-free account: the carry income that is part of the
        # validated edge does not exist here, so the strategy must not
        # trade on this account. A symbol whose swap_mode is DISABLED
        # counts as swap-free even if it still reports non-zero
        # swap_long/swap_short, because no swap is actually charged or
        # paid. Fail closed on either signal.
        return None, {
            "outcome": CARRY_SWAP_SKIP_OUTCOME,
            "reject_reason": "SWAP_FREE_NO_CARRY",
            "meta": meta,
        }

    if swap_read.get("swap_mode") != SYMBOL_SWAP_MODE_POINTS:

        # The direction and the min_carry_points threshold were measured
        # in raw points. Swaps quoted in money, an interest percentage or
        # a reopen mode - or a mode that could not be read - are numbers
        # in another unit, so fail closed rather than compare them.
        return None, {
            "outcome": CARRY_SWAP_SKIP_OUTCOME,
            "reject_reason": "SWAP_UNITS_NOT_POINTS",
            "meta": meta,
        }

    return {
        "swap_long": {symbol: swap_long},
        "swap_short": {symbol: swap_short},
    }, None


def analyze_strategy(
    *,
    adapter: AIEngineAdapter,
    schedule: StrategySchedule,
    batch,
    strategy_kwargs: dict[str, Any] | None = None,
):

    kwargs = {
        "candles": batch.candles,

        "symbol": batch.symbol,

        "strategy_name": (
            schedule.strategy_name
        ),
    }


    # V1.1 adapter supports context_candles
    # in the upgraded integration.
    #
    # Keep this introspection so the runner
    # cannot accidentally call a mismatched
    # adapter interface.
    signature = inspect.signature(
        adapter.analyze_selected_strategy
    )


    if (
        "context_candles"
        in signature.parameters
    ):

        kwargs[
            "context_candles"
        ] = select_required_context(
            batch.context_candles,
            schedule,
        )


    if strategy_kwargs:

        # Fail closed: building the strategy without the inputs it was
        # given (e.g. carry_trade's live swaps) would silently evaluate
        # a different strategy from the one that was validated.
        if "strategy_kwargs" not in signature.parameters:

            raise RuntimeError(
                "AI adapter does not accept strategy_kwargs; "
                f"{schedule.strategy_name} cannot be built "
                "with its live inputs."
            )

        kwargs["strategy_kwargs"] = dict(
            strategy_kwargs
        )


    return (
        adapter.analyze_selected_strategy(
            **kwargs
        )
    )


def build_candidate(
    *,
    batch,
    analysis_data: dict[str, Any],
    schedule: StrategySchedule,
    max_risk_percent: float,
    evaluation_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """
    evaluation_sink: if given, one dict is appended describing what
    happened to this signal - accepted, or which gate rejected it and
    why. The caller (scan_symbol, which is async) writes them to
    ai_signal_evaluations afterwards.

    A sink rather than a direct write on purpose: this function is
    synchronous and sits directly on the live trading path, so it stays
    free of I/O and of any failure mode that could abort a cycle.
    """

    strategy_name = schedule.strategy_name

    def _log(outcome: str, reason: str | None = None, **extra: Any) -> None:
        if evaluation_sink is None:
            return
        record = {
            "symbol": getattr(batch, "symbol", None),
            "strategy": strategy_name,
            "timeframe": schedule.primary_timeframe,
            "direction": analysis_data.get("direction", ""),
            "outcome": outcome,
            "reject_reason": reason,
            "market_regime": analysis_data.get("market_regime"),
            "session": analysis_data.get("session"),
            "bid": getattr(batch, "bid", None),
            "ask": getattr(batch, "ask", None),
            "spread_price": getattr(batch, "spread_price", None),
            "raw_entry": analysis_data.get("entry_price"),
            "raw_stop_loss": analysis_data.get("stop_loss"),
            "raw_take_profit": analysis_data.get("take_profit"),
            "meta": analysis_data.get("indicators"),
        }
        record.update(extra)
        evaluation_sink.append(record)

    # ==================================================
    # 1. VALID STRATEGY SETUP
    # ==================================================

    if not bool(
        analysis_data.get(
            "signal_available",
            False,
        )
    ):

        return None


    direction = str(
        analysis_data.get(
            "direction",
            "",
        )
    ).lower()


    if direction not in {
        "long",
        "short",
    }:

        return None


    # ==================================================
    # 2. LIVE EXECUTABLE ENTRY
    #
    # LONG  -> ASK
    # SHORT -> BID
    # ==================================================

    if direction == "long":

        live_entry = float(
            batch.ask
        )

    else:

        live_entry = float(
            batch.bid
        )


    if live_entry <= 0.0:

        return None


    spread_price = max(
        0.0,
        float(
            batch.spread_price
        ),
    )


    # ==================================================
    # 3. PRIMARY + CONFIGURED STRUCTURAL CONTEXT
    # ==================================================

    primary_candles = list(
        getattr(
            batch,
            "candles",
            [],
        )
        or []
    )


    context_map = (
        getattr(
            batch,
            "context_candles",
            {},
        )
        or {}
    )


    selected_context = select_required_context(
        context_map,
        schedule,
    )


    zone_ok, zone_name, zone_price, zone_max_distance = (
        validate_live_zone_entry(
            schedule=schedule,
            direction=direction,
            indicators=analysis_data.get(
                "indicators"
            ),
            live_entry=live_entry,
            spread_price=spread_price,
        )
    )

    if not zone_ok:

        print(
            f"[{getattr(batch, 'symbol', '?')}] "
            f"ZONE BLOCK | {strategy_name} | "
            f"{zone_name}={zone_price} | "
            f"max_distance={zone_max_distance}"
        )

        _log(
            "ZONE_DISTANCE",
            f"{zone_name}={zone_price} max_distance={zone_max_distance}",
        )
        return None

    structural_context = list(
        selected_context.get(
            schedule.context_timeframes[0],
            [],
        )
        or []
    )


    if not primary_candles:

        return None


    # ==================================================
    # 4. PRECISION STRUCTURAL PLAN
    #
    # IMPORTANT:
    # - No fixed-pip replacement.
    # - No ATR widening.
    # - No widening to satisfy risk.
    # - Too-far structure => WAIT / REJECT.
    # ==================================================

    if uses_precision_plan(strategy_name):

        precision = build_precision_sl_tp_plan(
            strategy=strategy_name,
            direction=direction,
            entry=live_entry,
            primary_candles=primary_candles,
            context_candles=structural_context,
            spread_price=spread_price,
        )

    elif not is_demo_approved(strategy_name):

        # ALLOW_RESEARCH_DEMO_STRATEGIES lets research strategies past the
        # governance gate; trading on a strategy's own levels is earned by
        # passing backtest evidence, which research strategies lack.
        _log("NOT_VALIDATED", "STRATEGY_OWN_PLAN_REQUIRES_DEMO_APPROVAL")
        return None

    else:

        precision = build_strategy_own_plan(
            strategy=strategy_name,
            direction=direction,
            entry=live_entry,
            stop_loss=analysis_data.get("stop_loss"),
            take_profit=analysis_data.get("take_profit"),
        )


    if not precision.accepted:

        print(
            f"[{getattr(batch, 'symbol', '?')}] "
            f"PRECISION BLOCK | "
            f"{strategy_name} | "
            f"{precision.reason}"
        )

        _log("PRECISION_PLAN", precision.reason)
        return None


    if (
        precision.stop_loss
        is None
        or precision.take_profit
        is None
        or precision.risk_reward
        is None
    ):

        return None


    sl = float(
        precision.stop_loss
    )

    tp = float(
        precision.take_profit
    )


    # ==================================================
    # 5. VERIFY PRECISION GEOMETRY AGAIN
    # ==================================================

    if direction == "long":

        if not (
            sl
            < live_entry
            < tp
        ):

            return None

    else:

        if not (
            tp
            < live_entry
            < sl
        ):

            return None


    risk_distance = abs(
        live_entry
        - sl
    )

    reward_distance = abs(
        tp
        - live_entry
    )


    if (
        risk_distance <= 0.0
        or reward_distance <= 0.0
    ):

        return None


    # Always recalculate from final Precision levels.
    actual_rr = (
        reward_distance
        / risk_distance
    )


    min_risk_reward = STRATEGY_MIN_RISK_REWARD.get(
        strategy_name,
        MIN_RISK_REWARD,
    )

    if (
        actual_rr
        < min_risk_reward
    ):

        print(
            f"[{getattr(batch, 'symbol', '?')}] "
            f"PRECISION BLOCK | "
            f"{strategy_name} | "
            f"RR_TOO_LOW_AFTER_STRUCTURE | "
            f"RR={actual_rr:.2f}"
        )

        _log(
            "RR_TOO_LOW",
            f"RR={actual_rr:.2f} < {min_risk_reward}",
            final_entry=live_entry,
            final_stop_loss=sl,
            final_take_profit=tp,
            final_risk_reward=actual_rr,
        )
        return None


    # ==================================================
    # 6. SPREAD VS FINAL STRUCTURAL STOP
    # ==================================================

    if (
        spread_price > 0.0
        and (
            spread_price
            / risk_distance
        )
        > MAX_SPREAD_STOP_FRACTION
    ):

        print(
            f"[{getattr(batch, 'symbol', '?')}] "
            f"PRECISION BLOCK | "
            f"{strategy_name} | "
            f"SPREAD_TOO_LARGE_VS_FINAL_STOP"
        )

        _log(
            "SPREAD_VS_STOP",
            f"spread={spread_price} risk_distance={risk_distance}",
            final_entry=live_entry,
            final_stop_loss=sl,
            final_take_profit=tp,
            final_risk_reward=actual_rr,
        )
        return None


    # ==================================================
    # 7. HARD DEMO RISK
    # ==================================================

    equity = float(
        batch.equity
    )

    tick_size = float(
        batch.tick_size
    )

    tick_value = float(
        batch.tick_value_per_lot
    )

    volume_min = float(
        batch.volume_min
    )

    volume_max = float(
        getattr(batch, "volume_max", 0.0)
        or 0.0
    )

    volume_step = float(
        getattr(batch, "volume_step", 0.0)
        or 0.0
    )

    account_balance = float(
        getattr(batch, "balance", 0.0)
        or 0.0
    )


    if (
        equity <= 0.0
        or tick_size <= 0.0
        or tick_value <= 0.0
        or volume_min <= 0.0
    ):

        return None


    # ==================================================
    # DYNAMIC LOT SIZING
    #
    # Ceiling scales with account balance (see
    # app.services.lot_sizing.dynamic_max_lot) instead of the old fixed
    # 0.01 "first unattended DEMO run" constant. Within that ceiling, the
    # actual lot chosen is still the largest size whose stop-loss risk
    # stays inside max_risk_percent - never a fixed size. If even the
    # broker's own minimum lot risks more than max_risk_percent, we still
    # fall back to volume_min and let the risk_percent check below reject
    # the trade, exactly like before.
    # ==================================================

    tier_max_lot = dynamic_max_lot(account_balance)

    lot_ceiling = tier_max_lot

    if volume_max > 0.0:
        lot_ceiling = min(lot_ceiling, volume_max)

    # Hard ceiling floor: never below the broker's own minimum, whatever
    # the tier table says (a tiny account can still trade at volume_min).
    lot_ceiling = max(
        lot_ceiling,
        volume_min,
    )

    risk_per_lot = (
        risk_distance
        / tick_size
        * tick_value
    )

    risk_based_volume = (
        (
            equity
            * max_risk_percent
            / 100.0
        )
        / risk_per_lot
        if risk_per_lot > 0.0
        else 0.0
    )

    volume = min(
        risk_based_volume,
        lot_ceiling,
    )

    step = (
        volume_step
        if volume_step > 0.0
        else volume_min
    )

    if step > 0.0:

        volume = math.floor(
            volume / step + 1e-9
        ) * step

    # Never below the broker's own minimum tradable size - if that still
    # risks too much, the risk_percent check right below rejects the
    # trade instead of silently trading zero or a fractional lot.
    if volume < volume_min:

        volume = volume_min

    volume = round(
        volume,
        2,
    )


    risk_amount = (
        risk_per_lot
        * volume
    )


    risk_percent = (
        risk_amount
        / equity
        * 100.0
    )


    if (
        risk_percent
        > max_risk_percent
    ):

        print(
            f"[{getattr(batch, 'symbol', '?')}] "
            f"PRECISION BLOCK | "
            f"{strategy_name} | "
            f"RISK_TOO_HIGH | "
            f"{risk_percent:.3f}%"
        )

        return None


    # ==================================================
    # 8. PERSISTABLE PRECISION EVIDENCE
    # ==================================================

    precision_snapshot = {
        "accepted": True,

        "reason": (
            precision.reason
        ),

        "entry": (
            float(
                precision.entry
            )
        ),

        "stop_loss": (
            sl
        ),

        "take_profit": (
            tp
        ),

        "risk_reward": (
            actual_rr
        ),

        "invalidation": (
            float(
                precision.invalidation
            )
            if precision.invalidation
            is not None
            else None
        ),

        "target_basis": (
            precision.target_basis
        ),

        "trap_state": (
            precision.trap_state
        ),

        "entry_quality": (
            precision.entry_quality
        ),

        "stop_distance": (
            float(
                precision.stop_distance
            )
            if precision.stop_distance
            is not None
            else None
        ),

        "target_distance": (
            float(
                precision.target_distance
            )
            if precision.target_distance
            is not None
            else None
        ),

        "safety_buffer": (
            float(
                precision.safety_buffer
            )
            if precision.safety_buffer
            is not None
            else None
        ),

        "median_candle_range": (
            float(
                precision.median_candle_range
            )
            if precision.median_candle_range
            is not None
            else None
        ),
    }


    # ==================================================
    # 9. REAL DECISION EXPLANATION
    #
    # This explanation is derived only from the
    # accepted Precision plan above.
    # No generated historical fallback.
    # ==================================================

    target_text = (
        precision.target_basis
        or "REAL_MARKET_STRUCTURE"
    ).replace(
        "_",
        " ",
    )


    invalidation_text = (
        f"{float(precision.invalidation):.8f}"
        if precision.invalidation
        is not None
        else "the validated market structure"
    )


    own_plan = not uses_precision_plan(strategy_name)

    # Says what the live trade manager will really do with these levels:
    # a hold-to-target strategy keeps them untouched until one is hit; any
    # other strategy gets break-even and profit protection on top.
    hold_plan = own_plan and holds_to_target(strategy_name)

    if hold_plan:

        own_plan_checks = (
            "Strategy produced a valid setup.",
            "A live executable market entry was available.",
            "Stop-loss and take-profit are the strategy's own backtested levels.",
            "The trade is held to that stop-loss or take-profit, as in the backtest: no break-even move and no early exit.",
            "Spread is acceptable relative to the stop.",
            "Risk/reward meets the strategy's validated minimum.",
            "Estimated risk is within the DEMO hard limit.",
        )

        own_sl_reason = (
            f"Stop-loss is the strategy's own backtested level at {invalidation_text}. "
            "It stays there until the trade closes."
        )

        own_tp_reason = (
            "Take-profit is the strategy's own backtested target. The trade "
            "runs until it reaches this target or its stop-loss."
        )

    else:

        own_plan_checks = (
            "Strategy produced a valid setup.",
            "A live executable market entry was available.",
            "Stop-loss and take-profit start at the strategy's own backtested levels.",
            "Spread is acceptable relative to the stop.",
            "Risk/reward meets the strategy's validated minimum.",
            "Estimated risk is within the DEMO hard limit.",
        )

        own_sl_reason = (
            f"Stop-loss starts at the strategy's own backtested level at {invalidation_text}. "
            "The trade manager moves it to break-even once the trade is halfway to its target."
        )

        own_tp_reason = (
            "Take-profit is the strategy's own backtested target. The trade "
            "manager can close the trade earlier to protect profit after a "
            "reversal or a pullback from its peak."
        )

    decision_explanation = (
        DecisionExplanation(
            decision_type=(
                "EXECUTED"
            ),

            reason_code=(
                "STRATEGY_PLAN_OK"
                if own_plan
                else "PRECISION_PLAN_OK"
            ),

            title=(
                "Strategy-validated trade plan accepted"
                if own_plan
                else "Precision structural trade plan accepted"
            ),

            ai_action=(
                "ENTER"
            ),

            passed_checks=(
                own_plan_checks
                if own_plan
                else (
                    "Strategy produced a valid setup.",
                    "A live executable market entry was available.",
                    "Structural invalidation was identified.",
                    "The structural stop-loss passed distance validation.",
                    "A real market target was identified.",
                    "Spread is acceptable relative to the structural stop.",
                    "Risk/reward meets the DEMO minimum.",
                    "Estimated risk is within the DEMO hard limit.",
                )
            ),

            failed_checks=(),

            waiting_for=None,

            entry_reason=(
                str(
                    analysis_data.get(
                        "setup_reason"
                    )
                    or
                    "The strategy setup remained valid at the live executable entry."
                )
            ),

            sl_reason=(
                own_sl_reason
                if own_plan
                else (
                    "Stop-loss is placed beyond structural "
                    f"invalidation at {invalidation_text} "
                    "with only the bounded precision safety "
                    "buffer. The stop was not widened to "
                    "satisfy risk or R:R."
                )
            ),

            tp_reason=(
                own_tp_reason
                if own_plan
                else (
                    "Take-profit uses the Precision Engine "
                    f"market target: {target_text}."
                )
            ),

            trap_state=(
                precision.trap_state
            ),

            entry_quality=(
                precision.entry_quality
            ),

            target_basis=(
                precision.target_basis
            ),

            structural_invalidation=(
                float(
                    precision.invalidation
                )
                if precision.invalidation
                is not None
                else None
            ),
        )
        .to_dict()
    )


    # ==================================================
    # FINAL CANDIDATE
    # ==================================================

    # Survived every gate. Still only a candidate - the ranking step and
    # the broker-side checks can drop it after this, which is why
    # `executed` stays False and is set later if an order really goes out.
    _log(
        "ACCEPTED",
        final_entry=live_entry,
        final_stop_loss=sl,
        final_take_profit=tp,
        final_risk_reward=actual_rr,
    )

    return {
        "strategy": (
            strategy_name
        ),

        "analysis": (
            analysis_data
        ),

        "direction": (
            direction
        ),

        "entry": (
            live_entry
        ),

        "stop_loss": (
            sl
        ),

        "take_profit": (
            tp
        ),

        "risk_reward": (
            actual_rr
        ),

        "volume": (
            volume
        ),

        # Same dynamic-balance-tier ceiling used to size this candidate
        # (see app.services.lot_sizing.dynamic_max_lot). Execution reuses
        # this exact value as its hard cap instead of re-deriving it from
        # a possibly-changed balance, so the trade that gets sent matches
        # the trade that was sized and risk-checked here.
        "volume_ceiling": (
            lot_ceiling
        ),

        "risk_amount": (
            risk_amount
        ),

        "risk_percent": (
            risk_percent
        ),

        "risk_limit_percent": (
            max_risk_percent
        ),

        "equity": (
            equity
        ),

        "spread_price": (
            spread_price
        ),

        "spread_points": float(
            batch.spread_points
        ),

        "primary_timeframe": (
            schedule.primary_timeframe
        ),

        "context_timeframes": list(
            schedule.context_timeframes
        ),

        "trigger_kind": (
            schedule.trigger_kind
        ),

        "zone_indicator": zone_name,

        "zone_price": zone_price,

        "zone_max_distance": (
            zone_max_distance
        ),

        "precision": (
            precision_snapshot
        ),

        "decision_explanation": (
            decision_explanation
        ),
    }


async def persist_signal_evaluations(
    *,
    batch,
    evaluations: list[dict[str, Any]],
) -> None:
    """Write signal evaluation rows. Never raises.

    scan_symbol has no session of its own, so one is opened just for
    these inserts and only when there is something to write.
    record_signal_evaluation never raises either, so a database problem
    degrades to missing analytics rather than a stalled trading cycle.
    """

    if not evaluations:
        return

    try:
        async with AsyncSessionLocal() as evaluation_db:
            for evaluation in evaluations:
                await record_signal_evaluation(
                    evaluation_db,
                    account_id=account_id_from_env(),
                    candle_time=getattr(batch, "candle_time", None),
                    **evaluation,
                )
    except Exception as error:  # noqa: BLE001 - never break the cycle
        print(f"[signal-log] session unavailable: {error}")


async def scan_symbol(
    *,
    symbol: str,
    primary_timeframe: str,
    schedules: tuple[StrategySchedule, ...],
    login: int,
    server: str,
) -> dict[str, Any] | None:

    if not schedules:

        return None

    if any(
        schedule.primary_timeframe
        != primary_timeframe
        for schedule in schedules
    ):

        raise RuntimeError(
            "Strategy schedule does not match "
            f"the {primary_timeframe} candle event."
        )

    # Bound the indicator memoization cache to this single symbol scan:
    # several strategies below may share the same primary_timeframe batch
    # and call the same indicator/period pair (e.g. atr(df, 14)). Clearing
    # here (not globally) means cached entries never outlive the candle
    # objects they were computed from.
    clear_indicator_cache()

    try:

        batch = await mt5_to_thread(
            read_multi_timeframe_candles,

            symbol=symbol,

            timeframe=(
                primary_timeframe
            ),

            primary_count=(
                PRIMARY_CANDLES
            ),

            context_count=(
                CONTEXT_CANDLES
            ),

            expected_login=(
                login
            ),

            expected_server=(
                server
            ),

            require_live_quote=True,
        )


    except MT5MultiTimeframeError as exc:

        print(
            f"[{symbol}] market read skipped: "
            f"{exc}"
        )

        return None


    missing_context = missing_context_timeframes(
        batch.context_candles,
        schedules,
    )

    if missing_context:

        print(
            f"[{symbol}] BLOCKED: "
            "required context not available: "
            + ", ".join(missing_context)
            + "."
        )

        return None


    adapter = (
        AIEngineAdapter()
    )


    candidates: list[
        dict[str, Any]
    ] = []

    risk_limits = await load_dynamic_risk_limits()

    if not risk_limits["ai_trading_enabled"]:
        print(
            f"[{symbol}] AI PAUSED | "
            f"{ai_paused_reason(risk_limits)}"
        )
        return None


    # Observation-only confidence history. Never gates a trade - it is
    # recorded on the decision so we can later check whether confidence
    # actually predicts outcomes before trusting it. A failure here must
    # not stop scanning, so it degrades to "no history" rather than
    # raising.
    try:

        async with AsyncSessionLocal() as db:

            confidence_history = (
                await load_strategy_regime_history(db)
            )

    except Exception as exc:

        print(
            f"[{symbol}] confidence history unavailable "
            f"({type(exc).__name__}); scoring with prior only."
        )

        confidence_history = {}


    for schedule in schedules:

        strategy_name = schedule.strategy_name

        try:

            strategy_kwargs: dict[str, Any] | None = None

            if strategy_name == CARRY_TRADE_STRATEGY:

                swap_read = await mt5_to_thread(
                    read_symbol_swaps,
                    symbol=batch.symbol,
                    expected_login=login,
                    expected_server=server,
                )

                strategy_kwargs, swap_skip = (
                    carry_trade_swap_decision(
                        symbol=batch.symbol,
                        swap_read=swap_read,
                    )
                )

                if swap_skip is not None:

                    print(
                        f"[{symbol}] WAIT | {strategy_name} | "
                        f"{swap_skip['reject_reason']} | "
                        f"{swap_skip['meta']}"
                    )

                    await persist_signal_evaluations(
                        batch=batch,
                        evaluations=[
                            {
                                "symbol": batch.symbol,
                                "strategy": strategy_name,
                                "timeframe": schedule.primary_timeframe,
                                "direction": "",
                                "bid": getattr(batch, "bid", None),
                                "ask": getattr(batch, "ask", None),
                                "spread_price": getattr(
                                    batch, "spread_price", None
                                ),
                                **swap_skip,
                            }
                        ],
                    )

                    continue

                print(
                    f"[{symbol}] CARRY SWAP | {strategy_name} | "
                    f"long={swap_read['swap_long']} | "
                    f"short={swap_read['swap_short']} points | "
                    f"swap_mode={swap_read.get('swap_mode')}"
                )

            analysis = (
                analyze_strategy(
                    adapter=adapter,

                    schedule=schedule,

                    batch=batch,

                    strategy_kwargs=strategy_kwargs,
                )
            )


            data = (
                analysis_to_dict(
                    analysis
                )
            )


            if not bool(data.get("signal_available", False)):

                print(
                    f"[{symbol}] WAIT | {strategy_name} | "
                    f"regime={data.get('market_regime', 'unknown')} | "
                    f"{data.get('setup_reason') or 'No valid closed-candle setup.'}"
                )

                continue


            # Attach observation-only confidence. persist_decision reads
            # these keys straight off analysis_data, so populating them
            # here is all that's needed to stop writing NULL confidence
            # columns. This CANNOT reject the candidate - if scoring
            # fails the keys simply stay unset, exactly as before.
            confidence_fields = cold_start_confidence(
                strategy_raw_score=data.get(
                    "strategy_raw_score"
                ),
                strategy=strategy_name,
                regime=str(
                    data.get(
                        "market_regime",
                        "unknown",
                    )
                ),
                history=confidence_history,
            )

            if confidence_fields is not None:

                data.update(
                    confidence_fields
                )

                print(
                    f"[{symbol}] CONFIDENCE (observed, not a gate) | "
                    f"{strategy_name} | "
                    f"final={confidence_fields['final_confidence']:.3f} | "
                    f"raw={float(data.get('strategy_raw_score') or 0.0):.3f} | "
                    f"history={confidence_fields['model_confidence']:.3f} "
                    f"({confidence_fields['history_trades']} closed trades)"
                )


            evaluation_sink: list[dict[str, Any]] = []

            candidate = (
                build_candidate(
                    batch=batch,

                    analysis_data=data,

                    schedule=schedule,

                    max_risk_percent=(
                        risk_limits[
                            "risk_per_trade_percent"
                        ]
                    ),

                    evaluation_sink=evaluation_sink,
                )
            )

            # Persist what happened to this signal - accepted or
            # rejected - before acting on it. Rejections used to be
            # printed and lost; they are the more informative half.
            #
            # scan_symbol has no session of its own, so one is opened
            # just for these inserts and only when there is something to
            # write. record_signal_evaluation never raises, so a database
            # problem degrades to missing analytics rather than a stalled
            # trading cycle.
            await persist_signal_evaluations(
                batch=batch,
                evaluations=evaluation_sink,
            )


            if candidate is None:

                continue


            candidates.append(
                candidate
            )


            print(
                f"[{symbol}] CANDIDATE | "
                f"{strategy_name} | "
                f"{candidate['direction']} | "
                f"risk={candidate['risk_percent']:.3f}% | "
                f"RR={candidate['risk_reward']:.2f} | "
                # Raw inputs behind risk_percent, logged so a mismatch
                # against the realized $ loss on close can be diagnosed
                # from this one line instead of having to reconstruct it
                # after the fact.
                f"entry={candidate['entry']:.5f} | "
                f"sl={candidate['stop_loss']:.5f} | "
                f"volume={candidate['volume']:.2f} | "
                f"risk_amount=${candidate['risk_amount']:.2f} | "
                f"equity=${candidate['equity']:.2f}"
            )


        except Exception as exc:

            print(
                f"[{symbol}] "
                f"{strategy_name} skipped: "
                f"{type(exc).__name__}: {exc}"
            )


    if not candidates:

        return None


    # ------------------------------------------------
    # IMPORTANT:
    #
    # We do NOT compare raw strategy scores across
    # different strategies.
    #
    # Raw score != calibrated AI confidence.
    #
    # Candidate choice is safety based: lowest risk
    # bucket, then highest RR within that bucket.
    # ------------------------------------------------

    candidates.sort(
        key=candidate_rank_key
    )


    if len(candidates) > 1:

        print(
            f"[{symbol}] SELECTED | "
            f"{candidates[0]['strategy']} | "
            f"risk={candidates[0]['risk_percent']:.3f}% | "
            f"RR={candidates[0]['risk_reward']:.2f} "
            f"(from {len(candidates)} candidates: "
            + ", ".join(
                f"{item['strategy']}"
                f"@{item['risk_percent']:.3f}%"
                f"/RR{item['risk_reward']:.2f}"
                for item in candidates
            )
            + ")"
        )


    return candidates[
        0
    ]


async def persist_decision(
    *,
    account_info: dict[str, Any],
    symbol: str,
    candidate: dict[str, Any],
):

    data = candidate[
        "analysis"
    ]


    async with AsyncSessionLocal() as db:

        decision = (
            await save_ai_trade_decision(
                db,

                user_id=(
                    account_info[
                        "user_id"
                    ]
                ),

                account_id=(
                    account_info[
                        "account_id"
                    ]
                ),

                symbol=symbol,

                timeframe=(
                    candidate[
                        "primary_timeframe"
                    ]
                ),

                strategy=(
                    candidate[
                        "strategy"
                    ]
                ),

                direction=(
                    candidate[
                        "direction"
                    ]
                ),

                session=data.get(
                    "session"
                ),

                market_regime=data.get(
                    "market_regime"
                ),

                strategy_raw_score=(
                    data.get(
                        "strategy_raw_score"
                    )
                ),

                model_confidence=(
                    data.get(
                        "model_confidence"
                    )
                ),

                final_confidence=(
                    data.get(
                        "final_confidence"
                    )
                ),

                confidence_type=(
                    data.get(
                        "confidence_type"
                    )
                    or
                    "DEMO_LEARNING"
                ),

                model_version=(
                    data.get(
                        "model_version"
                    )
                ),

                entry_price=(
                    candidate[
                        "entry"
                    ]
                ),

                stop_loss=(
                    candidate[
                        "stop_loss"
                    ]
                ),

                take_profit=(
                    candidate[
                        "take_profit"
                    ]
                ),

                risk_reward=(
                    candidate[
                        "risk_reward"
                    ]
                ),

                spread_price=(
                    candidate[
                        "spread_price"
                    ]
                ),

                spread_points=(
                    candidate[
                        "spread_points"
                    ]
                ),

                risk_percent=(
                    candidate[
                        "risk_percent"
                    ]
                ),

                risk_amount=(
                    candidate[
                        "risk_amount"
                    ]
                ),

                lot_size=(
                    candidate[
                        "volume"
                    ]
                ),

                feature_snapshot={
                    "primary_timeframe": (
                        candidate[
                            "primary_timeframe"
                        ]
                    ),

                    "context_timeframes_used": (
                        candidate[
                            "context_timeframes"
                        ]
                    ),

                    "trigger_kind": (
                        candidate[
                            "trigger_kind"
                        ]
                    ),

                    "zone_confirmation": {
                        "indicator": candidate.get(
                            "zone_indicator"
                        ),
                        "price": candidate.get(
                            "zone_price"
                        ),
                        "max_distance": candidate.get(
                            "zone_max_distance"
                        ),
                    },

                    "indicators": (
                        data.get(
                            "indicators"
                        )
                    ),

                    "strategy_entry_price": (
                        data.get(
                            "entry_price"
                        )
                    ),

                    "setup_reason": (
                        data.get(
                            "setup_reason"
                        )
                    ),

                    # Exact pre-trade explanation produced
                    # from the accepted Precision plan.
                    "decision_explanation": (
                        candidate.get(
                            "decision_explanation"
                        )
                    ),

                    # Durable structural evidence.
                    "precision_sl_tp": (
                        candidate.get(
                            "precision"
                        )
                    ),

                    "demo_learning_mode": True,

                    "confidence_gate": False,

                    "historical_win_rate_gate": False,
                },

                risk_snapshot={
                    "equity": (
                        candidate[
                            "equity"
                        ]
                    ),

                    "risk_percent": (
                        candidate[
                            "risk_percent"
                        ]
                    ),

                    "risk_amount": (
                        candidate[
                            "risk_amount"
                        ]
                    ),

                    "volume": (
                        candidate[
                            "volume"
                        ]
                    ),

                    "max_risk_percent": (
                        candidate[
                            "risk_limit_percent"
                        ]
                    ),

                    "max_lot": (
                        candidate.get(
                            "volume_ceiling",
                            MAX_LOT,
                        )
                    ),

                    "min_risk_reward": (
                        MIN_RISK_REWARD
                    ),
                },

                setup_reason=(
                    data.get(
                        "setup_reason"
                    )
                ),

                status="CANDIDATE",

                decision_at=(
                    utc_now()
                ),
            )
        )


        decision_id = (
            decision.id
        )


    return decision_id


async def mark_decision(
    *,
    decision_id: UUID,
    status: str,
):

    async with AsyncSessionLocal() as db:

        decision = await db.get(
            AITradeDecision,
            decision_id,
        )


        if decision is None:

            raise RuntimeError(
                "Decision disappeared "
                "from PostgreSQL."
            )


        await mark_decision_status(
            db,

            decision=decision,

            status=status,
        )


async def attach_execution(
    *,
    decision_id: UUID,
    order_ticket: int | None,
    position_ticket: int | None,
    status: str,
):

    async with AsyncSessionLocal() as db:

        decision = await db.get(
            AITradeDecision,
            decision_id,
        )


        if decision is None:

            raise RuntimeError(
                "Persisted decision not found."
            )


        await attach_mt5_trade_ticket(
            db,

            decision=decision,

            order_ticket=(
                order_ticket
            ),

            position_ticket=(
                position_ticket
            ),

            status=status,
        )

        if status == "OPEN" and position_ticket is not None:
            await create_notification(
                db,
                user_id=decision.user_id,
                type="TRADE_OPENED",
                title="Trade opened",
                message=(
                    f"{decision.direction} {decision.symbol} - "
                    f"position #{position_ticket}"
                ),
                metadata={
                    "symbol": decision.symbol,
                    "direction": decision.direction,
                    "strategy": decision.strategy,
                    "position_ticket": position_ticket,
                },
            )
            await db.commit()


def read_open_positions_state(
    *,
    expected_login: int,
    expected_server: str,
):

    if not mt5.initialize(
        path=TERMINAL_PATH
    ):

        raise RuntimeError(
            f"MT5 initialize failed: "
            f"{mt5.last_error()}"
        )


    try:

        terminal = mt5.terminal_info()
        account = mt5.account_info()


        if terminal is None:

            raise RuntimeError(
                "terminal_info unavailable."
            )


        if account is None:

            raise RuntimeError(
                "account_info unavailable."
            )


        if not terminal.connected:

            raise RuntimeError(
                "MT5 terminal disconnected."
            )


        if (
            int(account.login)
            != int(expected_login)
        ):

            raise RuntimeError(
                "MT5 login changed."
            )


        if (
            str(account.server)
            != str(expected_server)
        ):

            raise RuntimeError(
                "MT5 server changed."
            )


        if (
            int(account.trade_mode)
            != int(
                mt5.ACCOUNT_TRADE_MODE_DEMO
            )
        ):

            raise RuntimeError(
                "HARD BLOCK: account "
                "is not DEMO."
            )


        positions = mt5.positions_get()


        if positions is None:

            raise RuntimeError(
                "positions_get failed: "
                f"{mt5.last_error()}"
            )


        ai_positions = [
            position
            for position in positions
            if int(
                getattr(
                    position,
                    "magic",
                    0,
                )
            )
            == 560011
        ]


        foreign_positions = [
            position
            for position in positions
            if int(
                getattr(
                    position,
                    "magic",
                    0,
                )
            )
            != 560011
        ]


        return {
            "total": len(
                positions
            ),

            "ai_count": len(
                ai_positions
            ),

            "foreign_count": len(
                foreign_positions
            ),

            "symbols": {
                str(
                    position.symbol
                ).upper()
                for position in positions
            },
        }


    finally:

        mt5.shutdown()


# APP_LIVE_POSITION_SYNC_V1
# ==================================================
# APP LIVE POSITION SNAPSHOT
#
# MT5 is read only here.
# No order_check.
# No order_send.
#
# The AI runner remains the owner of MT5 access.
# The web app reads PostgreSQL snapshots.
# ==================================================

APP_SYNC_SECONDS = 0.5

# The web app's freshness label reads account.last_synced_at, which only
# moves when a snapshot is persisted. Persisting only on change made an
# idle but healthy runner (flat account, no open positions) look dead,
# so the sync time is also refreshed at least this often, changed or not.
APP_SNAPSHOT_HEARTBEAT_SECONDS = 60.0

# A changed (or first) snapshot is written in full. An unchanged one is
# only a heartbeat: it moves last_synced_at and nothing else - see
# persist_runtime_mt5_heartbeat for why it must not re-assert CONNECTED.
SNAPSHOT_PERSIST_FULL = "full"
SNAPSHOT_PERSIST_HEARTBEAT = "heartbeat"

# After a snapshot or heartbeat write raises (database unreachable, account
# row gone, ownership mismatch), wait this long before touching the
# database again instead of retrying - and logging - on every 0.5 s read.
APP_SNAPSHOT_FAILURE_BACKOFF_SECONDS = 10.0


def snapshot_persist_due(
    *,
    signature,
    last_signature,
    last_persisted_at: float | None,
    now: float,
    heartbeat_seconds: float = APP_SNAPSHOT_HEARTBEAT_SECONDS,
    account_connected: bool = True,
    retry_at: float | None = None,
) -> str | None:
    """Say what to write for this snapshot, if anything.

    SNAPSHOT_PERSIST_FULL on any change or the first snapshot,
    SNAPSHOT_PERSIST_HEARTBEAT when nothing changed but heartbeat_seconds
    have passed since the last write, otherwise None.

    Two cases write nothing at all:
    - before retry_at, the failure backoff after a write that raised;
    - an account last seen not CONNECTED is looked up again only once per
      heartbeat_seconds, however often its snapshot changes (an open
      position changes it on nearly every read).

    `now`, `last_persisted_at` and `retry_at` are monotonic-clock seconds.
    `last_persisted_at` is the last database attempt, written or skipped.
    """

    if retry_at is not None and now < retry_at:
        return None

    if (
        not account_connected
        and last_persisted_at is not None
        and (now - last_persisted_at) < heartbeat_seconds
    ):
        return None

    if signature != last_signature:
        return SNAPSHOT_PERSIST_FULL

    if last_persisted_at is None:
        return SNAPSHOT_PERSIST_FULL

    if (now - last_persisted_at) >= heartbeat_seconds:
        return SNAPSHOT_PERSIST_HEARTBEAT

    return None


def _runtime_optional_price(
    value,
):

    number = float(
        value or 0.0
    )

    if number == 0.0:

        return None

    return number


def read_runtime_mt5_snapshot(
    *,
    expected_login: int,
    expected_server: str,
) -> MT5AccountSnapshot:

    if not mt5.initialize(
        path=TERMINAL_PATH
    ):

        raise RuntimeError(
            "MT5 runtime snapshot initialize failed: "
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

            raise RuntimeError(
                "terminal_info unavailable."
            )


        if account is None:

            raise RuntimeError(
                "account_info unavailable."
            )


        if not bool(
            terminal.connected
        ):

            raise RuntimeError(
                "MT5 terminal disconnected."
            )


        if (
            int(account.login)
            != int(expected_login)
        ):

            raise RuntimeError(
                "HARD BLOCK: MT5 login changed."
            )


        if (
            str(account.server)
            != str(expected_server)
        ):

            raise RuntimeError(
                "HARD BLOCK: MT5 server changed."
            )


        if (
            int(account.trade_mode)
            != int(
                mt5.ACCOUNT_TRADE_MODE_DEMO
            )
        ):

            raise RuntimeError(
                "HARD BLOCK: runtime account "
                "is not DEMO."
            )


        positions = (
            mt5.positions_get()
        )

        orders = (
            mt5.orders_get()
        )


        if positions is None:

            raise RuntimeError(
                "positions_get failed: "
                f"{mt5.last_error()}"
            )


        if orders is None:

            raise RuntimeError(
                "orders_get failed: "
                f"{mt5.last_error()}"
            )


        now = utc_now()


        position_rows = []


        for position in positions:

            opened_at = (
                datetime.fromtimestamp(
                    int(
                        position.time
                    ),

                    tz=UTC,
                )
            )


            update_raw = int(
                getattr(
                    position,
                    "time_update",
                    0,
                )
                or 0
            )


            broker_updated_at = (
                datetime.fromtimestamp(
                    update_raw,

                    tz=UTC,
                )

                if update_raw > 0

                else None
            )


            position_type = int(
                position.type
            )


            if (
                position_type
                == int(
                    mt5.POSITION_TYPE_BUY
                )
            ):

                side = "BUY"

            elif (
                position_type
                == int(
                    mt5.POSITION_TYPE_SELL
                )
            ):

                side = "SELL"

            else:

                side = "UNKNOWN"


            comment = str(
                getattr(
                    position,
                    "comment",
                    "",
                )
                or ""
            ).strip()


            external_id = str(
                getattr(
                    position,
                    "external_id",
                    "",
                )
                or ""
            ).strip()


            position_rows.append(
                MT5PositionData(
                    ticket=int(
                        position.ticket
                    ),

                    identifier=(
                        int(
                            position.identifier
                        )

                        if getattr(
                            position,
                            "identifier",
                            None,
                        )
                        is not None

                        else None
                    ),

                    magic=(
                        int(
                            position.magic
                        )

                        if getattr(
                            position,
                            "magic",
                            None,
                        )
                        is not None

                        else None
                    ),

                    reason=(
                        int(
                            position.reason
                        )

                        if getattr(
                            position,
                            "reason",
                            None,
                        )
                        is not None

                        else None
                    ),

                    symbol=str(
                        position.symbol
                    ).strip(),

                    side=side,

                    volume=float(
                        position.volume
                    ),

                    entry_price=float(
                        position.price_open
                    ),

                    current_price=float(
                        position.price_current
                    ),

                    stop_loss=(
                        _runtime_optional_price(
                            position.sl
                        )
                    ),

                    take_profit=(
                        _runtime_optional_price(
                            position.tp
                        )
                    ),

                    profit=float(
                        position.profit
                    ),

                    swap=float(
                        position.swap
                    ),

                    comment=(
                        comment or None
                    ),

                    external_id=(
                        external_id or None
                    ),

                    opened_at=(
                        opened_at
                    ),

                    broker_updated_at=(
                        broker_updated_at
                    ),

                    captured_at=(
                        now
                    ),
                )
            )


        return MT5AccountSnapshot(
            connected_at=now,
            synced_at=now,

            broker_company=(
                str(
                    account.company
                ).strip()

                if account.company

                else None
            ),

            currency=(
                str(
                    account.currency
                ).strip()

                if account.currency

                else None
            ),

            leverage=int(
                account.leverage
            ),

            balance=float(
                account.balance
            ),

            equity=float(
                account.equity
            ),

            profit=float(
                account.profit
            ),

            margin=float(
                account.margin
            ),

            margin_free=float(
                account.margin_free
            ),

            margin_level=float(
                account.margin_level
            ),

            trade_allowed=bool(
                account.trade_allowed
            ),

            trade_expert=bool(
                account.trade_expert
            ),

            positions_count=len(
                positions
            ),

            orders_count=len(
                orders
            ),

            positions=tuple(
                position_rows
            ),
        )


    finally:

        mt5.shutdown()


async def persist_runtime_mt5_snapshot(
    *,
    account_info,
    snapshot,
) -> bool:
    """Write a changed MT5 snapshot, but only to a CONNECTED account.

    apply_mt5_snapshot always sets connection_status to CONNECTED and moves
    last_synced_at. With an open position the snapshot changes on nearly
    every read, so writing it to an account the user disconnected in
    Settings would undo that Disconnect within a second. Such an account is
    left untouched, exactly as persist_runtime_mt5_heartbeat leaves it: its
    status stays DISCONNECTED and its sync time does not move.

    Returns True when the snapshot was written.
    """

    async with AsyncSessionLocal() as db:

        account = await db.get(
            MT5Account,

            account_info[
                "account_id"
            ],
        )


        if account is None:

            raise RuntimeError(
                "MT5 account disappeared "
                "from PostgreSQL."
            )


        if (
            account.user_id
            != account_info[
                "user_id"
            ]
        ):

            raise RuntimeError(
                "HARD BLOCK: MT5 account "
                "ownership mismatch."
            )


        if not account_is_connected(
            account
        ):

            return False


        try:

            apply_mt5_snapshot(
                account,
                snapshot,
            )


            await sync_mt5_position_snapshots(
                db,

                account=account,

                user_id=(
                    account_info[
                        "user_id"
                    ]
                ),

                positions=(
                    snapshot.positions
                ),
            )


            await db.commit()


        except Exception:

            await db.rollback()

            raise


        return True


async def persist_runtime_mt5_heartbeat(
    *,
    account_info,
    synced_at,
) -> bool:
    """Move only account.last_synced_at, and only on a CONNECTED account.

    A heartbeat means "nothing changed, the runner is still reading MT5".
    It must not go through apply_mt5_snapshot, which always sets
    connection_status to CONNECTED: doing that every minute would undo a
    Disconnect the user clicked in Settings within 60 s, and would keep
    load_demo_account's CONNECTED startup gate permanently open. An
    account that is not CONNECTED is left untouched, so its sync time
    does not advertise a live connection the user switched off.

    Returns True when last_synced_at was written.
    """

    if synced_at is None:

        return False


    async with AsyncSessionLocal() as db:

        account = await db.get(
            MT5Account,

            account_info[
                "account_id"
            ],
        )


        if account is None:

            raise RuntimeError(
                "MT5 account disappeared "
                "from PostgreSQL."
            )


        if (
            account.user_id
            != account_info[
                "user_id"
            ]
        ):

            raise RuntimeError(
                "HARD BLOCK: MT5 account "
                "ownership mismatch."
            )


        if not account_is_connected(
            account
        ):

            return False


        try:

            account.last_synced_at = synced_at

            await db.commit()


        except Exception:

            await db.rollback()

            raise


        return True


async def app_live_snapshot_loop(
    *,
    account_info,
):

    # Signature of the last snapshot actually written in full.
    last_signature = None
    last_report_signature = None
    # Last database attempt (written, skipped as not CONNECTED, or failed).
    last_persisted_at: float | None = None
    # False once a write was skipped because the account is not CONNECTED.
    account_connected = True
    # Failure backoff: no database attempt before this monotonic time.
    persist_retry_at: float | None = None


    while True:

        try:

            snapshot = (
                await mt5_to_thread(
                    read_runtime_mt5_snapshot,

                    expected_login=(
                        account_info[
                            "login"
                        ]
                    ),

                    expected_server=(
                        account_info[
                            "server"
                        ]
                    ),
                )
            )


            signature = (
                round(float(snapshot.balance or 0.0), 2),
                round(float(snapshot.equity or 0.0), 2),
                round(float(snapshot.profit or 0.0), 2),
                round(float(snapshot.margin or 0.0), 2),
                round(float(snapshot.margin_free or 0.0), 2),
                snapshot.positions_count,
                tuple(
                    (
                        position.ticket,
                        round(position.current_price, 6),
                        round(position.profit, 2),
                        position.stop_loss,
                        position.take_profit,
                    )
                    for position in snapshot.positions
                ),
            )

            persist_kind = snapshot_persist_due(
                signature=signature,
                last_signature=last_signature,
                last_persisted_at=last_persisted_at,
                now=time.monotonic(),
                account_connected=account_connected,
                retry_at=persist_retry_at,
            )

            written = False

            try:

                if persist_kind == SNAPSHOT_PERSIST_HEARTBEAT:

                    written = (
                        await persist_runtime_mt5_heartbeat(
                            account_info=(
                                account_info
                            ),

                            synced_at=(
                                snapshot.synced_at
                            ),
                        )
                    )

                elif persist_kind == SNAPSHOT_PERSIST_FULL:

                    written = (
                        await persist_runtime_mt5_snapshot(
                            account_info=(
                                account_info
                            ),

                            snapshot=(
                                snapshot
                            ),
                        )
                    )

            except Exception:

                # Back off instead of retrying on every 0.5 s read while
                # the database (or the account row) is failing.
                last_persisted_at = time.monotonic()
                persist_retry_at = (
                    last_persisted_at
                    + APP_SNAPSHOT_FAILURE_BACKOFF_SECONDS
                )

                raise

            if persist_kind is not None:

                # Count the attempt either way, so a DISCONNECTED account
                # is looked up once a minute, not every APP_SYNC_SECONDS.
                last_persisted_at = time.monotonic()
                persist_retry_at = None

                written = bool(written)

                if written != account_connected:
                    if written:
                        print(
                            "APP LIVE SYNC RESUMED | "
                            "account is marked CONNECTED again."
                        )
                    else:
                        print(
                            "APP LIVE SYNC SKIPPED | "
                            "account is not marked CONNECTED; "
                            "status and sync time left unchanged."
                        )

                    account_connected = written

            if (
                persist_kind == SNAPSHOT_PERSIST_FULL
                and written
            ):

                last_signature = signature

                report_signature = (
                    snapshot.positions_count,
                    round(float(snapshot.equity or 0.0), 2),
                    round(float(snapshot.profit or 0.0), 2),
                )

                if report_signature != last_report_signature:
                    print(
                        "APP LIVE PUSH | "
                        f"positions={snapshot.positions_count} | "
                        f"equity={snapshot.equity:.2f} | "
                        f"pnl={snapshot.profit:.2f}"
                    )

                    last_report_signature = report_signature


        except asyncio.CancelledError:

            raise


        except Exception as exc:

            print(
                "APP LIVE SYNC WARNING:",
                type(
                    exc
                ).__name__,
                exc,
            )


        await asyncio.sleep(
            APP_SYNC_SECONDS
        )


async def recover_existing_ai_trades(
    *,
    account_info,
    active_tasks,
):

    # ------------------------------------------------
    # Recover AI positions that existed before the
    # runner restarted.
    #
    # This protects learning continuity.
    # ------------------------------------------------

    async with AsyncSessionLocal() as db:

        result = await db.execute(
            select(
                AITradeDecision
            )
            .where(
                AITradeDecision.user_id
                == account_info[
                    "user_id"
                ],

                AITradeDecision.account_id
                == account_info[
                    "account_id"
                ],

                AITradeDecision.mt5_position_ticket
                .is_not(
                    None
                ),

                AITradeDecision.status.in_(
                    (
                        "OPEN",
                        "PARTIAL",
                        "PLACED",
                    )
                ),
            )
            .order_by(
                AITradeDecision.decision_at.desc()
            )
        )


        decisions = list(
            result.scalars().all()
        )


    recovered = 0


    for decision in decisions:

        ticket = int(
            decision.mt5_position_ticket
        )

        symbol = str(
            decision.symbol
        ).upper()


        if symbol in active_tasks:

            continue


        is_open = (
            await mt5_to_thread(
                position_is_open,

                ticket=ticket,

                expected_login=(
                    account_info[
                        "login"
                    ]
                ),

                expected_server=(
                    account_info[
                        "server"
                    ]
                ),
            )
        )


        if is_open:

            task = asyncio.create_task(
                monitor_until_closed(
                    account_info=(
                        account_info
                    ),

                    decision_id=(
                        decision.id
                    ),

                    position_ticket=(
                        ticket
                    ),
                    recovered_trade=True,
                    strategy=getattr(
                        decision,
                        "strategy",
                        None,
                    ),
                )
            )


            active_tasks[
                symbol
            ] = task


            recovered += 1


            print(
                "RECOVERED OPEN AI TRADE ? | "
                f"{symbol} | "
                f"position={ticket}"
            )


            continue


        # Position may have closed while runner
        # was offline. Recover the learning sample.
        result_data = (
            await mt5_to_thread(
                read_closed_position_result,

                position_ticket=(
                    ticket
                ),
            )
        )


        if result_data is None:

            print(
                "RECOVERY PENDING | "
                f"{symbol} | "
                f"position={ticket}"
            )

            continue


        sample_id = (
            await save_learning_sample(
                account_info=(
                    account_info
                ),

                decision_id=(
                    decision.id
                ),

                position_ticket=(
                    ticket
                ),

                result_data=(
                    result_data
                ),
            )
        )


        print(
            "RECOVERED CLOSED AI TRADE ? | "
            f"{symbol} | "
            f"learning={sample_id}"
        )


    return recovered


def position_is_open(
    *,
    ticket: int,
    expected_login: int,
    expected_server: str,
) -> bool:

    if not mt5.initialize(
        path=TERMINAL_PATH
    ):

        raise RuntimeError(
            f"MT5 initialize failed: "
            f"{mt5.last_error()}"
        )


    try:

        account = (
            mt5.account_info()
        )


        if account is None:

            raise RuntimeError(
                "account_info unavailable."
            )


        if (
            int(account.login)
            != int(expected_login)
        ):

            raise RuntimeError(
                "MT5 login changed "
                "while monitoring trade."
            )


        if (
            str(account.server)
            != str(expected_server)
        ):

            raise RuntimeError(
                "MT5 server changed "
                "while monitoring trade."
            )


        positions = (
            mt5.positions_get(
                ticket=int(
                    ticket
                )
            )
        )


        if positions is None:

            raise RuntimeError(
                "positions_get failed: "
                f"{mt5.last_error()}"
            )


        return (
            len(positions)
            > 0
        )


    finally:

        mt5.shutdown()


def read_closed_position_result(
    *,
    position_ticket: int,
):

    if not mt5.initialize(
        path=TERMINAL_PATH
    ):

        raise RuntimeError(
            f"MT5 initialize failed: "
            f"{mt5.last_error()}"
        )


    try:

        deals = (
            mt5.history_deals_get(
                position=int(
                    position_ticket
                )
            )
        )


        if deals is None:

            raise RuntimeError(
                "history_deals_get failed: "
                f"{mt5.last_error()}"
            )


        if not deals:

            return None


        ordered = sorted(
            deals,

            key=lambda deal: (
                int(
                    getattr(
                        deal,
                        "time_msc",
                        0,
                    )
                )
            ),
        )

        captured_at = utc_now()


        exit_values = {
            int(
                getattr(
                    mt5,
                    "DEAL_ENTRY_OUT",
                    1,
                )
            ),

            int(
                getattr(
                    mt5,
                    "DEAL_ENTRY_INOUT",
                    2,
                )
            ),

            int(
                getattr(
                    mt5,
                    "DEAL_ENTRY_OUT_BY",
                    3,
                )
            ),
        }


        exit_deals = [
            deal
            for deal in ordered
            if int(
                deal.entry
            ) in exit_values
        ]


        if not exit_deals:

            return None


        final_exit = (
            exit_deals[
                -1
            ]
        )


        gross_profit = sum(
            float(
                getattr(
                    deal,
                    "profit",
                    0.0,
                )
            )
            for deal in ordered
        )


        commission = sum(
            float(
                getattr(
                    deal,
                    "commission",
                    0.0,
                )
            )
            for deal in ordered
        )


        swap = sum(
            float(
                getattr(
                    deal,
                    "swap",
                    0.0,
                )
            )
            for deal in ordered
        )


        fee = sum(
            float(
                getattr(
                    deal,
                    "fee",
                    0.0,
                )
            )
            for deal in ordered
        )


        net_profit = (
            gross_profit
            + commission
            + swap
            + fee
        )


        epsilon = 0.000001


        if net_profit > epsilon:

            result = "WIN"

        elif net_profit < -epsilon:

            result = "LOSS"

        else:

            result = "BE"


        return {
            "result": (
                result
            ),

            "exit_price": float(
                final_exit.price
            ),

            "gross_profit": (
                gross_profit
            ),

            "commission": (
                commission
            ),

            "swap": (
                swap
            ),

            "fee": (
                fee
            ),

            "net_profit": (
                net_profit
            ),

            "exit_reason": (
                "MT5_REASON_"
                + str(
                    int(
                        getattr(
                            final_exit,
                            "reason",
                            0,
                        )
                    )
                )
            ),

            "deal_tickets": [
                int(
                    deal.ticket
                )
                for deal in ordered
            ],

            # The learning record and the real MT5 deal ledger are separate
            # concerns. Preserve the broker's raw closed deals so the Trades
            # and Analytics endpoints show this execution immediately.
            "_mt5_deals": tuple(
                _deal_from_mt5(deal, captured_at)
                for deal in ordered
            ),

            "closed_at": (
                utc_now()
            ),
        }


    finally:

        mt5.shutdown()


async def save_learning_sample(
    *,
    account_info: dict[str, Any],
    decision_id: UUID,
    position_ticket: int,
    result_data: dict[str, Any],
):

    async with AsyncSessionLocal() as db:

        existing_result = await db.execute(
            select(
                AILearningSample
            ).where(
                AILearningSample.decision_id
                == decision_id
            )
        )


        existing = (
            existing_result.scalar_one_or_none()
        )


        if existing is not None:

            try:
                clear_trade_excursion_state(
                    decision_id=decision_id
                )
            except Exception:
                pass

            return existing.id


        decision = await db.get(
            AITradeDecision,
            decision_id,
        )


        if decision is None:

            raise RuntimeError(
                "Decision missing while "
                "saving learning sample."
            )

        account = await db.get(
            MT5Account,
            account_info["account_id"],
        )
        if account is None:
            raise RuntimeError(
                "Account missing while syncing closed MT5 deals."
            )

        await sync_mt5_deals(
            db,
            account=account,
            user_id=account_info["user_id"],
            deals=tuple(result_data.pop("_mt5_deals", ())),
        )


        # ==============================================
        # FINAL OBSERVED MAE / MFE ENRICHMENT
        #
        # The actual MT5 exit deal is included as the
        # final observation.
        #
        # We only publish MAE/MFE when at least one
        # live monitor observation existed before exit.
        # This prevents pretending that exit-only data
        # represents the whole trade path.
        # ==============================================

        result_data[
            "mae_mfe_status"
        ] = "PENDING_LIVE_OBSERVATIONS"


        try:

            persisted_tracker = (
                load_trade_excursion_state(
                    decision_id=decision_id,
                    position_ticket=position_ticket,
                )
            )


            if persisted_tracker is not None:

                before_exit = (
                    persisted_tracker.snapshot()
                )


                if (
                    before_exit.observation_count
                    >= 1
                    and result_data.get(
                        "exit_price"
                    )
                    is not None
                ):

                    final_excursion = (
                        persisted_tracker.update(
                            float(
                                result_data[
                                    "exit_price"
                                ]
                            )
                        )
                    )


                    result_data[
                        "best_price"
                    ] = final_excursion.best_price

                    result_data[
                        "worst_price"
                    ] = final_excursion.worst_price


                    # Store normalized R multiples.
                    result_data[
                        "mae"
                    ] = final_excursion.mae_r

                    result_data[
                        "mfe"
                    ] = final_excursion.mfe_r


                    result_data[
                        "observed_entry_price"
                    ] = (
                        final_excursion.entry_price
                    )

                    result_data[
                        "observed_stop_loss"
                    ] = (
                        final_excursion.stop_loss
                    )

                    result_data[
                        "observed_take_profit"
                    ] = (
                        final_excursion.take_profit
                    )


                    result_data[
                        "excursion_snapshot"
                    ] = final_excursion.to_dict()


                    result_data[
                        "mae_mfe_status"
                    ] = (
                        "OBSERVED_POLLING_PLUS_EXIT_V1"
                    )


                else:

                    result_data[
                        "mae_mfe_status"
                    ] = (
                        "INSUFFICIENT_LIVE_OBSERVATIONS"
                    )


        except Exception as exc:

            result_data[
                "mae_mfe_status"
            ] = "TRACKER_ERROR"

            result_data[
                "mae_mfe_error"
            ] = {
                "type": (
                    type(exc).__name__
                ),

                "message": str(
                    exc
                ),
            }


        # ==============================================
        # POST-TRADE DIAGNOSIS V1
        #
        # Uses only data that actually exists.
        # It does NOT fabricate a cause.
        #
        # MAE/MFE remain pending until the live excursion
        # tracker is connected in the next phase.
        # ==============================================

        feature_snapshot = (
            decision.feature_snapshot
            if isinstance(
                decision.feature_snapshot,
                dict,
            )
            else {}
        )


        decision_explanation = (
            feature_snapshot.get(
                "decision_explanation"
            )
        )


        if not isinstance(
            decision_explanation,
            dict,
        ):
            decision_explanation = {}


        entry_quality = (
            decision_explanation.get(
                "entry_quality"
            )
        )


        diagnosis = None
        diagnosis_error = None


        diagnosis_entry_price = (
            result_data.get(
                "observed_entry_price"
            )
            if result_data.get(
                "observed_entry_price"
            )
            is not None
            else decision.entry_price
        )


        diagnosis_stop_loss = (
            result_data.get(
                "observed_stop_loss"
            )
            if result_data.get(
                "observed_stop_loss"
            )
            is not None
            else decision.stop_loss
        )


        diagnosis_take_profit = (
            result_data.get(
                "observed_take_profit"
            )
            if result_data.get(
                "observed_take_profit"
            )
            is not None
            else decision.take_profit
        )


        required_values = (
            diagnosis_entry_price,
            diagnosis_stop_loss,
            diagnosis_take_profit,
            result_data.get(
                "exit_price"
            ),
        )


        if all(
            value is not None
            for value in required_values
        ):

            try:

                diagnosis = diagnose_closed_trade(
                    strategy=(
                        decision.strategy
                    ),

                    direction=(
                        decision.direction
                    ),

                    result=(
                        result_data[
                            "result"
                        ]
                    ),

                    entry=float(
                        diagnosis_entry_price
                    ),

                    stop_loss=float(
                        diagnosis_stop_loss
                    ),

                    take_profit=float(
                        diagnosis_take_profit
                    ),

                    exit_price=float(
                        result_data[
                            "exit_price"
                        ]
                    ),

                    exit_reason=(
                        result_data.get(
                            "exit_reason"
                        )
                    ),

                    # These keys are intentionally optional.
                    #
                    # When the MAE/MFE live tracker is connected,
                    # the diagnosis engine will automatically
                    # become more precise.
                    best_price=(
                        result_data.get(
                            "best_price"
                        )
                    ),

                    worst_price=(
                        result_data.get(
                            "worst_price"
                        )
                    ),

                    entry_quality=(
                        entry_quality
                    ),
                )


            except Exception as exc:

                diagnosis_error = {
                    "type": (
                        type(exc).__name__
                    ),

                    "message": str(
                        exc
                    ),
                }


        diagnosis_data = (
            diagnosis.to_dict()
            if diagnosis is not None
            else None
        )


        has_observed_excursion = (
            result_data.get(
                "mae"
            )
            is not None
            and result_data.get(
                "mfe"
            )
            is not None
        )


        diagnosis_summary = None


        if diagnosis is not None:

            summary_parts = [
                diagnosis.title
            ]


            if diagnosis.observations:

                summary_parts.extend(
                    diagnosis.observations[
                        :3
                    ]
                )


            diagnosis_summary = " ".join(
                part.strip()
                for part in summary_parts
                if part
            )


        normalized_result = str(
            result_data.get(
                "result",
                "",
            )
        ).upper()


        why_win = (
            diagnosis_summary
            if normalized_result == "WIN"
            else None
        )


        why_loss = (
            diagnosis_summary
            if normalized_result == "LOSS"
            else None
        )


        post_trade_analysis = {
            "stage": (
                "POST_TRADE_DIAGNOSIS_V1"
                if diagnosis is not None
                else "POST_TRADE_DIAGNOSIS_PENDING"
            ),

            "diagnosis": (
                diagnosis_data
            ),

            "diagnosis_error": (
                diagnosis_error
            ),

            "deal_tickets": (
                result_data.get(
                    "deal_tickets",
                    [],
                )
            ),

            # Preserve the raw broker/MT5 exit reason.
            "mt5_exit_reason": (
                result_data.get(
                    "mt5_exit_reason",
                    result_data.get(
                        "exit_reason"
                    ),
                )
            ),

            # Effective reason may be the more precise
            # AI trade-manager reason.
            "effective_exit_reason": (
                result_data.get(
                    "exit_reason"
                )
            ),

            # MAE / MFE live excursion tracking is the
            # remaining enrichment step.
            "mae_mfe_status": (
                result_data.get(
                    "mae_mfe_status",
                    "PENDING_LIVE_OBSERVATIONS",
                )
            ),

            "mae_mfe_units": (
                "R_MULTIPLE"
            ),

            "excursion": (
                result_data.get(
                    "excursion_snapshot"
                )
            ),

            "mae_mfe_enrichment_pending": (
                not has_observed_excursion
            ),

            # Holding time is now computed directly above at sample
            # creation (decision.created_at -> closed_at), so this only
            # stays pending if that computation was skipped for missing
            # data - it is no longer unconditionally true.
            "holding_time_enrichment_pending": (
                decision is None
                or decision.created_at is None
                or result_data.get("closed_at") is None
            ),

            "post_trade_enrichment_pending": (
                not has_observed_excursion
            ),

            # Full history of AI trade-manager actions taken on this
            # position while it was open (SL-to-entry moves, profit
            # protection closes, ...) - not just the final action.
            # Read-only lookup from the trade-management state file;
            # empty list if the manager never touched this ticket.
            "management_actions": (
                get_management_actions(
                    str(
                        account_info[
                            "account_id"
                        ]
                    ),
                    position_ticket,
                )
            ),
        }


        sample = AILearningSample(
            decision_id=(
                decision_id
            ),

            user_id=(
                account_info[
                    "user_id"
                ]
            ),

            account_id=(
                account_info[
                    "account_id"
                ]
            ),

            mt5_position_ticket=(
                int(
                    position_ticket
                )
            ),

            result=(
                result_data[
                    "result"
                ]
            ),

            exit_price=decimal_or_none(
                result_data[
                    "exit_price"
                ]
            ),

            gross_profit=Decimal(
                str(
                    result_data[
                        "gross_profit"
                    ]
                )
            ),

            commission=Decimal(
                str(
                    result_data[
                        "commission"
                    ]
                )
            ),

            swap=Decimal(
                str(
                    result_data[
                        "swap"
                    ]
                )
            ),

            fee=Decimal(
                str(
                    result_data[
                        "fee"
                    ]
                )
            ),

            net_profit=Decimal(
                str(
                    result_data[
                        "net_profit"
                    ]
                )
            ),

            # Holding time = decision.created_at (the AI's entry
            # decision, made immediately before order_send) to the
            # broker-confirmed close timestamp. Guarded against clock
            # skew / missing data instead of silently leaving this null
            # forever, which is what happened before.
            holding_seconds=(
                max(
                    0,
                    int(
                        (
                            result_data["closed_at"]
                            - decision.created_at
                        ).total_seconds()
                    ),
                )
                if (
                    decision is not None
                    and decision.created_at is not None
                    and result_data.get("closed_at") is not None
                )
                else None
            ),

            # Normalized observed excursion in R.
            mae=decimal_or_none(
                result_data.get(
                    "mae"
                )
            ),

            mfe=decimal_or_none(
                result_data.get(
                    "mfe"
                )
            ),

            exit_reason=(
                result_data[
                    "exit_reason"
                ]
            ),

            why_win=(
                why_win
            ),

            why_loss=(
                why_loss
            ),

            post_trade_analysis=(
                post_trade_analysis
            ),

            learning_status=(
                "COLLECTED"
            ),

            closed_at=(
                result_data[
                    "closed_at"
                ]
            ),
        )


        db.add(
            sample
        )


        decision.status = (
            "CLOSED"
        )


        await db.commit()

        await db.refresh(
            sample
        )

        await create_notification(
            db,
            user_id=decision.user_id,
            type="TRADE_CLOSED",
            title="Trade closed",
            message=(
                f"{decision.direction} {decision.symbol} closed "
                f"{normalized_result} ({float(sample.net_profit):+.2f})"
            ),
            metadata={
                "symbol": decision.symbol,
                "direction": decision.direction,
                "result": normalized_result,
                "net_profit": float(sample.net_profit),
                "exit_reason": result_data.get("exit_reason"),
            },
        )
        await db.commit()

        try:

            training_result = await maybe_train_candidate(
                db
            )

            print(
                "ML CANDIDATE CYCLE |",
                training_result.get("reason")
                or training_result.get("version_id"),
            )

        except Exception as exc:

            # A training failure must never corrupt the already-durable trade
            # result or silently promote an unvalidated model.
            print(
                "ML CANDIDATE CYCLE ERROR |",
                type(exc).__name__,
                str(exc),
            )


        # PostgreSQL now owns the durable result.
        # Remove only the temporary local tracker state.
        try:
            clear_trade_excursion_state(
                decision_id=decision_id
            )
        except Exception:
            pass


        return sample.id


async def monitor_until_closed(
    *,
    account_info: dict[str, Any],
    decision_id: UUID,
    position_ticket: int,
    recovered_trade: bool = False,
    strategy: str | None = None,
):

    print("")
    print(
        "Monitoring position:",
        position_ticket,
    )


    # ==============================================
    # OBSERVED MAE / MFE TRACKER
    #
    # Read the original decision geometry once.
    # No DB write is performed here.
    #
    # A saved local tracker is restored after a
    # runner restart when available.
    # ==============================================

    async with AsyncSessionLocal() as db:

        excursion_decision = await db.get(
            AITradeDecision,
            decision_id,
        )


    # The durable decision row is the authority on which strategy opened
    # this position; the caller's value only covers a missing row. If
    # neither is known the position gets the normal management.
    position_strategy = (
        getattr(
            excursion_decision,
            "strategy",
            None,
        )
        or strategy
    )

    hold_to_target = holds_to_target(
        position_strategy
    )


    if hold_to_target:

        print(
            "Trade management:",
            f"HOLD TO OWN SL/TP ({position_strategy}) | "
            "no break-even, no early exit",
        )

    else:

        print(
            "Trade management:",
            "50% BE | 70->60 | 80->60 | 90->70",
        )


    excursion_tracker = (
        load_trade_excursion_state(
            decision_id=decision_id,
            position_ticket=position_ticket,
        )
    )


    excursion_recovery_policy = (
        classify_excursion_recovery(
            recovered_trade=(
                recovered_trade
            ),
            tracker_restored=(
                excursion_tracker
                is not None
            ),
        )
    )

    if excursion_tracker is not None:

        print(
            "MAE/MFE tracker  : RESTORED"
        )

    elif (
        excursion_recovery_policy.mode
        == PARTIAL_RECOVERED_TRADE
    ):

        print(
            "MAE/MFE coverage : "
            "PARTIAL_RECOVERED_TRADE"
        )

        print(
            "MAE/MFE publish  : BLOCKED "
            "(partial lifetime observation)"
        )


    while True:

        # Trade-management polling.
        # Each MT5 call remains serialized through
        # the runner global MT5_ASYNC_LOCK.

        await asyncio.sleep(
            5
        )


        try:

            management = (
                await mt5_to_thread(
                    manage_demo_position,

                    account_id=str(
                        account_info[
                            "account_id"
                        ]
                    ),

                    terminal_path=(
                        TERMINAL_PATH
                    ),

                    position_ticket=(
                        position_ticket
                    ),

                    expected_login=(
                        account_info[
                            "login"
                        ]
                    ),

                    expected_server=(
                        account_info[
                            "server"
                        ]
                    ),

                    hold_to_target=(
                        hold_to_target
                    ),
                )
            )


        except Exception as exc:

            print(
                "Trade management error:",
                exc,
            )

            continue


        # ==============================================
        # OBSERVED EXECUTABLE PRICE -> MAE / MFE
        #
        # Trade manager returns:
        # BUY  -> BID
        # SELL -> ASK
        #
        # Therefore no additional MT5 call is required.
        # ==============================================

        if (
            excursion_decision is not None
            and management.current_price
            is not None
        ):

            try:

                if excursion_tracker is None:

                    required_geometry = (
                        excursion_decision.stop_loss,
                        management.entry_price,
                        management.take_profit,
                    )


                    if all(
                        value is not None
                        for value in required_geometry
                    ):

                        excursion_tracker = (
                            TradeExcursionTracker(
                                direction=(
                                    excursion_decision.direction
                                ),

                                # Actual MT5 executed/open
                                # position entry.
                                entry_price=float(
                                    management.entry_price
                                ),

                                # Original planned invalidation
                                # from the durable decision.
                                # Do NOT use a later BE-modified SL.
                                stop_loss=float(
                                    excursion_decision.stop_loss
                                ),

                                take_profit=float(
                                    management.take_profit
                                ),
                            )
                        )


                if excursion_tracker is not None:

                    excursion_snapshot = (
                        excursion_tracker.update(
                            float(
                                management.current_price
                            )
                        )
                    )


                    save_trade_excursion_state(
                        decision_id=decision_id,
                        position_ticket=position_ticket,
                        tracker=excursion_tracker,
                    )


                    if (
                        excursion_snapshot.observation_count
                        == 1
                    ):

                        print(
                            "MAE/MFE tracker  : ACTIVE"
                        )


            except Exception as exc:

                # Diagnostics must never interrupt
                # trade management.
                print(
                    "MAE/MFE tracker error:",
                    type(exc).__name__,
                    exc,
                )


        # ==============================================
        # MANAGEMENT EVENT
        # ==============================================

        if (
            management.event
            is not None
        ):

            progress_text = (
                f"{management.progress_percent:.2f}%"
                if (
                    management.progress_percent
                    is not None
                )
                else "?"
            )

            peak_text = (
                f"{management.peak_progress_percent:.2f}%"
                if (
                    management.peak_progress_percent
                    is not None
                )
                else "?"
            )


            print("")
            print(
                "TRADE MANAGEMENT EVENT |",
                f"position={position_ticket}",
                "|",
                management.event,
                "| progress=",
                progress_text,
                "| peak=",
                peak_text,
            )


        # ==============================================
        # STILL OPEN
        # ==============================================

        if (
            management.position_open
        ):

            continue


        # ==============================================
        # POSITION CLOSED
        # ==============================================

        print("")
        print(
            "Position is no longer open."
        )


        if (
            management.close_reason
            is not None
        ):

            print(
                "Manager exit reason:",
                management.close_reason,
            )


        # Give MT5 history time to publish
        # the final exit deal.

        result_data = None


        for attempt in range(
            10
        ):

            try:

                result_data = (
                    await mt5_to_thread(
                        read_closed_position_result,

                        position_ticket=(
                            position_ticket
                        ),
                    )
                )


            except Exception as exc:

                print(
                    "History read retry:",
                    attempt + 1,
                    "|",
                    exc,
                )

                result_data = None


            if (
                result_data
                is not None
            ):

                break


            await asyncio.sleep(
                3
            )


        if (
            result_data
            is None
        ):

            raise RuntimeError(
                "Position closed but exit deals "
                "were not available yet."
            )


        # ==============================================
        # EFFECTIVE EXIT REASON
        # ==============================================

        result_data[
            "mt5_exit_reason"
        ] = result_data.get(
            "exit_reason"
        )


        if (
            management.close_reason
            is not None
        ):

            result_data[
                "exit_reason"
            ] = (
                management.close_reason
            )


        # ==============================================
        # MAE / MFE RECOVERY PUBLICATION SAFETY
        # ==============================================

        if (
            not excursion_recovery_policy
            .publish_observed_excursion
        ):

            # A tracker created after recovery is only
            # a partial-life observation. Remove its
            # temporary state before save_learning_sample
            # can treat it as full observed excursion data.
            try:
                clear_trade_excursion_state(
                    decision_id=decision_id
                )
            except Exception:
                pass

        result_data = (
            apply_excursion_recovery_policy(
                result_data=result_data,
                policy=(
                    excursion_recovery_policy
                ),
            )
        )

        # ==============================================
        # LEARNING SAMPLE
        # ==============================================

        sample_id = (
            await save_learning_sample(
                account_info=(
                    account_info
                ),

                decision_id=(
                    decision_id
                ),

                position_ticket=(
                    position_ticket
                ),

                result_data=(
                    result_data
                ),
            )
        )


        print("")
        print(
            "=============================================="
        )

        print(
            " TRADE CLOSED"
        )

        print(
            "=============================================="
        )

        print(
            "Result        :",
            result_data[
                "result"
            ],
        )

        print(
            "Net P/L       :",
            result_data[
                "net_profit"
            ],
        )


        if (
            management.close_reason
            is not None
        ):

            print(
                "Exit manager  :",
                management.close_reason,
            )


        print(
            "Learning ID   :",
            sample_id,
        )

        print(
            "Learning      : COLLECTED"
        )

        print(
            "Post-analysis :",
            (
                "V1 + OBSERVED MAE/MFE SAVED"
                if (
                    result_data.get(
                        "mae"
                    )
                    is not None
                    and result_data.get(
                        "mfe"
                    )
                    is not None
                )
                else "V1 SAVED | MAE/MFE PENDING"
            ),
        )

        print(
            "=============================================="
        )

        return

async def execute_candidate(
    *,
    account_info: dict[str, Any],
    symbol: str,
    candidate: dict[str, Any],
):

    strategy_access = strategy_access_decision(
        plan=await load_current_subscription_plan(),
        strategy_name=candidate["strategy"],
        require_demo_approval=not ALLOW_RESEARCH_DEMO_STRATEGIES,
    )

    if not strategy_access.allowed:

        print(
            f"[{symbol}] STRATEGY GOVERNANCE BLOCK | "
            f"{strategy_access.reason_code} | "
            f"{strategy_access.message}"
        )

        return

    risk_limits = await load_dynamic_risk_limits()

    if not risk_limits["ai_trading_enabled"]:
        print(
            f"[{symbol}] AI PAUSED | Execution blocked: "
            f"{ai_paused_reason(risk_limits)}"
        )
        return

    # ------------------------------------------------
    # DECISION MUST BE DURABLE BEFORE EXECUTION.
    # ------------------------------------------------

    decision_id = (
        await persist_decision(
            account_info=(
                account_info
            ),

            symbol=symbol,

            candidate=(
                candidate
            ),
        )
    )

    # The market can enter a news blackout after signal selection. Recheck the
    # gate immediately before any order_check/order_send path is reachable.
    news_decision = NEWS_GUARD.evaluate(symbol=symbol)

    if not news_decision.allowed:

        await mark_decision(
            decision_id=decision_id,
            status="REJECTED",
        )

        print(
            f"[{symbol}] NEWS SAFETY BLOCK | "
            f"{news_decision.reason_code} | "
            f"{news_decision.message}"
        )

        NEWS_CALENDAR_REFRESH.report_block(symbol, news_decision)

        return


    print("")
    print(
        "DECISION SAVED ?"
    )

    print(
        "Decision ID:",
        decision_id,
    )


    # Verify it really exists in PostgreSQL.
    async with AsyncSessionLocal() as db:

        persisted = await db.get(
            AITradeDecision,
            decision_id,
        )


        if persisted is None:

            raise RuntimeError(
                "HARD BLOCK: decision was "
                "not durable in PostgreSQL."
            )


    try:

        execution = (
            await mt5_to_thread(
                send_demo_market_order,

                decision_id=(
                    decision_id
                ),

                symbol=symbol,

                direction=(
                    candidate[
                        "direction"
                    ]
                ),

                volume=(
                    candidate[
                        "volume"
                    ]
                ),

                stop_loss=(
                    candidate[
                        "stop_loss"
                    ]
                ),

                take_profit=(
                    candidate[
                        "take_profit"
                    ]
                ),

                expected_login=(
                    account_info[
                        "login"
                    ]
                ),

                expected_server=(
                    account_info[
                        "server"
                    ]
                ),

                max_open_positions=(
                    await load_dynamic_max_open_positions()
                ),

                max_volume_lots=(
                    candidate.get(
                        "volume_ceiling",
                        MAX_LOT,
                    )
                ),

                max_spread_fraction_of_stop=(
                    MAX_SPREAD_STOP_FRACTION
                ),

                # Recheck against the fresh MT5 quote
                # immediately before order_check/order_send.
                min_risk_reward=(
                    MIN_RISK_REWARD
                ),

                max_risk_percent=(
                    risk_limits[
                        "risk_per_trade_percent"
                    ]
                ),

                maximum_daily_loss_percent=(
                    risk_limits[
                        "maximum_daily_loss_percent"
                    ]
                ),

                maximum_total_open_risk_percent=(
                    MAX_TOTAL_RISK_PERCENT
                ),
            )
        )


    except Exception:

        await mark_decision(
            decision_id=(
                decision_id
            ),

            status="ERROR",
        )

        raise


    ticket_status = (
        "OPEN"
        if execution.position_ticket
        is not None
        else execution.execution_state
    )


    await attach_execution(
        decision_id=(
            decision_id
        ),

        order_ticket=(
            execution.order_ticket
        ),

        position_ticket=(
            execution.position_ticket
        ),

        status=(
            ticket_status
        ),
    )


    print("")
    print(
        "=============================================="
    )

    print(
        " DEMO TRADE ACCEPTED ?"
    )

    print(
        "=============================================="
    )

    print(
        "Symbol          :",
        execution.symbol,
    )

    print(
        "Strategy        :",
        candidate[
            "strategy"
        ],
    )

    print(
        "Direction       :",
        execution.direction,
    )

    print(
        "Volume          :",
        execution.volume,
    )

    print(
        "Executed price  :",
        execution.executed_price,
    )

    print(
        "SL              :",
        execution.stop_loss,
    )

    print(
        "TP              :",
        execution.take_profit,
    )

    print(
        "Order ticket    :",
        execution.order_ticket,
    )

    print(
        "Position ticket :",
        execution.position_ticket,
    )

    print(
        "Retcode         :",
        execution.retcode,
    )

    print(
        "Comment         :",
        execution.comment,
    )

    print(
        "=============================================="
    )


    if (
        execution.position_ticket
        is None
    ):

        print(
            "WARNING: no open position ticket "
            "was returned/found."
        )

        print(
            "Runner stops to avoid any "
            "second execution."
        )

        return


    await monitor_until_closed(
        account_info=(
            account_info
        ),

        decision_id=(
            decision_id
        ),

        position_ticket=(
            execution.position_ticket
        ),

        strategy=candidate.get(
            "strategy"
        ),
    )


async def self_test():

    # Force master execution switch OFF.
    os.environ.pop(
        "ALLOW_DEMO_ORDERS",
        None,
    )


    print("")
    print(
        "=============================================="
    )

    print(
        " FINAL RUNNER SELF TEST"
    )

    print(
        "=============================================="
    )


    account_info = (
        await load_demo_account()
    )


    print(
        "DB account      : ****"
        + str(
            account_info[
                "login"
            ]
        )[-4:]
    )

    print(
        "DB server       :",
        account_info[
            "server"
        ],
    )


    ensure_terminal_identity(
        expected_login=(
            account_info[
                "login"
            ]
        ),

        expected_server=(
            account_info[
                "server"
            ]
        ),
    )


    print(
        "MT5 identity    : PASS ?"
    )


    watcher = NewClosedCandleWatcher(
        symbols=SYMBOLS,

        timeframes=WATCH_TIMEFRAMES,

        expected_login=(
            account_info[
                "login"
            ]
        ),

        expected_server=(
            account_info[
                "server"
            ]
        ),
    )


    baseline = await mt5_to_thread(
        watcher.prime
    )


    if not watcher.primed:

        raise RuntimeError(
            "Watcher failed to prime."
        )


    events = await mt5_to_thread(
        watcher.poll
    )


    if events:

        raise RuntimeError(
            "False startup candle event."
        )


    print(
        "Cadence watcher : PASS ?"
    )

    print(
        "Baseline states :",
        len(
            baseline
        ),
    )


    # Verify every distinct live cadence without enabling execution.
    for primary_timeframe in WATCH_TIMEFRAMES:

        schedules = strategies_due_for(
            primary_timeframe
        )

        batch = await mt5_to_thread(
            read_multi_timeframe_candles,

            symbol="AUDUSD",

            timeframe=primary_timeframe,

            primary_count=(
                PRIMARY_CANDLES
            ),

            context_count=(
                CONTEXT_CANDLES
            ),

            expected_login=(
                account_info[
                    "login"
                ]
            ),

            expected_server=(
                account_info[
                    "server"
                ]
            ),

            require_live_quote=False,
        )

        missing_context = missing_context_timeframes(
            batch.context_candles,
            schedules,
        )

        if missing_context:

            raise RuntimeError(
                f"{primary_timeframe} context missing: "
                + ", ".join(missing_context)
            )

        print(
            f"{primary_timeframe} cadence     : PASS ?"
        )

        print(
            "  strategies    : "
            + ", ".join(
                schedule.strategy_name
                for schedule in schedules
            )
        )

        print(
            "  context       : "
            + ", ".join(
                sorted(
                    {
                        timeframe
                        for schedule in schedules
                        for timeframe in schedule.context_timeframes
                    }
                )
            )
        )


    adapter = (
        AIEngineAdapter()
    )


    signature = inspect.signature(
        adapter.analyze_selected_strategy
    )


    print(
        "AI adapter      : PASS ?"
    )

    print(
        "Context support :",
        (
            "YES ?"
            if (
                "context_candles"
                in signature.parameters
            )
            else "NO - compatibility mode"
        ),
    )


    # Critical master switch test.
    if (
        os.getenv(
            "ALLOW_DEMO_ORDERS"
        )
        is not None
    ):

        raise RuntimeError(
            "Self-test execution flag "
            "was not disabled."
        )


    print(
        "Decision DB     : READY ?"
    )

    print(
        "Ticket DB       : READY ?"
    )

    print(
        "Learning DB     : READY ?"
    )

    print(
        "Demo switch     : OFF ?"
    )

    print(
        "NO 70% GATE     : YES ?"
    )

    print(
        "NO 50% WR GATE  : YES ?"
    )


    print("")
    print(
        "=============================================="
    )

    print(
        " FINAL AI RUNNER SELF TEST = PASS ?"
    )

    print(
        "=============================================="
    )

    print("")
    print(
        "NO DECISION INSERTED."
    )

    print(
        "NO ORDER_CHECK."
    )

    print(
        "NO ORDER_SEND."
    )

    print(
        "NO TRADE."
    )


async def notify_account_owner(
    account_info,
    **notification,
):

    async with AsyncSessionLocal() as db:

        await create_notification(
            db,
            user_id=account_info[
                "user_id"
            ],
            **notification,
        )

        await db.commit()


async def run_live(
    *,
    max_trades: int | None = None,
):

    if (
        os.getenv(
            "ALLOW_DEMO_ORDERS",
            ""
        )
        .strip()
        .lower()
        not in {
            "1",
            "true",
            "yes",
            "on",
        }
    ):

        raise RuntimeError(
            "Runner execution disabled. "
            "ALLOW_DEMO_ORDERS must be true."
        )


    # The economic-news guard is fail-closed: every symbol scan is
    # blocked with NEWS_CALENDAR_STALE if data/news/economic_calendar.json
    # is out of date. The calendar module was designed to be refreshed
    # "at every runner start" (see economic_news_calendar_ingestion.py),
    # but nothing was actually calling that refresh - so the file just
    # aged past its valid_until and silently blocked every trade attempt
    # indefinitely, with the runner otherwise looking perfectly healthy.
    # This call is a plain, unauthenticated public-feed fetch (Forex
    # Factory's weekly calendar JSON) - no credentials, no order-related
    # side effects, purely a data refresh.
    try:

        calendar_payload, calendar_refreshed, calendar_warning = (
            refresh_or_use_valid_calendar(
                os.getenv(
                    "FOREXAI_NEWS_CALENDAR_PATH",
                    "",
                ).strip()
                or (
                    Path(__file__).resolve().parents[1]
                    / "data"
                    / "news"
                    / "economic_calendar.json"
                )
            )
        )

        print(
            "Economic calendar "
            + (
                "refreshed"
                if calendar_refreshed
                else "using valid local fallback"
            )
            + f": {len(calendar_payload['events'])} events, "
            f"valid until {calendar_payload['valid_until']}."
        )

        if calendar_warning:
            print(
                f"Economic calendar warning: {calendar_warning}."
            )

    except Exception as exc:

        raise RuntimeError(
            "Economic calendar refresh failed and no valid local "
            "fallback exists - refusing to start with a stale/missing "
            f"news calendar (fail-closed by design): {exc}"
        ) from exc


    account_info = (
        await load_demo_account()
    )

    # A calendar that goes stale mid-run raises an app notification.
    NEWS_CALENDAR_REFRESH.notifier = partial(
        notify_account_owner,
        account_info,
    )


    ensure_terminal_identity(
        expected_login=(
            account_info[
                "login"
            ]
        ),

        expected_server=(
            account_info[
                "server"
            ]
        ),
    )


    watcher = NewClosedCandleWatcher(
        symbols=SYMBOLS,

        timeframes=WATCH_TIMEFRAMES,

        expected_login=(
            account_info[
                "login"
            ]
        ),

        expected_server=(
            account_info[
                "server"
            ]
        ),
    )


    await mt5_to_thread(
        watcher.prime
    )


    print("")
    print(
        "=============================================="
    )

    print(
        " AI DEMO LEARNING RUNNER = ACTIVE"
    )

    print(
        "=============================================="
    )

    print(
        "Account       : ****"
        + str(
            account_info[
                "login"
            ]
        )[-4:]
    )

    print(
        "Server        :",
        account_info[
            "server"
        ],
    )

    print(
        "Symbols       :",
        ", ".join(
            SYMBOLS
        ),
    )

    print(
        "Triggers      : "
        + ", ".join(
            f"NEW CLOSED {timeframe}"
            for timeframe in WATCH_TIMEFRAMES
        )
    )

    print(
        "Cadence map   : "
        + " | ".join(
            f"{schedule.strategy_name}="
            f"{schedule.primary_timeframe}/"
            f"{'+'.join(schedule.context_timeframes)}"
            for schedule in STRATEGY_SCHEDULES.values()
        )
    )

    print(
        "Max lot       :",
        "DYNAMIC BY BALANCE "
        "(<$200=0.01, $200-1999=0.01, "
        "$2000-3999=0.02, $4000-5999=0.03, "
        "$6000-7999+=0.05)",
    )

    print(
        "Max risk      :",
        "TRADER CHOICE (0.25%-1.00%)"
    )

    print(
        "Minimum R:R   :",
        MIN_RISK_REWARD,
    )

    print(
        "70% gate      : OFF "
        "(confidence is RECORDED for analysis, never blocks a trade)"
    )

    print(
        "50% WR gate   : OFF"
    )

    print(
        "Max positions  :",
        "TRADER CHOICE (1-10)",
    )

    print(
        "Max 1 / symbol : YES"
    )

    print(
        "Max total risk :",
        f"{MAX_TOTAL_RISK_PERCENT}%"
    )

    print(
        "Learning save : YES"
    )

    print(
        "News calendar :",
        NEWS_CALENDAR_REFRESH.describe(),
    )

    print(
        "=============================================="
    )

    print("")
    print(
        "Waiting for scheduled closed candles..."
    )


    last_heartbeat = time.monotonic()

    started_pipelines = 0


    # One monitor task per symbol.
    #
    # A task remains active from:
    # decision -> execution -> close -> learning save.
    active_tasks: dict[
        str,
        asyncio.Task,
    ] = {}


    # ----------------------------------------------
    # Recover currently-open AI positions first.
    # This makes runner restart safe for learning.
    # ----------------------------------------------

    recovered_count = (
        await recover_existing_ai_trades(
            account_info=(
                account_info
            ),

            active_tasks=(
                active_tasks
            ),
        )
    )


    print(
        "Recovered trades :",
        recovered_count,
    )


    # ----------------------------------------------
    # Keep PostgreSQL position/account snapshots
    # fresh for the web/mobile app.
    # ----------------------------------------------

    _app_sync_task = (
        asyncio.create_task(
            app_live_snapshot_loop(
                account_info=(
                    account_info
                ),
            )
        )
    )


    print(
        "App live sync    : CHANGE-DRIVEN STREAM"
    )


    # Liveness file for runner_supervisor.py / check_runner_heartbeat.py:
    # rewritten once per loop, so a dead or hung loop goes stale.
    heartbeat = RunnerHeartbeat()


    while True:

        heartbeat.beat()


        # Fetch the next economic calendar before this one expires.
        # Never raises; NEWS_GUARD stays fail-closed either way.
        await NEWS_CALENDAR_REFRESH.tick()


        # ------------------------------------------
        # Clean completed trade-monitor tasks.
        # ------------------------------------------

        for (
            active_symbol,
            task,
        ) in list(
            active_tasks.items()
        ):

            if not task.done():

                continue


            try:

                task.result()

            except Exception as exc:

                print(
                    f"[{active_symbol}] "
                    "trade pipeline finished "
                    "with error:",
                    type(exc).__name__,
                    exc,
                )

                heartbeat.record_error(
                    f"[{active_symbol}] trade pipeline: "
                    f"{type(exc).__name__}: {exc}"
                )


            del active_tasks[
                active_symbol
            ]

        if (
            max_trades is not None
            and started_pipelines >= max_trades
            and not active_tasks
        ):

            print(
                "Requested DEMO trade limit reached. "
                "Runner is stopping."
            )

            return

        try:

            events = await mt5_to_thread(
                watcher.poll
            )


        except Exception as exc:

            print(
                "Watcher error:",
                exc,
            )

            heartbeat.record_error(
                f"Watcher error: {exc}"
            )

            await asyncio.sleep(
                POLL_SECONDS
            )

            continue


        scheduled_events = [
            event
            for event in events
            if strategies_due_for(
                event.timeframe
            )
        ]


        if not scheduled_events:

            now_monotonic = (
                time.monotonic()
            )


            if (
                now_monotonic
                - last_heartbeat
                >= HEARTBEAT_SECONDS
            ):

                print(
                    utc_now().isoformat(),
                    "| AI WATCHING...",
                )

                last_heartbeat = (
                    now_monotonic
                )


            await asyncio.sleep(
                POLL_SECONDS
            )

            continue


        print("")
        print(
            "=============================================="
        )

        print(
            " NEW SCHEDULED CANDLE DETECTED: "
            + ", ".join(
                sorted(
                    {
                        event.timeframe.upper()
                        for event in scheduled_events
                    }
                )
            )
        )

        print(
            "=============================================="
        )


        position_state = (
            await mt5_to_thread(
                read_open_positions_state,

                expected_login=(
                    account_info[
                        "login"
                    ]
                ),

                expected_server=(
                    account_info[
                        "server"
                    ]
                ),
            )
        )


        if (
            position_state[
                "foreign_count"
            ]
            > 0
        ):

            print(
                "SAFETY BLOCK: "
                "manual/non-AI position detected."
            )

            print(
                "AI will not open another trade."
            )

            await asyncio.sleep(
                POLL_SECONDS
            )

            continue


        effective_active = max(
            int(
                position_state[
                    "total"
                ]
            ),

            len(
                active_tasks
            ),
        )


        # Refresh the trader's PostgreSQL
        # limit immediately before calculating
        # how many NEW trades may be opened.
        max_open_positions = (
            await load_dynamic_max_open_positions()
        )

        available_slots = max(
            0,

            max_open_positions
            - effective_active,
        )

        if max_trades is not None:

            available_slots = min(
                available_slots,
                max_trades - started_pipelines,
            )


        print(
            "Open AI positions :",
            position_state[
                "ai_count"
            ],
        )

        print(
            "Active pipelines   :",
            len(
                active_tasks
            ),
        )

        print(
            "Available slots    :",
            available_slots,
        )


        if available_slots <= 0:

            print(
                "TRADER MAX OPEN POSITIONS REACHED."
            )

            print(
                "AI continues monitoring."
            )

            await asyncio.sleep(
                POLL_SECONDS
            )

            continue


        open_symbols = set(
            position_state[
                "symbols"
            ]
        )


        all_candidates: list[
            tuple[
                str,
                dict[str, Any],
            ]
        ] = []


        for event in scheduled_events:

            symbol = (
                event.symbol
                .upper()
            )

            primary_timeframe = (
                event.timeframe.upper()
            )

            schedules = strategies_due_for(
                primary_timeframe,
                symbol=symbol,
            )

            governed_schedules: list[StrategySchedule] = []

            for schedule in schedules:

                access = strategy_access_decision(
                    plan=account_info["plan"],
                    strategy_name=schedule.strategy_name,
                    require_demo_approval=not ALLOW_RESEARCH_DEMO_STRATEGIES,
                )

                if access.allowed:

                    governed_schedules.append(schedule)

                else:

                    print(
                        f"[{symbol}] strategy skipped - "
                        f"{access.reason_code} | {access.message}"
                    )

            schedules = tuple(governed_schedules)

            if not schedules:

                continue

            news_decision = NEWS_GUARD.evaluate(
                symbol=symbol
            )

            if not news_decision.allowed:

                print(
                    f"[{symbol}] skipped - NEWS SAFETY BLOCK | "
                    f"{news_decision.reason_code} | "
                    f"{news_decision.message}"
                )

                NEWS_CALENDAR_REFRESH.report_block(symbol, news_decision)

                continue


            if (
                symbol in open_symbols
                or symbol in active_tasks
            ):

                print(
                    f"[{symbol}] skipped - "
                    "position/pipeline already active."
                )

                continue


            print(
                f"Scanning {symbol} "
                f"{primary_timeframe} | "
                + ", ".join(
                    schedule.strategy_name
                    for schedule in schedules
                )
            )


            candidate = (
                await scan_symbol(
                    symbol=symbol,

                    primary_timeframe=(
                        primary_timeframe
                    ),

                    schedules=schedules,

                    login=(
                        account_info[
                            "login"
                        ]
                    ),

                    server=(
                        account_info[
                            "server"
                        ]
                    ),
                )
            )


            if candidate is not None:

                all_candidates.append(
                    (
                        symbol,
                        candidate,
                    )
                )


        if not all_candidates:

            print(
                "No valid learning setup."
            )

            print(
                "AI continues waiting."
            )

            await asyncio.sleep(
                POLL_SECONDS
            )

            continue


        # Across symbols:
        # safety first (same bucketed ranking used within a symbol, so
        # reward actually breaks ties instead of float noise).
        all_candidates.sort(
            key=lambda item: candidate_rank_key(
                item[1]
            )
        )


        # M15 and H1 may close at the same instant. Keep only the safest
        # candidate per symbol so two pipelines can never race to open the
        # same market in one polling cycle.
        unique_candidates: list[
            tuple[
                str,
                dict[str, Any],
            ]
        ] = []

        seen_symbols: set[str] = set()

        for symbol, candidate in all_candidates:

            if symbol in seen_symbols:

                continue

            seen_symbols.add(symbol)
            unique_candidates.append(
                (symbol, candidate)
            )


        # ------------------------------------------
        # OPEN UP TO AVAILABLE SLOTS
        #
        # Orders are serialized through MT5_ASYNC_LOCK,
        # but resulting positions may remain open
        # concurrently.
        # ------------------------------------------

        selected_candidates = (
            unique_candidates[
                :available_slots
            ]
        )


        print("")
        print(
            "Selected setups this cycle:",
            len(
                selected_candidates
            ),
        )


        for (
            symbol,
            candidate,
        ) in selected_candidates:


            if symbol in active_tasks:

                continue


            print("")
            print(
                "QUEUED LEARNING SETUP:"
            )

            print(
                "Symbol     :",
                symbol,
            )

            print(
                "Strategy   :",
                candidate[
                    "strategy"
                ],
            )

            print(
                "Direction  :",
                candidate[
                    "direction"
                ],
            )

            print(
                "Risk       :",
                f"{candidate['risk_percent']:.3f}%"
            )

            print(
                "R:R        :",
                f"{candidate['risk_reward']:.2f}"
            )


            task = asyncio.create_task(
                execute_candidate(
                    account_info=(
                        account_info
                    ),

                    symbol=symbol,

                    candidate=(
                        candidate
                    ),
                )
            )


            active_tasks[
                symbol
            ] = task

            started_pipelines += 1


        print("")
        print(
            "Active trade pipelines:",
            len(
                active_tasks
            ),
            "/",
            max_open_positions,
        )

        print(
            "AI continues watching for "
            "future scheduled closes."
        )


        await asyncio.sleep(
            POLL_SECONDS
        )



async def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--self-test",
        action="store_true",
    )

    parser.add_argument(
        "--max-trades",
        type=int,
        default=None,
        help=(
            "Stop after starting and monitoring this many "
            "DEMO trade pipelines."
        ),
    )

    args = parser.parse_args()


    if args.self_test:

        await self_test()

    else:

        if args.max_trades is not None and args.max_trades < 1:

            parser.error(
                "--max-trades must be at least 1."
            )

        with WindowsNamedMutex(
            RUNNER_MUTEX_NAME
        ):

            await run_live(
                max_trades=args.max_trades,
            )


if __name__ == "__main__":

    asyncio.run(
        main()
    )
