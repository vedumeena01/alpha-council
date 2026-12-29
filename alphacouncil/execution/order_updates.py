"""Dhan's live order updates.

An update is only a signal to read the order book again. The book stays the one source of status and fills, so a lost,
repeated or wrong update can delay the engine but never change its share count.
"""

from collections.abc import Callable
import json
import logging
from threading import Event, Thread

from alphacouncil.data.dhan import on_this_computer

_LOG = logging.getLogger(__name__)
# The login message carries the token, so the library must not log it.
_WIRE_LOG = logging.Logger(f"{__name__}.wire", level=logging.CRITICAL + 1)
_WIRE_LOG.addHandler(logging.NullHandler())


def changed_order(message: bytes | str) -> str | None:
    """The correlation ID in an update. Dhan's documents write CorrelationId, and its socket sends correlationId."""
    try:
        update = json.loads(message)
        if update.get("Type") != "order_alert":
            return None
        data = {str(key).lower(): value for key, value in update["Data"].items()}
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return None
    return data.get("correlationid") if isinstance(data.get("correlationid"), str) else None


class OrderUpdates:
    """Listen on a background thread and report each changed order. It reconnects until it is closed."""

    def __init__(self, address: str, client_id: str, token: str, changed: Callable[[str], None]):
        if not on_this_computer(address):
            raise ValueError("Order updates have only been tried on a copy of Dhan on this computer")
        self._address = address
        self._login = json.dumps({
            "LoginReq": {"MsgCode": 42, "ClientId": client_id, "Token": token}, "UserType": "SELF"})
        self._changed = changed
        self._stop = Event()
        self.connected = Event()
        self._thread = Thread(target=self._run, daemon=True, name="order-updates")
        self._thread.start()

    def _run(self) -> None:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect
        wait = 1
        while not self._stop.is_set():
            try:
                with connect(self._address, open_timeout=10, close_timeout=2, logger=_WIRE_LOG, proxy=None) as socket:
                    socket.send(self._login)
                    self.connected.set()
                    while not self._stop.is_set():
                        try:
                            order = changed_order(socket.recv(timeout=0.5))
                        except TimeoutError:
                            continue
                        wait = 1
                        if order:
                            self._changed(order)
            except (OSError, WebSocketException):
                _LOG.warning("Order updates reconnecting in %ss", wait)
            self.connected.clear()
            self._stop.wait(wait)
            wait = min(wait * 2, 30)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
