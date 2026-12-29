"""Turn the engine's paper orders into DhanHQ V2 order requests.

This module cannot reach a real account. `preview` prints the exact requests and sends nothing.
`sandbox` sends them to Dhan's test environment, which is the only address in this file.
"""

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import closing
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from alphacouncil.data.dhan import on_this_computer
from alphacouncil.live.calendar import IST
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import LiveState, Order
from alphacouncil.live.store import open_read_only, stop_file

SANDBOX_URL = "https://sandbox.dhan.co/v2"
_MAX_RESPONSE = 4 * 1024 * 1024
_NO_HOLDINGS = "DH-1111"  # Dhan answers an account without shares with this error, not with an empty list.
# NSE/CMTR/67133. Each band includes its upper price except the first.
_TICKS = ((1_000, "0.05"), (5_000, "0.10"), (10_000, "0.50"), (20_000, "1"))


class BrokerError(Exception):
    """The broker refused a request or returned something unusable."""

    code = ""  # Dhan's own error code, when it sent one.


class OrderStateUnknown(BrokerError):
    """No answer arrived. The order may exist, so look it up before sending it again."""


def tick_size(price: float) -> Decimal:
    """NSE price step for a share price. The exchange resets each stock monthly, so its list has the final say."""
    if price < 250:
        return Decimal("0.01")
    return next((Decimal(tick) for top, tick in _TICKS if price <= top), Decimal("5"))


def _to_tick(price: float, tick: Decimal, rounding: str) -> float:
    return float((Decimal(repr(float(price))) / tick).to_integral_value(rounding) * tick)


def correlation_id(order: Order) -> str:
    """The same paper order always gets the same id, so a repeated send can be recognised."""
    return f"AC-{order.placed_at.astimezone(IST):%Y%m%d}-{order.order_id}"


def limit_request(
    correlation: str, side: str, security_id: int, client_id: str, shares: int, price: float, tick: Decimal | None = None,
) -> dict:
    """A plain delivery limit order. The price is rounded so that a buy never pays more and a sale never takes less."""
    if side not in ("BUY", "SELL") or shares < 1:
        raise ValueError("An order needs a side and at least one share")
    rounding = ROUND_FLOOR if side == "BUY" else ROUND_CEILING
    return {
        "dhanClientId": client_id, "correlationId": correlation, "transactionType": side,
        "exchangeSegment": "NSE_EQ", "productType": "CNC", "orderType": "LIMIT", "validity": "DAY",
        "securityId": str(security_id), "quantity": shares,
        "price": _to_tick(price, tick or tick_size(price), rounding),
    }


def entry_request(order: Order, security_id: int, client_id: str) -> dict:
    """A plain limit order. Dhan's sandbox accepts this one but has no Super Orders."""
    return limit_request(
        correlation_id(order), "BUY", security_id, client_id, order.shares, order.setup.limit_price)


def super_order_request(order: Order, security_id: int, client_id: str) -> dict:
    """Entry, target and stop in one request, so the broker holds the stop even if this program is down."""
    setup = order.setup
    tick = tick_size(setup.limit_price)
    request = entry_request(order, security_id, client_id)
    del request["validity"]
    # Rounding must never add risk: buy a little lower, stop a little higher, take profit a little earlier.
    request |= {
        "targetPrice": _to_tick(setup.target_price, tick, ROUND_FLOOR),
        "stopLossPrice": _to_tick(setup.stop_loss, tick, ROUND_CEILING),
        "trailingJump": 0,  # The engine moves the stop on daily closes, not by a fixed jump.
    }
    if not 0 < request["stopLossPrice"] < request["price"] < request["targetPrice"]:
        raise ValueError(f"{setup.symbol} needs stop < entry < target after rounding to the price step")
    return request


def reconcile(
    expected: Mapping[int, int], holdings: Sequence[Mapping], positions: Sequence[Mapping],
) -> list[dict]:
    """Compare the engine's shares with the broker's. An empty list means every count matches."""
    held: Counter[int] = Counter()
    try:
        for row in holdings:
            held[int(row["securityId"])] += int(row["totalQty"])
        for row in positions:  # Today's delivery trades reach holdings on the next day.
            if row["exchangeSegment"] == "NSE_EQ" and row["productType"] == "CNC":
                held[int(row["securityId"])] += int(row["netQty"])
    except (KeyError, TypeError, ValueError) as exc:
        raise BrokerError("The broker returned holdings or positions in an unknown format") from exc
    return [
        {"security_id": key, "engine_shares": expected.get(key, 0), "broker_shares": held[key]}
        for key in sorted(expected.keys() | held.keys()) if expected.get(key, 0) != held[key]
    ]


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _error_code(error: HTTPError) -> str:
    """Dhan's short error code. The free text beside it is not repeated."""
    try:
        with error:
            body = json.loads(error.read(65_536))
            codes = body.get("errorCode"), body.get("internalErrorCode")
    except (AttributeError, OSError, HTTPException, ValueError, RecursionError):
        return ""
    return next((c for c in codes if isinstance(c, str) and re.fullmatch(r"[A-Z]{2}-?[0-9]{3,4}", c)), "")


class SandboxBroker:
    """Dhan's test environment. It needs a sandbox token from Dhan Cloud, never a production one.

    `address` can only point to the sandbox or to a copy of Dhan on this computer.
    """

    def __init__(self, client_id: str, token: str, address: str = SANDBOX_URL):
        if address != SANDBOX_URL and not on_this_computer(address):
            raise BrokerError("Orders may only go to Dhan's sandbox or to a copy on this computer")
        self._address = address
        if any(not value or any(not 33 <= ord(c) <= 126 for c in value) for value in (client_id, token)):
            raise BrokerError("Set DHAN_SANDBOX_CLIENT_ID and DHAN_SANDBOX_TOKEN from Dhan Cloud")
        self.client_id = client_id
        self._token = token
        self._http = build_opener(_RejectRedirects())

    def _call(self, method: str, path: str, body: dict | None = None) -> object:
        request = Request(self._address + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={
            "access-token": self._token, "Content-Type": "application/json", "Accept": "application/json",
        })
        try:
            with self._http.open(request, timeout=10) as response:
                raw = response.read(_MAX_RESPONSE + 1)
        except HTTPError as exc:
            code = _error_code(exc)
            reason = f"HTTP {exc.code}" + (f", {code}" if code else "")
            if exc.code >= 500 and method != "GET":
                raise OrderStateUnknown(f"Dhan sandbox failed ({reason})") from None
            refused = BrokerError(f"Dhan sandbox refused the request ({reason})")
            refused.code = code
            raise refused from None
        except (URLError, OSError, HTTPException):
            raise (BrokerError if method == "GET" else OrderStateUnknown)("Dhan sandbox did not answer") from None
        try:
            if len(raw) > _MAX_RESPONSE:
                raise ValueError
            return json.loads(raw)
        except (ValueError, RecursionError):
            raise (BrokerError if method == "GET" else OrderStateUnknown)("Dhan sandbox sent an unreadable answer") from None

    def _rows(self, path: str) -> list[dict]:
        rows = self._call("GET", path)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise BrokerError(f"Dhan sandbox returned no list for {path}")
        return rows

    def orders(self) -> list[dict]:
        return self._rows("/orders")

    def send(self, request: dict) -> str:
        """Send an order and return Dhan's order id. Use BrokerBook, which never sends the same order twice."""
        answer = self._call("POST", "/orders", request)
        if not isinstance(answer, dict) or not answer.get("orderId"):
            raise OrderStateUnknown("Dhan sandbox returned no order id")
        return str(answer["orderId"])

    def cancel(self, order_id: str) -> None:
        """Ask for a cancellation. The order may still fill first, so only the order book shows the result."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", order_id):
            raise BrokerError("The order id has an unexpected format")
        self._call("DELETE", f"/orders/{order_id}")

    def kill_switch(self, on: bool) -> str:
        """Turn Dhan's own kill switch on or off. It refuses every new order for the day, whatever this program does."""
        answer = self._call("POST", f"/killswitch?killSwitchStatus={'ACTIVATE' if on else 'DEACTIVATE'}")
        status = answer.get("killSwitchStatus") if isinstance(answer, dict) else None
        if not isinstance(status, str):
            raise BrokerError("Dhan sandbox did not confirm the kill switch")
        return status

    def _holdings(self) -> list[dict]:
        try:
            return self._rows("/holdings")
        except BrokerError as exc:
            if exc.code == _NO_HOLDINGS:
                return []
            raise  # Any other failure says nothing about the shares, so it must not look like an empty account.

    def reconcile(self, expected: Mapping[int, int]) -> list[dict]:
        return reconcile(expected, self._holdings(), self._rows("/positions"))


def _account(path: Path) -> tuple[LivePaperConfig, LiveState]:
    with closing(open_read_only(path)) as db:
        config, state = db.execute("SELECT config, state FROM live_checkpoint WHERE id=1").fetchone()
    return LivePaperConfig.model_validate_json(config), LiveState.model_validate_json(state)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("preview", "sandbox"))
    parser.add_argument("--db", type=Path, required=True, help="Paper account written by alphacouncil.live")
    args = parser.parse_args()
    try:
        config, state = _account(args.db)
        ids = config.security_ids
        if args.command == "preview":
            print(json.dumps({
                "sent": False, "endpoint": "POST /v2/super/orders",
                "requests": [super_order_request(o, ids[s], "<your-client-id>") for s, o in state.orders.items()],
            }, indent=2))
            return 0
        broker = SandboxBroker(os.getenv("DHAN_SANDBOX_CLIENT_ID", ""), os.getenv("DHAN_SANDBOX_TOKEN", ""))
        # Imported here because the order book uses this module's requests and errors.
        from alphacouncil.execution.broker_book import BrokerBook
        from alphacouncil.execution.order_gate import GateLimits, LastPrice, OrderGate
        quotes = {ids[symbol]: LastPrice(quote.price, quote.trade_at) for symbol, quote in state.quotes.items() if symbol in ids}
        gate = OrderGate(GateLimits(max_order_value=0.2 * config.initial_capital, max_day_value=config.initial_capital), quotes.get, stop_file(args.db).exists)
        with closing(BrokerBook(args.db.with_name(args.db.name + ".sandbox"), broker, gate)) as book:
            book.sync()
            for symbol, order in state.orders.items():
                book.place(entry_request(order, ids[symbol], broker.client_id))
            book.sync()
            print(json.dumps({
                "environment": SANDBOX_URL, "orders": [order.public() for order in book.orders()], "problems": book.problems(),
            }, indent=2))
        return 0
    except BrokerError as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, TypeError, ValueError, sqlite3.Error):
        parser.exit(2, "Unable to read the paper account.\n")


if __name__ == "__main__":
    raise SystemExit(main())
