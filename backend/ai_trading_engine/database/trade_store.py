"""SQLite reference store for trade learning and model governance.

For the user's FastAPI/PostgreSQL backend use `SQLAlchemyTradeStore`, which
implements the same public methods. This SQLite implementation remains useful
for local tests and isolated research runs.
"""
from __future__ import annotations
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    user_id TEXT,
    account_id TEXT,
    model_version TEXT,
    strategy_version TEXT,
    run_id TEXT,
    timeframe TEXT,
    broker_server TEXT,
    symbol TEXT NOT NULL,
    strategy TEXT NOT NULL,
    direction TEXT NOT NULL,
    entry_time TEXT NOT NULL,
    exit_time TEXT,
    entry_price REAL NOT NULL,
    stop_loss REAL NOT NULL,
    take_profit REAL NOT NULL,
    exit_price REAL,
    lots REAL,
    pnl REAL,
    risk_reward REAL,
    ai_confidence REAL,
    exit_reason TEXT,
    setup_reason TEXT,
    market_regime TEXT,
    trend_direction TEXT,
    adx REAL,
    atr REAL,
    atr_percentile REAL,
    session TEXT,
    day_of_week TEXT,
    hour_of_day INTEGER,
    spread REAL,
    indicators_json TEXT,
    market_structure_json TEXT,
    outcome_label TEXT,
    post_trade_analysis_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trades_strategy ON trades(strategy);
CREATE INDEX IF NOT EXISTS idx_trades_symbol ON trades(symbol);
CREATE INDEX IF NOT EXISTS idx_trades_regime ON trades(market_regime);
CREATE INDEX IF NOT EXISTS idx_trades_source ON trades(source);
CREATE INDEX IF NOT EXISTS idx_trades_model_version ON trades(model_version);
CREATE INDEX IF NOT EXISTS idx_trades_user_account ON trades(user_id, account_id);

CREATE TABLE IF NOT EXISTS model_versions (
    version_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    trained_on_n_trades INTEGER,
    validation_report_json TEXT,
    feature_schema_version TEXT,
    artifact_path TEXT,
    status TEXT DEFAULT 'candidate',
    promoted INTEGER DEFAULT 0,
    promoted_at TEXT,
    notes TEXT
);
"""


@dataclass
class TradeRecord:
    source: str
    symbol: str
    strategy: str
    direction: str
    entry_time: str
    entry_price: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    ai_confidence: float
    setup_reason: str
    market_regime: str
    trend_direction: str
    adx: float
    atr: float
    atr_percentile: float
    session: str
    day_of_week: str
    hour_of_day: int
    spread: float
    indicators: dict = field(default_factory=dict)
    market_structure: dict = field(default_factory=dict)
    user_id: Optional[str] = None
    account_id: Optional[str] = None
    model_version: Optional[str] = None
    strategy_version: Optional[str] = None
    run_id: Optional[str] = None
    timeframe: Optional[str] = None
    broker_server: Optional[str] = None
    exit_time: Optional[str] = None
    exit_price: Optional[float] = None
    lots: Optional[float] = None
    pnl: Optional[float] = None
    exit_reason: Optional[str] = None
    outcome_label: Optional[str] = None
    post_trade_analysis: Optional[dict] = None


class TradeStore:
    def __init__(self, db_path: str = "trading_engine.db"):
        self.db_path = db_path
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.executescript(SCHEMA)
            self._migrate_legacy_schema(conn)
            conn.commit()

    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _migrate_legacy_schema(conn: sqlite3.Connection):
        # Allows users of v0.1 to point the upgrade at the old DB without
        # manually deleting learning history.
        trade_cols = {r[1] for r in conn.execute("PRAGMA table_info(trades)").fetchall()}
        additions = {
            "user_id": "TEXT", "account_id": "TEXT", "strategy_version": "TEXT",
            "run_id": "TEXT", "timeframe": "TEXT", "broker_server": "TEXT",
        }
        for col, typ in additions.items():
            if col not in trade_cols:
                conn.execute(f"ALTER TABLE trades ADD COLUMN {col} {typ}")

        model_cols = {r[1] for r in conn.execute("PRAGMA table_info(model_versions)").fetchall()}
        model_additions = {
            "feature_schema_version": "TEXT", "artifact_path": "TEXT",
            "status": "TEXT DEFAULT 'candidate'",
        }
        for col, typ in model_additions.items():
            if col not in model_cols:
                conn.execute(f"ALTER TABLE model_versions ADD COLUMN {col} {typ}")

    def insert_trade(self, record: TradeRecord) -> int:
        fields = [
            "source", "user_id", "account_id", "model_version", "strategy_version", "run_id",
            "timeframe", "broker_server", "symbol", "strategy", "direction", "entry_time", "exit_time",
            "entry_price", "stop_loss", "take_profit", "exit_price", "lots", "pnl", "risk_reward",
            "ai_confidence", "exit_reason", "setup_reason", "market_regime", "trend_direction", "adx",
            "atr", "atr_percentile", "session", "day_of_week", "hour_of_day", "spread",
            "indicators_json", "market_structure_json", "outcome_label", "post_trade_analysis_json", "created_at",
        ]
        values = [
            record.source, record.user_id, record.account_id, record.model_version, record.strategy_version,
            record.run_id, record.timeframe, record.broker_server, record.symbol, record.strategy,
            record.direction, record.entry_time, record.exit_time, record.entry_price, record.stop_loss,
            record.take_profit, record.exit_price, record.lots, record.pnl, record.risk_reward,
            record.ai_confidence, record.exit_reason, record.setup_reason, record.market_regime,
            record.trend_direction, record.adx, record.atr, record.atr_percentile, record.session,
            record.day_of_week, record.hour_of_day, record.spread, json.dumps(record.indicators),
            json.dumps(record.market_structure), record.outcome_label,
            json.dumps(record.post_trade_analysis) if record.post_trade_analysis else None, _utcnow(),
        ]
        with closing(self._connect()) as conn:
            q = f"INSERT INTO trades ({','.join(fields)}) VALUES ({','.join(['?'] * len(fields))})"
            cur = conn.execute(q, values)
            conn.commit()
            return int(cur.lastrowid)

    def update_post_trade_analysis(self, trade_id: int, analysis: dict, outcome_label: str):
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE trades SET post_trade_analysis_json=?, outcome_label=? WHERE trade_id=?",
                (json.dumps(analysis), outcome_label, trade_id),
            )
            conn.commit()

    def close_trade(self, trade_id: int, exit_time: str, exit_price: float, pnl: float, exit_reason: str):
        outcome = "win" if pnl > 0 else ("loss" if pnl < 0 else "breakeven")
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE trades SET exit_time=?, exit_price=?, pnl=?, exit_reason=?, outcome_label=? WHERE trade_id=?",
                (exit_time, exit_price, pnl, exit_reason, outcome, trade_id),
            )
            conn.commit()

    def fetch_trades_df(
        self,
        source: Optional[str] = None,
        strategy: Optional[str] = None,
        since: Optional[str] = None,
        model_version: Optional[str] = None,
        user_id: Optional[str] = None,
        account_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ):
        import pandas as pd
        query = "SELECT * FROM trades WHERE 1=1"
        params: list = []
        for column, value, op in [
            ("source", source, "="), ("strategy", strategy, "="), ("entry_time", since, ">="),
            ("model_version", model_version, "="), ("user_id", user_id, "="),
            ("account_id", account_id, "="), ("run_id", run_id, "="),
        ]:
            if value is not None:
                query += f" AND {column} {op} ?"
                params.append(value)
        query += " ORDER BY entry_time ASC, trade_id ASC"
        with closing(self._connect()) as conn:
            return pd.read_sql_query(query, conn, params=params)

    def register_model_version(
        self,
        version_id: str,
        trained_on_n_trades: int,
        validation_report: dict,
        notes: str = "",
        feature_schema_version: str | None = None,
        artifact_path: str | None = None,
        status: str = "candidate",
    ):
        with closing(self._connect()) as conn:
            existing = conn.execute(
                "SELECT created_at, promoted, promoted_at FROM model_versions WHERE version_id=?", (version_id,)
            ).fetchone()
            created_at = existing["created_at"] if existing else _utcnow()
            promoted = existing["promoted"] if existing else 0
            promoted_at = existing["promoted_at"] if existing else None
            conn.execute(
                """INSERT OR REPLACE INTO model_versions
                (version_id, created_at, trained_on_n_trades, validation_report_json,
                 feature_schema_version, artifact_path, status, promoted, promoted_at, notes)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    version_id, created_at, trained_on_n_trades, json.dumps(validation_report),
                    feature_schema_version, artifact_path, status, promoted, promoted_at, notes,
                ),
            )
            conn.commit()

    def promote_model_version(self, version_id: str):
        with closing(self._connect()) as conn:
            conn.execute("UPDATE model_versions SET promoted=0 WHERE promoted=1")
            conn.execute("UPDATE model_versions SET status='retired' WHERE status='production' AND version_id<>?", (version_id,))
            conn.execute(
                "UPDATE model_versions SET promoted=1, status='production', promoted_at=? WHERE version_id=?",
                (_utcnow(), version_id),
            )
            conn.commit()

    def reject_model_version(self, version_id: str, notes: str = ""):
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE model_versions SET status='rejected', promoted=0, notes=? WHERE version_id=?",
                (notes, version_id),
            )
            conn.commit()

    def get_live_model_version(self) -> Optional[str]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT version_id FROM model_versions WHERE promoted=1 LIMIT 1").fetchone()
            return row["version_id"] if row else None

    def get_model_version_info(self, version_id: str) -> Optional[dict]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM model_versions WHERE version_id=?", (version_id,)).fetchone()
            return dict(row) if row else None

    def get_latest_model_version_info(self) -> Optional[dict]:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM model_versions ORDER BY created_at DESC LIMIT 1").fetchone()
            return dict(row) if row else None
