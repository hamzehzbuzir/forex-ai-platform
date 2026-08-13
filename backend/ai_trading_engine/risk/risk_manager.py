"""Hard risk-management gate. AI confidence can never bypass these limits."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
import math

from ai_trading_engine.strategies.base import Signal


@dataclass(frozen=True)
class SymbolSpec:
    """Broker/MT5 symbol properties used for exact position sizing.

    `tick_value_per_lot` is the account-currency value of one `tick_size`
    price move for one lot. Populate these values from MT5 symbol_info().
    """
    tick_size: float
    tick_value_per_lot: float
    contract_size: float = 100_000.0
    volume_min: float = 0.01
    volume_max: float = 100.0
    volume_step: float = 0.01


@dataclass
class RiskConfig:
    account_balance: float
    risk_per_trade_pct: float = 0.75
    max_risk_per_trade_pct: float = 1.5
    max_daily_loss_pct: float = 3.0
    max_weekly_loss_pct: float = 6.0
    max_open_positions: int = 5
    max_positions_per_symbol: int = 1
    max_correlated_exposure_pct: float = 4.0
    max_spread_pct_of_stop: float = 0.15
    min_risk_reward: float = 1.3
    correlated_groups: tuple[tuple[str, ...], ...] = (
        ("EURUSD", "GBPUSD", "EURGBP"),
        ("USDJPY", "EURJPY", "GBPJPY"),
        ("AUDUSD", "NZDUSD", "AUDNZD"),
    )


@dataclass
class AccountState:
    equity: float
    daily_pnl_pct: float = 0.0
    weekly_pnl_pct: float = 0.0
    open_positions: list[dict] = field(default_factory=list)
    last_reset_day: date = field(default_factory=date.today)


@dataclass
class RiskDecision:
    approved: bool
    reason: str
    position_size_units: float = 0.0
    position_size_lots: float = 0.0
    risk_amount: float = 0.0
    risk_pct: float = 0.0


class RiskManager:
    def __init__(self, config: RiskConfig):
        self.config = config

    def _symbol_group(self, symbol: str) -> tuple[str, ...] | None:
        normalized = symbol.upper()
        for group in self.config.correlated_groups:
            if normalized in group:
                return group
        return None

    @staticmethod
    def _floor_to_step(value: float, step: float) -> float:
        """Round `value` DOWN to a whole multiple of `step`.

        The rounding here only exists to clear binary float noise (0.1 * 3 ==
        0.30000000000000004). It must never lift the result to the next step:
        deriving the precision from log10(step) rounded 1.5 up to 2.0 for a
        0.5 step, overshooting the risk budget and emitting a volume that is
        not a legal multiple of the broker's step.
        """
        if step <= 0:
            return value
        steps = math.floor((value + 1e-12) / step)
        return round(steps * step, 8)

    def evaluate(
        self,
        signal: Signal,
        symbol: str,
        account: AccountState,
        ai_confidence: float,
        current_spread: float,
        pip_value_per_unit: float | None = None,
        symbol_spec: SymbolSpec | None = None,
    ) -> RiskDecision:
        cfg = self.config

        if account.equity <= 0:
            return RiskDecision(False, "Account equity must be positive")
        if account.daily_pnl_pct <= -abs(cfg.max_daily_loss_pct):
            return RiskDecision(False, "Daily loss limit reached — trading halted for today")
        if account.weekly_pnl_pct <= -abs(cfg.max_weekly_loss_pct):
            return RiskDecision(False, "Weekly loss limit reached — trading halted for the week")
        if len(account.open_positions) >= cfg.max_open_positions:
            return RiskDecision(False, "Max concurrent open positions reached")

        same_symbol_count = sum(1 for p in account.open_positions if p.get("symbol", "").upper() == symbol.upper())
        if same_symbol_count >= cfg.max_positions_per_symbol:
            return RiskDecision(False, f"Max positions already open for {symbol}")
        if signal.risk_reward < cfg.min_risk_reward:
            return RiskDecision(False, f"Risk/reward {signal.risk_reward} below minimum {cfg.min_risk_reward}")

        stop_distance = abs(signal.entry_price - signal.stop_loss)
        if stop_distance <= 0:
            return RiskDecision(False, "Invalid stop-loss distance")
        if current_spread > 0 and (current_spread / stop_distance) > cfg.max_spread_pct_of_stop:
            return RiskDecision(False, "Spread too wide relative to stop distance")

        confidence = min(max(float(ai_confidence), 0.0), 1.0)
        # Keep a conservative floor for sizing only after the 70% decision gate.
        risk_pct = min(cfg.risk_per_trade_pct * max(0.3, confidence), cfg.max_risk_per_trade_pct)

        group = self._symbol_group(symbol)
        if group:
            existing_group_risk = sum(
                float(p.get("risk_pct", 0.0))
                for p in account.open_positions
                if p.get("symbol", "").upper() in group
            )
            if existing_group_risk + risk_pct > cfg.max_correlated_exposure_pct:
                return RiskDecision(False, "Correlated-pair exposure limit reached")

        risk_amount = account.equity * (risk_pct / 100.0)

        if symbol_spec is not None:
            if symbol_spec.tick_size <= 0 or symbol_spec.tick_value_per_lot <= 0:
                return RiskDecision(False, "Invalid SymbolSpec tick size/value")
            ticks_to_stop = stop_distance / symbol_spec.tick_size
            risk_per_lot = ticks_to_stop * symbol_spec.tick_value_per_lot
            if risk_per_lot <= 0:
                return RiskDecision(False, "Invalid risk-per-lot calculation")
            lots = self._floor_to_step(risk_amount / risk_per_lot, symbol_spec.volume_step)
            if lots < symbol_spec.volume_min:
                return RiskDecision(False, "Calculated lot size is below broker minimum")
            lots = min(lots, symbol_spec.volume_max)
            units = lots * symbol_spec.contract_size
            return RiskDecision(True, "Approved", units, lots, risk_amount, risk_pct)

        # Legacy adapter path. Prefer SymbolSpec for MT5/production, especially
        # for JPY pairs, metals and CFDs where pip assumptions differ.
        if pip_value_per_unit is None or pip_value_per_unit <= 0:
            return RiskDecision(False, "SymbolSpec or a positive pip_value_per_unit is required")
        denom = stop_distance * pip_value_per_unit
        units = math.floor(risk_amount / denom) if denom > 0 else 0
        if units <= 0:
            return RiskDecision(False, "Computed position size rounds to zero")
        return RiskDecision(True, "Approved", float(units), 0.0, risk_amount, risk_pct)
