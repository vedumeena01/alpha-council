"""What the engine would ask of DhanHQ, for the dashboard. It reads local files only and sends nothing."""

from contextlib import closing
from pathlib import Path
import sqlite3

from alphacouncil.execution.dhan_orders import super_order_request
from alphacouncil.execution.order_gate import DHAN_ORDERS_PER_DAY, DHAN_ORDERS_PER_SECOND, GateLimits
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.files import read_json
from alphacouncil.live.ledger import LiveState, Order, OrderResult
from alphacouncil.live.store import open_read_only

_LATEST = 3
_GATE = GateLimits(max_order_value=1)
_COUNTS = (
    "sessions", "sessions_done", "prices", "orders", "fills", "updates", "cuts", "days_matched", "days_different", "requests",
)

# Dhan's figures come from its public API documents, read on 28 December 2026.
LIMITS = [
    {"name": "Order requests in a second", "dhan": str(DHAN_ORDERS_PER_SECOND), "engine": str(_GATE.max_per_second)},
    {"name": "Order requests in a day", "dhan": f"{DHAN_ORDERS_PER_DAY:,}", "engine": str(_GATE.max_per_day)},
    {"name": "Data requests in a second", "dhan": "5", "engine": "4, plus 1 for the momentum account"},
    {"name": "Life of an access token", "dhan": "24 hours", "engine": "Renewed after 12 hours, outside market hours"},
]

BUILT, WAITING, MISSING = "BUILT", "NEEDS_ACCESS", "NOT_BUILT"
CONNECTIONS = [
    {"name": "Daily candles and live prices", "state": WAITING,
     "detail": "Built from Dhan's documents and tested against a local copy of Dhan. Needs a token and the Data API plan."},
    {"name": "Super Order requests", "state": BUILT, "detail": "Prepared for every virtual order, as shown here. Never sent."},
    {"name": "Order journal and order gate", "state": BUILT, "detail": "Saved before sending, never sent twice, checked for size, price and rate."},
    {"name": "Test orders in Dhan's sandbox", "state": WAITING, "detail": "The drill is written. Needs a sandbox token."},
    {"name": "Order updates over WebSocket", "state": WAITING,
     "detail": "Works with the local copy of Dhan. Each update makes the engine read the order book again."},
    {"name": "Fixed internet address", "state": MISSING, "detail": "Dhan needs a registered static IP for orders. This means a small server."},
    {"name": "Real orders", "state": MISSING, "detail": "Left out on purpose. The program has no address for them."},
]
_PRICES_IN_USE = {
    "name": "Daily candles and live prices", "state": BUILT, "detail": "In use. This paper account has received prices from Dhan."}


def _orders(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with closing(open_read_only(path)) as db:
        db.execute("BEGIN")  # Read the account and the journal at one moment.
        config, state = db.execute("SELECT config, state FROM live_checkpoint WHERE id=1").fetchone()
        rows = db.execute("SELECT payload FROM live_orders ORDER BY id DESC LIMIT ?", (_LATEST,)).fetchall()
    ids = LivePaperConfig.model_validate_json(config).security_ids
    waiting = LiveState.model_validate_json(state).orders.values()
    finished = [OrderResult.model_validate_json(payload) for payload, in rows]
    found = [("WAITING", order) for order in sorted(waiting, key=lambda order: -order.order_id)]
    found += [(result.status, result.order) for result in finished]
    newest: dict[str, tuple[str, Order]] = {}
    for status, order in found:  # One request for each stock.
        newest.setdefault(order.setup.symbol, (status, order))
    return [{
        "symbol": order.setup.symbol, "status": status, "placed_at": order.placed_at.isoformat(),
        "body": super_order_request(order, ids[order.setup.symbol], "<client id>"),
    } for status, order in newest.values()]


def _drills(path: Path) -> dict | None:
    try:
        result = read_json(path)
        rows = [{key: row[key] for key in ("id", "group", "name", "ok", "detail")} for row in result["drills"]]
        return {
            "at": str(result["at"]), "seconds": float(result["seconds"]), "drills": rows,
            "passed": sum(row["ok"] is True for row in rows), "total": len(rows),
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def uses_dhan(path: Path) -> bool:
    """Whether this paper account has received prices from Dhan itself, and not from a recording."""
    try:
        with closing(open_read_only(path)) as db:
            state = LiveState.model_validate_json(db.execute("SELECT state FROM live_checkpoint WHERE id=1").fetchone()[0])
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return False
    return state.recording is None and bool(state.quotes)


def _rehearsal(path: Path, account: str) -> dict | None:
    """The run of this paper account through the local copy of Dhan. The file may be left from an earlier run."""
    try:
        result = read_json(path)
        if result["account"] != account:
            return None
        return {
            "at": str(result["at"]), "finished": result["finished"] is True,
            **{name: int(result[name]) for name in _COUNTS},
            "stops": [{"name": str(row["name"]), "ok": row["ok"] is True, "detail": str(row["detail"])} for row in result["stops"]],
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_dhan(db: Path, drills: Path, rehearsal: Path) -> dict:
    try:
        orders, problem = _orders(db), None
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        orders, problem = [], "The paper account could not be read"
    connections = [_PRICES_IN_USE, *CONNECTIONS[1:]] if uses_dhan(db) else CONNECTIONS
    return {
        "endpoint": "POST /v2/super/orders", "sent": False, "orders": orders, "problem": problem,
        "limits": LIMITS, "connections": connections, "drills": _drills(drills),
        "rehearsal": _rehearsal(rehearsal, db.name),
    }
