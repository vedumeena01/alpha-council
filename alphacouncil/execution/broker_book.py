"""Follow every broker order from the first send to its last fill.

An order is saved before it is sent, so a crash or a lost answer can never cause a second send. Only the
broker's own order book changes a status or a fill count. While anything is unclear, no new order goes out.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
from math import isfinite
from pathlib import Path
import sqlite3
from typing import Protocol

from alphacouncil.execution.dhan_orders import BrokerError, OrderStateUnknown
from alphacouncil.execution.order_gate import OrderGate, Sent
from alphacouncil.live.calendar import IST

# Dhan's order states. MODIFIED is an open order whose terms changed.
_OPEN = {"TRANSIT": "OPEN", "PENDING": "OPEN", "MODIFIED": "OPEN", "PART_TRADED": "PART_TRADED"}
_FINAL = {"TRADED", "REJECTED", "CANCELLED", "EXPIRED"}
_UNCLEAR = ("SAVED", "UNKNOWN")  # The order may or may not exist at the broker.
_MAY_FILL = (*_UNCLEAR, "OPEN", "PART_TRADED")
_GONE_AFTER = timedelta(seconds=60)
_SYNC_LIMIT = timedelta(seconds=60)


class Broker(Protocol):
    def send(self, request: dict) -> str: ...
    def cancel(self, order_id: str) -> None: ...
    def orders(self) -> list[dict]: ...
    def reconcile(self, expected: dict[int, int]) -> list[dict]: ...


class BrokerBlocked(BrokerError):
    """Something is unclear between the engine and the broker, so no new order may go out."""


@dataclass
class BrokerOrder:
    correlation_id: str
    request: dict
    status: str
    created: datetime
    order_id: str | None = None
    filled: int = 0
    average_price: float = 0.0
    reason: str | None = None

    def public(self) -> dict:
        row = asdict(self)
        request = row.pop("request")
        return row | {
            "created": self.created.isoformat(), "side": request["transactionType"],
            "security_id": request["securityId"], "quantity": request["quantity"], "price": request["price"],
        }


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BrokerBook:
    def __init__(self, path: Path, broker: Broker, gate: OrderGate, now: Callable[[], datetime] = _utc_now):
        self.broker = broker
        self.gate = gate
        self.now = now
        self.synced: datetime | None = None
        self.differences: list[dict] = []
        self.unreadable: dict[str, str] = {}
        self.db = sqlite3.connect(path, timeout=0)
        try:
            # One process at a time may send orders. The lock lasts as long as the connection.
            self.db.execute("PRAGMA locking_mode=EXCLUSIVE")
            self.db.execute("PRAGMA synchronous=FULL")
            with self.db:
                self.db.execute("BEGIN EXCLUSIVE")
                self.db.execute("""
                    CREATE TABLE IF NOT EXISTS broker_orders (
                        correlation_id TEXT PRIMARY KEY, request TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL,
                        order_id TEXT, filled INTEGER NOT NULL, average_price REAL NOT NULL, reason TEXT
                    )""")
                self.db.execute("CREATE TABLE IF NOT EXISTS opening_shares (id INTEGER PRIMARY KEY CHECK (id=1), shares TEXT NOT NULL)")
        except BaseException:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    def orders(self) -> list[BrokerOrder]:
        rows = self.db.execute("SELECT * FROM broker_orders ORDER BY created, correlation_id")
        return [
            BrokerOrder(key, json.loads(request), status, datetime.fromisoformat(created), *rest)
            for key, request, status, created, *rest in rows
        ]

    def order(self, correlation: str) -> BrokerOrder | None:
        return next((order for order in self.orders() if order.correlation_id == correlation), None)

    def _save(self, order: BrokerOrder) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO broker_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                order.correlation_id, json.dumps(order.request), order.status, order.created.isoformat(),
                order.order_id, order.filled, order.average_price, order.reason,
            ))

    def _expected(self) -> dict[int, int]:
        """Shares the broker should show. What the account held before the first order is not the engine's."""
        row = self.db.execute("SELECT shares FROM opening_shares").fetchone()
        if row is None:
            opening = {item["security_id"]: item["broker_shares"] for item in self.broker.reconcile({})}
            with self.db:
                self.db.execute("INSERT INTO opening_shares VALUES (1, ?)", (json.dumps(opening),))
        else:
            opening = {int(key): count for key, count in json.loads(row[0]).items()}
        total = Counter(opening)
        total.update(self.shares())
        return {key: count for key, count in total.items() if count}

    def shares(self) -> dict[int, int]:
        """Net shares per security from confirmed fills only."""
        held: Counter[int] = Counter()
        for order in self.orders():
            held[int(order.request["securityId"])] += order.filled * (1 if order.request["transactionType"] == "BUY" else -1)
        return {key: count for key, count in held.items() if count}

    def _too_many(self, request: dict) -> list[str]:
        """A sale may only cover shares that the engine bought and is not already selling."""
        security = request["securityId"]
        selling = sum(
            order.request["quantity"] - order.filled for order in self.orders()
            if order.request["transactionType"] == "SELL" and order.request["securityId"] == security and order.status in _MAY_FILL)
        free = self.shares().get(int(security), 0) - selling
        if request["transactionType"] == "BUY" or request["quantity"] <= free:
            return []
        return [f"The sale is for {request['quantity']} shares, and the engine has {max(free, 0)} to sell"]

    def problems(self) -> list[str]:
        """Every reason not to send a new order. An empty list means the engine and the broker agree."""
        found = []
        if self.synced is None or self.now() - self.synced > _SYNC_LIMIT:
            found.append("The broker's order book has not been read in the last minute")
        found += [
            f"{order.correlation_id}: no answer from the broker, so it is not known whether the order exists"
            for order in self.orders() if order.status in _UNCLEAR
        ]
        found += [f"{key}: {why}" for key, why in self.unreadable.items()]
        found += [
            f"Security {row['security_id']}: the engine has {row['engine_shares']} shares, the broker {row['broker_shares']}"
            for row in self.differences
        ]
        return found

    def place(self, request: dict) -> BrokerOrder:
        """Send an order once. Repeating it returns the saved order and sends nothing."""
        known = self.order(request["correlationId"])
        if known is not None:
            if known.request != request:
                raise BrokerBlocked(f"{known.correlation_id} was already used for a different order")
            return known
        now = self.now()
        sent = [Sent(
            o.created, o.request["securityId"], o.request["transactionType"], o.request["quantity"] * o.request["price"],
        ) for o in self.orders()]
        problems = self.problems() + self._too_many(request) + self.gate.refusals(request, sent, now)
        if problems:
            raise BrokerBlocked("; ".join(problems))
        order = BrokerOrder(request["correlationId"], request, "SAVED", now)
        self._save(order)
        try:
            order.order_id = self.broker.send(request)
            order.status = "OPEN"
        except OrderStateUnknown as exc:
            order.status, order.reason = "UNKNOWN", str(exc)
        except BrokerError as exc:
            order.status, order.reason = "REJECTED", str(exc)
        self._save(order)
        return order

    def cancel(self, correlation: str) -> None:
        """Ask for a cancellation. `sync` shows whether the order was cancelled or filled first."""
        order = self.order(correlation)
        if order is None:
            raise ValueError(f"No order {correlation}")
        if order.order_id is not None and order.status not in _FINAL:
            self.broker.cancel(order.order_id)

    def _apply(self, order: BrokerOrder, row: dict) -> None:
        """Copy one broker row into the journal. A row that cannot be true is refused."""
        request = order.request
        try:
            status = str(row["orderStatus"]).upper()
            filled, price = int(row.get("filledQty") or 0), float(row.get("averageTradedPrice") or 0)
            same = (
                str(row["securityId"]) == request["securityId"] and row["transactionType"] == request["transactionType"]
                and int(row["quantity"]) == request["quantity"] and str(row["orderId"]) == (order.order_id or str(row["orderId"]))
            )
        except (KeyError, TypeError, ValueError):
            raise BrokerError("the broker's answer has missing or unreadable fields") from None
        if not same:
            raise BrokerError("the broker's order differs from the one that was sent")
        if status not in _OPEN and status not in _FINAL:
            raise BrokerError("the broker reported an unknown status")
        if not 0 <= filled <= request["quantity"] or not isfinite(price) or price < 0 or (filled > 0) != (price > 0):
            raise BrokerError("the filled quantity and price do not fit together")
        if status == "TRADED" and filled != request["quantity"]:
            raise BrokerError("the order is marked as traded but the filled quantity is lower")
        if filled < order.filled or (order.order_id and order.status in _FINAL and status in _OPEN):
            return  # An older view of the order. Fills never go backwards.
        order.order_id = str(row["orderId"])
        order.filled, order.average_price = filled, price
        order.status = status if status in _FINAL else ("PART_TRADED" if filled else "OPEN")
        code = row.get("omsErrorCode")
        order.reason = f"Broker code {code}" if status == "REJECTED" and code else None
        self._save(order)

    def sync(self) -> list[str]:
        """Read the broker's order book and share counts, then return the remaining problems."""
        rows = self.broker.orders()
        now = self.now()
        self.unreadable = {}
        by_correlation: dict[str, list[dict]] = {}
        for row in rows:
            by_correlation.setdefault(str(row.get("correlationId") or ""), []).append(row)
        journal = self.orders()
        for order in journal:
            found = by_correlation.get(order.correlation_id, [])
            if len(found) > 1:
                self.unreadable[order.correlation_id] = "the broker shows this order more than once"
            elif found:
                try:
                    self._apply(order, found[0])
                except BrokerError as exc:
                    self.unreadable[order.correlation_id] = str(exc)
            elif order.status in _UNCLEAR and now - order.created >= _GONE_AFTER:
                # It never arrived. Its id stays used, so a late arrival is still recognised.
                order.status, order.reason = "NOT_FOUND", "The broker never received it"
                self._save(order)
            elif order.status in ("OPEN", "PART_TRADED") and order.created.astimezone(IST).date() < now.astimezone(IST).date():
                # Day orders leave the book overnight. A fill missed before that shows up as a share difference.
                order.status = "EXPIRED"
                self._save(order)
            elif order.status in ("OPEN", "PART_TRADED"):
                self.unreadable[order.correlation_id] = "the broker's list no longer shows this open order"
        ours = {order.correlation_id for order in journal}
        for key in by_correlation.keys() - ours:
            if key.startswith("AC-"):
                self.unreadable[key] = "the broker has an engine order that this journal does not know"
        self.differences = self.broker.reconcile(self._expected())
        self.synced = now
        return self.problems()
