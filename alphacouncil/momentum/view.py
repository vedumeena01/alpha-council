"""Read-only picture of the momentum account for the dashboard and the command line."""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from alphacouncil.live.store import open_read_only
from alphacouncil.momentum.account import CAPITAL, SCHEMA_VERSION, State
from alphacouncil.momentum.rule import RULE_VERSION

HEARTBEAT_TIMEOUT_SECONDS = 300  # One step can wait for many slow answers.

# Fixed results of the study on past prices. They are not this account's results.
STUDY = {
    "period": "January 2023 to October 2026",
    "rule_year_pct": 29.8, "benchmark_year_pct": 7.2,
    "rule_largest_fall_pct": 36.1, "benchmark_largest_fall_pct": 15.2,
    "passed": False,
}


def read_momentum(path: Path, now: datetime | None = None) -> dict:
    """One consistent picture. `started` is false when no account exists yet."""
    now = now or datetime.now(timezone.utc)
    base = {
        "read_only": True, "real_money_trading_enabled": False, "started": False, "study": STUDY,
        "starting_capital_inr": CAPITAL, "rule_version": RULE_VERSION,
    }
    if not path.is_file():
        return base
    with closing(open_read_only(path)) as db:
        db.execute("BEGIN")
        version, raw = db.execute("SELECT schema_version, state FROM momentum_state WHERE id=1").fetchone()
        if version != SCHEMA_VERSION:
            raise sqlite3.DatabaseError("Unsupported momentum account version")
        read = lambda sql: [json.loads(row[0]) for row in db.execute(sql)]  # noqa: E731
        values = read("SELECT payload FROM equity ORDER BY session")
        trades = read("SELECT payload FROM trades ORDER BY id DESC")
        events = read("SELECT payload FROM events ORDER BY id DESC LIMIT 50")
    state = State.model_validate_json(raw)
    age = (now - state.heartbeat_at).total_seconds() if state.heartbeat_at else None
    # The curve starts with the first purchase. Before it, the account only held cash.
    curve = [row for row in values if row["benchmark"] is not None]
    peak = fall = 0.0
    for row in [{"equity": CAPITAL}, *curve]:
        peak = max(peak, row["equity"])
        fall = max(fall, 1 - row["equity"] / peak)
    holdings = [{
        "symbol": h.symbol, "shares": h.shares, "bought": h.bought.isoformat(),
        "paid_inr": round(h.paid, 2), "last_price": h.last.close, "price_date": h.last.session.isoformat(),
        "value_inr": round(h.shares * h.last.close, 2),
        "gain_inr": round(h.shares * h.last.close - h.paid - h.fee, 2),
        "leaving": key in state.sells,
    } for key, h in state.holdings.items()]
    held = {h.symbol for h in state.holdings.values()}
    decision = None
    if state.decision is not None:
        names = {h.security_id: h.symbol for h in state.holdings.values()}
        decision = {
            "month": state.decision.month, "as_of": state.decision.as_of.isoformat(),
            "decided_at": state.decision.decided_at.isoformat(), "late": state.decision.late,
            "ranked": state.decision.ranked, "waiting": state.waiting,
            "sells": sorted(names[key] for key in state.sells if key in names),
            "picks": [
                {"symbol": p.symbol, "gain_pct": round(p.gain * 100, 1), "held": p.symbol in held}
                for p in state.decision.picks
            ],
        }
    equity = round(state.cash + sum(h["value_inr"] for h in holdings), 2)
    return base | {
        "started": True,
        "status": state.status if age is not None and age <= HEARTBEAT_TIMEOUT_SECONDS else "OFFLINE",
        "detail": state.detail,
        "heartbeat_utc": state.heartbeat_at.isoformat() if state.heartbeat_at else None,
        "session": state.session.isoformat() if state.session else None,
        "equity_inr": equity, "cash_inr": round(state.cash, 2),
        "benchmark_inr": curve[-1]["benchmark"] if curve else None,
        "largest_fall_pct": round(fall * 100, 2),
        "curve": curve, "holdings": sorted(holdings, key=lambda h: -h["value_inr"]), "decision": decision,
        "trades": trades[:100], "closed_trades": len(trades), "won_trades": sum(t["net_pnl"] > 0 for t in trades),
        "realized_inr": round(sum(t["net_pnl"] for t in trades), 2), "events": events,
    }
