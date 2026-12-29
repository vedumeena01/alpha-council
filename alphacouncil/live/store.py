"""SQLite checkpoint and journals for real-market paper trading."""

from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from alphacouncil.data.provider import DailyCandle
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import DailyEquity, LiveState, OrderResult, Trade

SCHEMA_VERSION = 1
# Operator facts that may be corrected without moving the account.
_EDITABLE = {"calendar", "corporate_actions"}


def _fingerprint(config: LivePaperConfig) -> str:
    account = config.model_dump(mode="json", exclude=_EDITABLE)
    return sha256(json.dumps(account, sort_keys=True, allow_nan=False).encode()).hexdigest()


def stop_file(path: Path) -> Path:
    """The operator's stop sign. While this file exists, the engine takes no new entry."""
    path = path.resolve()
    return path.with_name(path.name + ".stop")


def open_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)


class LiveStore:
    def __init__(self, path: Path, config: LivePaperConfig):
        path = path.resolve()
        self.name = path.name
        self._stop_file = stop_file(path)
        self._lock = sqlite3.connect(path.with_name(path.name + ".writer.sqlite3"), timeout=0)
        try:
            self._lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.Error as exc:
            self._lock.close()
            raise ValueError("Paper account writer lock unavailable") from exc

        try:
            self.db = sqlite3.connect(path, timeout=5)
            try:
                self._initialize(config)
            except BaseException:
                self.db.close()
                raise
        except BaseException:
            self._lock.close()
            raise

    def _initialize(self, config: LivePaperConfig) -> None:
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='checkpoint'").fetchone():
            raise ValueError("Use a separate database for real-market paper trading")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS live_checkpoint (
                id INTEGER PRIMARY KEY CHECK (id=1), schema_version INTEGER NOT NULL,
                fingerprint TEXT NOT NULL, revision INTEGER NOT NULL,
                config TEXT NOT NULL, state TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS live_orders (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS live_trades (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS live_candles (
                symbol TEXT NOT NULL, session TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (symbol, session)
            );
            CREATE TABLE IF NOT EXISTS live_equity (
                session TEXT PRIMARY KEY, low REAL NOT NULL, payload TEXT NOT NULL
            );
        """)
        capital = round(config.initial_capital, 2)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO live_checkpoint VALUES (1, ?, ?, 0, ?, ?)", (
                SCHEMA_VERSION, _fingerprint(config), config.model_dump_json(exclude=_EDITABLE),
                LiveState(cash=capital, peak_equity=capital, intraday_hwm=capital, monthly_hwm=capital).model_dump_json(),
            ))
            schema, fingerprint = self.db.execute(
                "SELECT schema_version, fingerprint FROM live_checkpoint WHERE id=1"
            ).fetchone()
            if schema != SCHEMA_VERSION or fingerprint != _fingerprint(config):
                raise ValueError("Paper account schema/configuration mismatch")

    def operator_stopped(self) -> bool:
        try:
            self._stop_file.stat()
        except FileNotFoundError:
            return False
        except OSError:
            pass  # A stop sign that cannot be checked counts as set.
        return True

    def load(self) -> LiveState:
        row = self.db.execute("SELECT state FROM live_checkpoint WHERE id=1").fetchone()
        return LiveState.model_validate_json(row[0])

    def commit(
        self, state: LiveState, orders: list[OrderResult], trades: list[Trade], candles: list[DailyCandle],
        daily: DailyEquity | None = None,
    ) -> None:
        with self.db:
            self.db.executemany("INSERT INTO live_orders VALUES (?, ?)", (
                (result.order.order_id, result.model_dump_json()) for result in orders
            ))
            self.db.executemany("INSERT INTO live_trades VALUES (?, ?)", (
                (trade.position.order.order_id, trade.model_dump_json()) for trade in trades
            ))
            self.db.executemany("INSERT OR REPLACE INTO live_candles VALUES (?, ?, ?)", (
                (candle.symbol, candle.session.isoformat(), json.dumps(asdict(candle), default=str, allow_nan=False))
                for candle in candles
            ))
            if daily is not None:
                self.db.execute("""
                    INSERT INTO live_equity VALUES (?, ?, ?)
                    ON CONFLICT (session) DO UPDATE SET low=min(low, excluded.low), payload=excluded.payload
                """, (daily.session.isoformat(), daily.equity, daily.model_dump_json()))
            self.db.execute("UPDATE live_checkpoint SET state=?, revision=revision+1 WHERE id=1",
                            (state.model_dump_json(),))

    def close(self) -> None:
        with closing(self._lock):
            self.db.close()
