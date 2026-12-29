"""A copy of DhanHQ on this computer, written from its public V2 documents.

It speaks the same HTTP requests, binary price packets and order updates, so the engine's real connection code can run
from the first price to the last fill without an account. It listens on 127.0.0.1 only and accepts one made-up token.
It shows that our side of the connection works. It says nothing about how Dhan's own systems behave.
"""

from datetime import date, datetime, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from struct import pack
from threading import Condition, RLock, Thread
from urllib.parse import parse_qs, urlsplit

from alphacouncil.data.provider import DailyCandle
from alphacouncil.live.calendar import IST

CLIENT_ID, TOKEN = "LOCAL", "local-copy"
_COLUMNS = ("open", "high", "low", "close", "volume")
_QUIET = logging.Logger("local-dhan", level=logging.CRITICAL + 1)


class Refusal(Exception):
    def __init__(self, status: int, code: str, kind: str):
        self.status = status
        self.body = {"errorType": kind, "errorCode": code, "errorMessage": "Refused by the local copy of Dhan"}


class LocalDhan:
    def __init__(self, candles: dict[int, list[DailyCandle]]):
        try:
            from websockets.sync.server import serve
        except ImportError:
            raise RuntimeError("Install alpha-council[dhan] to run the local copy of Dhan") from None
        self._candles = candles
        self._lock = RLock()
        self._joined = Condition(self._lock)
        self._prices: dict[int, float] = {}
        self._feeds: dict[object, set[int]] = {}
        self._listeners: set[object] = set()
        self.subscriptions = 0
        self.requests = 0
        self.killed = False
        self.book: list[dict] = []
        self.held: dict[int, int] = {}
        copy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_) -> None:
                pass

            def _answer(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if 0 < length < 1_000_000 else b""
                try:
                    if self.headers.get("access-token") != TOKEN:
                        raise Refusal(401, "DH-901", "Invalid_Authentication")
                    status, body = 200, copy.handle(self.command, self.path, json.loads(raw) if raw else {})
                except Refusal as exc:
                    status, body = exc.status, exc.body
                except (KeyError, TypeError, ValueError):
                    status, body = 400, Refusal(400, "DH-905", "Input_Exception").body
                answer = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            do_GET = do_POST = do_DELETE = _answer

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._http.daemon_threads = True
        self._feed = serve(self._serve_feed, "127.0.0.1", 0, logger=_QUIET, close_timeout=1)
        self._updates = serve(self._serve_updates, "127.0.0.1", 0, logger=_QUIET, close_timeout=1)
        for server in (self._http, self._feed, self._updates):
            Thread(target=server.serve_forever, daemon=True).start()
        self.api = f"http://127.0.0.1:{self._http.server_address[1]}/v2"
        self.feed = f"ws://127.0.0.1:{self._feed.socket.getsockname()[1]}"
        self.updates = f"ws://127.0.0.1:{self._updates.socket.getsockname()[1]}"

    def close(self) -> None:
        self.cut()
        for server in (self._http, self._feed, self._updates):
            server.shutdown()
        self._http.server_close()

    # ---- HTTP

    def handle(self, method: str, target: str, body: dict) -> object:
        url = urlsplit(target)
        path = url.path.removeprefix("/v2")
        with self._lock:
            self.requests += 1
            if (method, path) == ("POST", "/charts/historical"):
                return self._history(body)
            if (method, path) == ("POST", "/orders"):
                return self._place(body)
            if (method, path) == ("GET", "/orders"):
                return [dict(row) for row in self.book]
            if method == "DELETE" and path.startswith("/orders/"):
                return self._cancel(path.removeprefix("/orders/"))
            if (method, path) == ("GET", "/holdings"):
                held = [{"securityId": str(key), "exchange": "ALL", "totalQty": count} for key, count in self.held.items() if count]
                if not held:
                    raise Refusal(500, "DH-1111", "HOLDING_ERROR")
                return held
            if (method, path) == ("GET", "/positions"):
                return []
            if (method, path) == ("POST", "/killswitch"):
                action = parse_qs(url.query)["killSwitchStatus"][0]
                if action not in ("ACTIVATE", "DEACTIVATE"):
                    raise ValueError
                self.killed = action == "ACTIVATE"
                return {"killSwitchStatus": action}
        raise Refusal(404, "DH-905", "Input_Exception")

    def _history(self, body: dict) -> dict:
        start, end = date.fromisoformat(body["fromDate"]), date.fromisoformat(body["toDate"])
        rows = [c for c in self._candles[int(body["securityId"])] if start <= c.session < end]
        return {
            "timestamp": [int(datetime.combine(c.session, time(), IST).timestamp()) for c in rows],
            **{name: [getattr(c, name) for c in rows] for name in _COLUMNS},
        }

    def _place(self, body: dict) -> dict:
        if self.killed:
            raise Refusal(400, "DH-906", "Order_Error")
        security, quantity, limit = int(body["securityId"]), int(body["quantity"]), float(body["price"])
        side = body["transactionType"]
        if side not in ("BUY", "SELL") or quantity < 1 or limit <= 0 or security not in self._candles:
            raise ValueError
        if side == "SELL" and self.held.get(security, 0) < quantity:
            raise Refusal(400, "DH-906", "Order_Error")
        row = {
            "dhanClientId": CLIENT_ID, "orderId": str(1_000 + len(self.book)), "correlationId": body["correlationId"],
            "orderStatus": "PENDING", "transactionType": side, "exchangeSegment": "NSE_EQ", "productType": "CNC",
            "orderType": "LIMIT", "validity": "DAY", "securityId": str(security), "quantity": quantity, "price": limit,
            "filledQty": 0, "remainingQuantity": quantity, "averageTradedPrice": 0.0,
        }
        self.book.append(row)
        self._match(row)
        return {"orderId": row["orderId"], "orderStatus": "TRANSIT"}

    def _cancel(self, order_id: str) -> dict:
        row = next(row for row in self.book if row["orderId"] == order_id)
        if row["orderStatus"] == "PENDING":
            row["orderStatus"] = "CANCELLED"
            self._tell(row)
        return {"orderId": order_id, "orderStatus": row["orderStatus"]}

    def _match(self, row: dict) -> None:
        security, buy = int(row["securityId"]), row["transactionType"] == "BUY"
        price = self._prices.get(security)
        if row["orderStatus"] != "PENDING" or price is None or (price > row["price"] if buy else price < row["price"]):
            return
        row.update(orderStatus="TRADED", filledQty=row["quantity"], remainingQuantity=0, averageTradedPrice=price)
        self.held[security] = self.held.get(security, 0) + row["quantity"] * (1 if buy else -1)
        self._tell(row)

    # ---- WebSockets

    def _tell(self, row: dict) -> None:
        # The live socket writes field names in camelCase, although the documents show them in PascalCase.
        message = json.dumps({"Type": "order_alert", "Data": {
            "orderNo": row["orderId"], "correlationId": row["correlationId"], "status": row["orderStatus"].title(),
            "tradedQty": row["filledQty"], "avgTradedPrice": row["averageTradedPrice"], "securityId": row["securityId"],
        }})
        for socket in list(self._listeners):
            self._send(socket, message)

    @staticmethod
    def _send(socket, message: bytes | str) -> None:
        from websockets.exceptions import ConnectionClosed
        try:
            socket.send(message)
        except ConnectionClosed:
            pass  # Its own thread removes it.

    def _serve_feed(self, socket) -> None:
        query = parse_qs(urlsplit(socket.request.path).query)
        if query.get("token") != [TOKEN]:
            socket.send(pack("<BHBIH", 50, 10, 0, 0, 808))  # Authentication failed.
            return
        try:
            for message in socket:
                wanted = json.loads(message)
                with self._joined:
                    self._feeds.setdefault(socket, set()).update(int(row["SecurityId"]) for row in wanted["InstrumentList"])
                    self.subscriptions += 1
                    self._joined.notify_all()
        finally:
            with self._lock:
                self._feeds.pop(socket, None)

    def _serve_updates(self, socket) -> None:
        login = json.loads(socket.recv(timeout=5)).get("LoginReq", {})
        if login.get("Token") != TOKEN:
            return
        with self._lock:
            self._listeners.add(socket)
        try:
            for _ in socket:
                pass
        finally:
            with self._lock:
                self._listeners.discard(socket)

    def wait_for_subscription(self, count: int, seconds: float) -> bool:
        with self._joined:
            return self._joined.wait_for(lambda: self.subscriptions >= count, seconds)

    def wait_for_reader(self, seconds: float) -> bool:
        with self._joined:
            return self._joined.wait_for(lambda: bool(self._feeds), seconds)

    def publish(self, trades: list[tuple[int, float, int]]) -> None:
        """Send trades as (security, price, epoch second), several packets to a message as Dhan does."""
        with self._lock:
            self._prices.update((security, price) for security, price, _ in trades)
            for row in self.book:
                self._match(row)
            for socket, wanted in list(self._feeds.items()):
                packets = [pack("<BHBIfI", 2, 16, 1, *trade) for trade in trades if trade[0] in wanted]
                if packets:
                    self._send(socket, b"".join(packets))

    def cut(self) -> None:
        """Drop the price connections without a goodbye, as a network fault does."""
        import socket as sockets
        with self._lock:
            broken = list(self._feeds)
            self._feeds.clear()
        for connection in broken:
            try:
                connection.socket.shutdown(sockets.SHUT_RDWR)
            except OSError:
                pass
