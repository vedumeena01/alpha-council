"""Resumable synthetic paper-replay runner. Never routes broker orders."""

import argparse
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time

import numpy as np

from alphacouncil.execution.paper_trader import (
    ActivePaperPosition, ForwardPaperTestingEngine, PaperTradeRecord,
    PendingLimitOrder,
)
from alphacouncil.risk.kill_switch import RiskAuditRecord

SCHEMA_VERSION = 1
DEFAULT_SYMBOLS = ("RELIANCE", "INFY", "TCS", "HDFCBANK", "ICICIBANK")


def _encode(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Unsupported state type: {type(value).__name__}")


def _json(value):
    return json.dumps(value, default=_encode, allow_nan=False, sort_keys=True)


class PaperReplayRuntime:
    """One atomic checkpoint per completed simulated daily session."""

    def __init__(self, db_path, equity=100_000.0, seed=42, bars=150,
                 symbols=DEFAULT_SYMBOLS):
        symbols = tuple(symbols)
        if not math.isfinite(equity) or equity <= 0:
            raise ValueError("Virtual equity must be positive and finite")
        if not 31 <= bars <= 999:
            raise ValueError("Synthetic replay requires 31-999 bars")
        if not symbols or len(set(symbols)) != len(symbols):
            raise ValueError("Symbols must be nonempty and unique")
        self.engine = ForwardPaperTestingEngine(equity, list(symbols), seed)
        self.data = self.engine.feed.get_multi_symbol_universe(list(symbols), n_bars=bars)
        self.bars = bars
        # Include data itself so changes to the generator cannot silently alter a replay.
        fingerprint = hashlib.sha256(_json({
            "schema": SCHEMA_VERSION, "equity": equity, "seed": seed,
            "bars": bars, "symbols": symbols,
            "data": {s: [asdict(b) for b in self.data[s]] for s in symbols},
        }).encode()).hexdigest()
        self.fingerprint = fingerprint
        self.db = sqlite3.connect(db_path, timeout=10, isolation_level=None)
        try:
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='live_checkpoint'").fetchone():
                raise ValueError("Use a separate database for synthetic replay")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS checkpoint "
                "(id INTEGER PRIMARY KEY CHECK(id=1), fingerprint TEXT NOT NULL, "
                "state TEXT NOT NULL)"
            )
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT fingerprint, state FROM checkpoint WHERE id=1").fetchone()
            if row is None:
                self.db.execute("INSERT INTO checkpoint VALUES (1, ?, ?)",
                                (fingerprint, _json(self._snapshot(30, 0))))
            else:
                self._restore_row(row)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            self.db.close()
            raise

    def _snapshot(self, next_index, halted_sessions):
        e = self.engine
        k = e.kill_switch
        return {
            "mode": "SYNTHETIC_PAPER_REPLAY", "schema": SCHEMA_VERSION,
            "next_index": next_index, "halted_sessions": halted_sessions,
            "current_equity": e.current_equity, "peak_equity": e.peak_equity,
            "trade_counter": e.trade_counter,
            "active_positions": {s: asdict(p) for s, p in e.active_positions.items()},
            "pending_orders": {s: asdict(p) for s, p in e.pending_orders.items()},
            "completed_trades": [asdict(t) for t in e.completed_trades],
            "risk": {
                "intraday_hwm": k.intraday_hwm, "monthly_hwm": k.monthly_hwm,
                "is_session_halted": k.is_session_halted,
                "is_strategy_frozen": k.is_strategy_frozen,
                "audit_log": [asdict(a) for a in k.audit_log],
            },
        }

    def _restore_row(self, row):
        if row is None or row[0] != self.fingerprint:
            raise ValueError("Checkpoint configuration/data mismatch; use original settings or a new database")
        state = json.loads(row[1])
        if state["schema"] != SCHEMA_VERSION or state["mode"] != "SYNTHETIC_PAPER_REPLAY":
            raise ValueError("Unsupported checkpoint")
        if not 30 <= state["next_index"] <= self.bars:
            raise ValueError("Invalid checkpoint cursor")
        e = self.engine
        e.current_equity = state["current_equity"]
        e.peak_equity = state["peak_equity"]
        e.trade_counter = state["trade_counter"]
        e.active_positions = {s: ActivePaperPosition(**p) for s, p in state["active_positions"].items()}
        e.pending_orders = {s: PendingLimitOrder(**p) for s, p in state["pending_orders"].items()}
        e.completed_trades = [PaperTradeRecord(**t) for t in state["completed_trades"]]
        # Restore original universe ordering rather than sorted JSON key ordering.
        e.active_positions = {s: e.active_positions[s] for s in e.universe if s in e.active_positions}
        e.pending_orders = {s: e.pending_orders[s] for s in e.universe if s in e.pending_orders}
        k = e.kill_switch
        for field in ("intraday_hwm", "monthly_hwm", "is_session_halted", "is_strategy_frozen"):
            setattr(k, field, state["risk"][field])
        k.audit_log = [RiskAuditRecord(**a) for a in state["risk"]["audit_log"]]
        return state

    def step(self):
        """Process exactly one next session; commit all state or none."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            state = self._restore_row(self.db.execute(
                "SELECT fingerprint, state FROM checkpoint WHERE id=1").fetchone())
            i = state["next_index"]
            if i >= self.bars:
                self.db.commit()
                return None
            e = self.engine
            day = self.data[e.universe[0]][i].timestamp
            if i == 30 or i % 21 == 0:
                e.kill_switch.reset_monthly_session(e.current_equity)
            e.kill_switch.reset_daily_session(e.current_equity)
            e._evaluate_active_positions(self.data, i, day)
            status = e.kill_switch.update_valuation(e.current_equity)
            if not (status.is_session_halted or status.is_strategy_frozen):
                e._evaluate_pending_orders_for_fills(self.data, i, day)
                status = e.kill_switch.update_valuation(e.current_equity)
            halted = status.is_session_halted or status.is_strategy_frozen
            if halted:
                e.pending_orders.clear()
            elif i < self.bars - 1:
                e._scan_and_place_pending_orders(self.data, i, day)
            if i == self.bars - 1:
                e._liquidate_all_remaining(self.data, i, day)
                e.pending_orders.clear()
            e.peak_equity = max(e.peak_equity, e.current_equity)
            next_state = self._snapshot(i + 1, state["halted_sessions"] + int(halted))
            self.db.execute("UPDATE checkpoint SET state=? WHERE id=1", (_json(next_state),))
            self.db.commit()
            return {
                "mode": next_state["mode"], "session": day,
                "realized_equity": e.current_equity, "open_positions": len(e.active_positions),
                "pending_orders": len(e.pending_orders), "closed_trades": len(e.completed_trades),
                "risk_halted": halted, "next_index": i + 1,
            }
        except BaseException:
            self.db.rollback()
            raise

    def close(self):
        self.db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="paper_replay.sqlite3")
    parser.add_argument("--equity", type=float, default=100_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--bars", type=int, default=150)
    parser.add_argument("--max-sessions", type=int, default=None)
    parser.add_argument("--interval", type=float, default=0.0)
    parser.add_argument("--stop-file", default="STOP_PAPER_REPLAY")
    args = parser.parse_args()
    if (args.max_sessions is not None and args.max_sessions < 0
            or not math.isfinite(args.interval) or args.interval < 0):
        parser.error("Session limit and interval must be nonnegative")
    runtime = PaperReplayRuntime(args.db, args.equity, args.seed, args.bars)
    try:
        count = 0
        while args.max_sessions is None or count < args.max_sessions:
            if Path(args.stop_file).exists():
                print("STOP requested; last committed checkpoint preserved.", flush=True)
                break
            result = runtime.step()
            if result is None:
                print("Synthetic replay complete.", flush=True)
                break
            print(_json(result), flush=True)
            count += 1
            if args.interval:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Stopped; restart with identical settings to resume.", flush=True)
    finally:
        runtime.close()


if __name__ == "__main__":
    main()
