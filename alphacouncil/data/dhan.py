"""Read-only DhanHQ V2 daily candles and NSE equity ticker stream."""

from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import logging
from math import isfinite
import os
from struct import Struct
from threading import Lock
from time import monotonic, sleep, time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, OpenerDirector, ProxyHandler, Request, build_opener

from alphacouncil.data.provider import (
    DailyCandle,
    InvalidMarketData,
    MarketDataAccessError,
    MarketDataRateLimited,
    MarketDataUnavailable,
    StaleMarketData,
    TradeTick,
)

_API_URL = "https://api.dhan.co/v2"
_RENEW_URL = "https://api.dhan.co/v2/RenewToken"
_FEED_URL = "wss://api-feed.dhan.co"
_IST = timezone(timedelta(hours=5, minutes=30))
_IST_AHEAD = timedelta(hours=5, minutes=30)
_HISTORY_COLUMNS = ("timestamp", "open", "high", "low", "close", "volume")
_HEADER = Struct("<BHBI")
_TICKER = Struct("<BHBIfI")
_DISCONNECT = Struct("<BHBIH")
_TIMEOUT = 10
_MAX_SUBSCRIPTION = 100
_MAX_HISTORY_BYTES = 8 * 1024 * 1024
_MAX_MESSAGE_BYTES = 64 * 1024
_LOG = logging.getLogger(__name__)

# The WebSocket handshake carries credentials in its query string.
_WIRE_LOG = logging.Logger(f"{__name__}.wire", level=logging.CRITICAL + 1)
_WIRE_LOG.addHandler(logging.NullHandler())
_WIRE_LOG.propagate = False


def on_this_computer(address: str) -> bool:
    return urlsplit(address).hostname == "127.0.0.1"


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def opener(address: str) -> OpenerDirector:
    """Follow no redirects. A company proxy cannot reach this computer, so a local address goes around it."""
    return build_opener(_RejectRedirects(), *([ProxyHandler({})] if on_this_computer(address) else []))


def renew_token(client_id: str, token: str) -> str:
    """Exchange a working Dhan Web token for one that lasts another 24 hours. An expired token cannot be renewed."""
    request = Request(_RENEW_URL, headers={
        "access-token": token, "dhanClientId": client_id, "Accept": "application/json",
    })
    try:
        with opener(_RENEW_URL).open(request, timeout=_TIMEOUT) as response:
            answer = json.loads(response.read(65_536))
    except HTTPError as exc:
        exc.close()
        if exc.code == 429 or exc.code >= 500:
            raise MarketDataUnavailable(f"Dhan token renewal failed (HTTP {exc.code})") from None
        raise MarketDataAccessError(f"Dhan refused to renew the token (HTTP {exc.code})") from None
    except (URLError, OSError, HTTPException, ValueError, RecursionError):
        raise MarketDataUnavailable("Dhan token renewal did not return an answer") from None
    fresh = answer.get("accessToken") if isinstance(answer, dict) else None
    if not isinstance(fresh, str) or not fresh or any(not 33 <= ord(c) <= 126 for c in fresh):
        raise MarketDataAccessError("Dhan returned no renewed token")
    return fresh


def _retry_delay(header: str | None) -> float:
    if header:
        try:
            if header.isascii() and header.isdecimal():
                delay = float(header)
                return max(1.0, delay) if isfinite(delay) else 1.0
            return max(1.0, parsedate_to_datetime(header).timestamp() - time())
        except (OverflowError, OSError, ValueError):
            pass
    return 1.0


def _columns(payload: object) -> list[list]:
    if not isinstance(payload, dict):
        raise InvalidMarketData("Expected a Dhan historical data object")
    columns = [payload.get(name) for name in _HISTORY_COLUMNS]
    if not all(isinstance(column, list) for column in columns):
        raise InvalidMarketData("Dhan historical response is missing OHLCV arrays")
    if len({len(column) for column in columns}) != 1:
        raise InvalidMarketData("Dhan historical arrays have different lengths")
    return columns


def _seconds(timestamp: object) -> int:
    """Dhan documents the epoch as a number and has served whole seconds as decimals."""
    if type(timestamp) not in (int, float) or not 0 < timestamp < 2**40 or timestamp != int(timestamp):
        raise InvalidMarketData("Dhan candle timestamp must be positive Unix seconds")
    return int(timestamp)


def _minute_candles(payload: object, symbol: str, day: date, last: date) -> list[tuple[int, DailyCandle]]:
    result = []
    for raw, *values in zip(*_columns(payload)):
        timestamp = _seconds(raw)
        session = datetime.fromtimestamp(timestamp, _IST).date()
        if not day <= session <= last:
            continue
        if result and timestamp <= result[-1][0]:
            raise InvalidMarketData("Dhan minute candles are out of sequence")
        result.append((timestamp, DailyCandle(symbol, session, *values)))
    return result


def _candles(payload: object, symbol: str, start: date, end: date) -> list[DailyCandle]:
    previous = None
    result = []
    for timestamp, open_, high, low, close, volume in zip(*_columns(payload)):
        try:
            session = datetime.fromtimestamp(_seconds(timestamp), _IST).date()
            candle = DailyCandle(symbol, session, open_, high, low, close, volume)
        except (OverflowError, OSError, ValueError):
            raise InvalidMarketData("Dhan candle fields are out of range") from None
        if not start <= session < end or previous is not None and session <= previous:
            raise InvalidMarketData("Dhan candle dates are outside the range or out of sequence")
        result.append(candle)
        previous = session
    return result


def _packets(message: bytes | str) -> Iterator[bytes | str]:
    """Split one WebSocket message. Dhan can put several packets in it and fill the rest with zeros."""
    if not isinstance(message, bytes) or len(message) < _HEADER.size:
        yield message  # The decoder explains what is wrong with it.
        return
    start = 0
    while len(message) - start >= _HEADER.size:
        length = _HEADER.unpack_from(message, start)[1]
        if length < _HEADER.size:
            return  # Padding. A length of zero would never move on to the next packet.
        yield message[start:start + length]
        start += length


def _decode_tick(message: bytes | str, symbols: Mapping[int, str]) -> TradeTick | None:
    if not isinstance(message, bytes) or len(message) < _HEADER.size:
        raise InvalidMarketData("Invalid Dhan WebSocket header")
    code, length, segment, security_id = _HEADER.unpack_from(message)
    if length != len(message):
        raise InvalidMarketData("Dhan packet length does not match its header")
    if code == 50:
        if length != _DISCONNECT.size:
            raise InvalidMarketData("Invalid Dhan disconnect packet")
        reason = _DISCONNECT.unpack(message)[-1]
        if reason in (804, 806, 807, 808, 809, 810, 811, 812, 813, 814):
            raise MarketDataAccessError(f"Dhan rejected the market data session ({reason})")
        raise MarketDataUnavailable(f"Dhan closed the market data session ({reason})")
    if code != 2:  # Previous-close and other non-trade messages cannot refresh the feed.
        return None
    if length != _TICKER.size or segment != 1 or security_id not in symbols:
        raise InvalidMarketData("Unexpected Dhan ticker packet or instrument")
    *_, price, epoch = _TICKER.unpack(message)
    if epoch == 0:
        raise InvalidMarketData("Dhan ticker is missing a trade time")
    # A 4-byte price of 980.4 reads as 980.4000244, which would miss a stop at exactly 980.4. NSE prices are whole paise.
    return TradeTick(symbols[security_id], datetime.fromtimestamp(epoch, timezone.utc), round(price, 2))


class DhanMarketDataProvider:
    """Read-only provider for explicitly mapped NSE equity security IDs."""

    def __init__(
        self,
        security_ids: Mapping[str, int],
        *,
        client_id: str | None = None,
        access_token: str | None = None,
        stale_after: float = 30,
        reconnect_attempts: int = 4,
        history_requests_per_second: float = 4,
        local_copy: tuple[str, str] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """`local_copy` holds the HTTP and WebSocket address of alphacouncil.execution.local_dhan on this computer.

        `clock` gives the time in epoch seconds, for a rehearsal on recorded days.
        """
        self._api_url, self._feed_url = local_copy or (_API_URL, _FEED_URL)
        if local_copy and not all(on_this_computer(address) for address in local_copy):
            raise ValueError("A copy of Dhan must run on this computer")
        self._clock = clock or (lambda: time())
        self._ids = dict(security_ids)
        if not self._ids or any(
            not isinstance(symbol, str) or not symbol.strip()
            or type(security_id) is not int or not 0 < security_id < 2**31
            for symbol, security_id in self._ids.items()
        ) or len(set(self._ids.values())) != len(self._ids):
            raise ValueError("Provide unique positive Dhan security IDs for named NSE equities")
        if not isfinite(stale_after) or stale_after <= 0:
            raise ValueError("stale_after must be finite and positive")
        if type(reconnect_attempts) is not int or not 0 <= reconnect_attempts <= 10:
            raise ValueError("reconnect_attempts must be an integer from 0 to 10")
        if not 1 <= history_requests_per_second <= 5:
            raise ValueError("History request rate must be between 1 and 5 requests/second")

        self._client_id = os.getenv("DHAN_CLIENT_ID", "") if client_id is None else client_id
        self._access_token = os.getenv("DHAN_ACCESS_TOKEN", "") if access_token is None else access_token
        if any(not value or any(not 33 <= ord(c) <= 126 for c in value)
               for value in (self._client_id, self._access_token)):
            raise MarketDataAccessError("Set valid DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN for Dhan market data")
        self._stale_after = stale_after
        self._reconnect_attempts = reconnect_attempts
        self._history_spacing = 1 / history_requests_per_second
        self._history_lock = Lock()
        self._stream_lock = Lock()
        self._next_history_at = 0.0
        self._cooldown_until = 0.0
        self._http = opener(self._api_url)

    def history(self, symbol: str, start: date, end: date) -> list[DailyCandle]:
        if symbol not in self._ids:
            raise ValueError(f"Unknown Dhan symbol {symbol!r}")
        if type(start) is not date or type(end) is not date:
            raise ValueError("History requires date values")
        if not start < end <= datetime.now(_IST).date():
            raise ValueError("History requires a nonempty range ending at or before today's IST date")
        payload = {
            "securityId": str(self._ids[symbol]),
            "exchangeSegment": "NSE_EQ",
            "instrument": "EQUITY",
            "expiryCode": 0,
            "oi": False,
            "fromDate": start.isoformat(),
            "toDate": end.isoformat(),
        }
        return _candles(self._request_history(payload), symbol, start, end)

    def intraday(self, symbol: str, day: date, last: date, minutes: int = 5) -> list[tuple[int, DailyCandle]]:
        """Completed minute candles from `day` to `last`, both included, with their start time in epoch seconds."""
        if symbol not in self._ids:
            raise ValueError(f"Unknown Dhan symbol {symbol!r}")
        if minutes not in (1, 5, 15, 25, 60) or not timedelta(0) <= last - day < timedelta(days=89):
            raise ValueError("Dhan serves 1, 5, 15, 25 or 60 minute candles for up to 90 days per request")
        if last >= datetime.now(_IST).date():
            raise ValueError("Minute candles are recorded for completed sessions only")
        payload = self._request_history({
            "securityId": str(self._ids[symbol]), "exchangeSegment": "NSE_EQ", "instrument": "EQUITY",
            "interval": str(minutes), "oi": False,
            "fromDate": day.isoformat(), "toDate": (last + timedelta(days=1)).isoformat(),
        }, "/charts/intraday")
        return _minute_candles(payload, symbol, day, last)

    def _request_history(self, payload: dict, path: str = "/charts/historical") -> object:
        request = Request(
            self._api_url + path,
            data=json.dumps(payload).encode(),
            headers={
                "access-token": self._access_token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        with self._history_lock:
            now = monotonic()
            if now < self._cooldown_until:
                raise MarketDataRateLimited(self._cooldown_until - now)
            if now < self._next_history_at:
                sleep(self._next_history_at - now)
            self._next_history_at = monotonic() + self._history_spacing
            try:
                with self._http.open(request, timeout=_TIMEOUT) as response:
                    body = response.read(_MAX_HISTORY_BYTES + 1)
            except HTTPError as exc:
                with exc:
                    status, retry_after = exc.code, exc.headers.get("Retry-After")
                    try:
                        self._check_history_error(json.loads(exc.read(4096)), retry_after)
                    except (ValueError, RecursionError, OSError, HTTPException):
                        pass
                if status == 429:
                    self._rate_limited(retry_after)
                if status in (401, 403):
                    raise MarketDataAccessError(f"Dhan history access denied (HTTP {status})") from None
                raise MarketDataUnavailable(f"Dhan historical request failed (HTTP {status})") from None
            except (URLError, OSError, HTTPException):
                raise MarketDataUnavailable("Dhan historical connection failed") from None
            if len(body) > _MAX_HISTORY_BYTES:
                raise InvalidMarketData("Dhan historical response exceeded the size limit")
            try:
                result = json.loads(body)
            except (ValueError, RecursionError):
                raise InvalidMarketData("Dhan historical response is not valid JSON") from None
            self._check_history_error(result)
            return result

    def _check_history_error(self, result: object, retry_after: str | None = None) -> None:
        if not isinstance(result, dict):
            return
        code = result.get("errorCode")
        if code in ("DH-904", "805", 805):
            self._rate_limited(retry_after)
        if code in ("DH-901", "DH-902", "DH-903", "DH-911"):
            raise MarketDataAccessError(f"Dhan denied historical data access ({code})") from None

    def _rate_limited(self, retry_after: str | None) -> None:
        delay = _retry_delay(retry_after)
        self._cooldown_until = monotonic() + delay
        raise MarketDataRateLimited(delay) from None

    @contextmanager
    def _open_stream(self):
        try:
            from websockets.exceptions import InvalidStatus, WebSocketException
            from websockets.sync.client import connect
        except ImportError:
            raise MarketDataAccessError("Install alpha-council[dhan] for Dhan streaming") from None
        query = urlencode({
            "version": 2, "token": self._access_token, "clientId": self._client_id, "authType": 2,
        })
        try:
            with connect(
                f"{self._feed_url}?{query}", open_timeout=_TIMEOUT, close_timeout=2,
                max_size=_MAX_MESSAGE_BYTES, logger=_WIRE_LOG,
                proxy=None if on_this_computer(self._feed_url) else True,
            ) as socket:
                yield socket
        except InvalidStatus as exc:
            status = exc.response.status_code
            if 400 <= status < 500 and status not in (408, 429):
                raise MarketDataAccessError(f"Dhan stream rejected (HTTP {status})") from None
            raise MarketDataUnavailable(f"Dhan stream connection failed (HTTP {status})") from None
        except (OSError, WebSocketException):
            raise MarketDataUnavailable("Dhan stream connection failed") from None

    def stream(self, symbols: Sequence[str]) -> Generator[TradeTick, None, None]:
        if isinstance(symbols, str):
            raise ValueError("Pass a sequence of symbols to subscribe")
        names = tuple(dict.fromkeys(symbols))
        if not 1 <= len(names) <= _MAX_SUBSCRIPTION or any(s not in self._ids for s in names):
            raise ValueError("Subscribe to 1–100 configured Dhan symbols")
        by_id = {self._ids[symbol]: symbol for symbol in names}
        subscription = json.dumps({
            "RequestCode": 15,
            "InstrumentCount": len(by_id),
            "InstrumentList": [
                {"ExchangeSegment": "NSE_EQ", "SecurityId": str(security_id)} for security_id in by_id
            ],
        })
        previous: dict[str, TradeTick] = {}
        failures = 0
        if not self._stream_lock.acquire(blocking=False):
            raise MarketDataUnavailable("A Dhan stream is already active on this provider")
        try:
            while True:
                try:
                    with self._open_stream() as socket:
                        socket.send(subscription)
                        for tick in self._fresh_ticks(socket, by_id, previous):
                            failures = 0
                            yield tick
                except MarketDataUnavailable as exc:
                    if failures >= self._reconnect_attempts:
                        raise
                    delay = min(2 ** failures, 8)
                    failures += 1
                    _LOG.warning("Dhan stream reconnecting in %ss (%s)", delay, exc)
                    sleep(delay)
        finally:
            self._stream_lock.release()

    def _fresh_ticks(
        self, socket, by_id: Mapping[int, str], previous: dict[str, TradeTick],
    ) -> Generator[TradeTick, None, None]:
        # One quiet stock is normal. Silence across the whole subscription means a dead feed.
        silent = f"No fresh Dhan trade for any of {len(by_id)} subscribed symbols"
        deadline = monotonic() + self._stale_after
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise StaleMarketData(silent)
            try:
                message = socket.recv(timeout=remaining)
            except TimeoutError:
                raise StaleMarketData(silent) from None
            if monotonic() >= deadline:
                raise StaleMarketData(silent)
            for packet in _packets(message):
                try:
                    tick = _decode_tick(packet, by_id)
                except InvalidMarketData:
                    continue
                if tick is None:
                    continue
                age = self._clock() - tick.timestamp.timestamp()
                if -2 <= age + _IST_AHEAD.total_seconds() < self._stale_after:
                    # Dhan wrote trade times as India clock time until 20 November 2026, and as UTC since then.
                    # No trade can be 5.5 hours in the future, so the two cannot be confused.
                    tick = replace(tick, timestamp=tick.timestamp - _IST_AHEAD)
                    age += _IST_AHEAD.total_seconds()
                if not -2 <= age < self._stale_after:
                    continue
                last = previous.get(tick.symbol)
                if last is not None and (tick == last or tick.timestamp < last.timestamp):
                    continue
                previous[tick.symbol] = tick
                deadline = max(deadline, monotonic() + self._stale_after - max(age, 0))
                yield tick
