"""Deterministic protocol fixtures. No Dhan credentials or network required."""

from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from email.message import Message
from io import BytesIO
import json
from struct import pack
from urllib.error import HTTPError

import pytest

from alphacouncil.data import dhan
from alphacouncil.data.provider import (
    DailyCandle,
    InvalidMarketData,
    MarketDataAccessError,
    MarketDataRateLimited,
    MarketDataUnavailable,
    StaleMarketData,
    TradeTick,
)

START = date(2025, 1, 2)
END = date(2025, 1, 4)
CANDLE_EPOCH = int(datetime(2025, 1, 1, 18, 30, tzinfo=timezone.utc).timestamp())
TRADE_EPOCH = 1_735_790_000


class Clock:
    elapsed = 0.0

    def __init__(self):
        self.sleeps = []

    def sleep(self, duration):
        self.sleeps.append(duration)
        self.elapsed += duration


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(dhan, "monotonic", lambda: clock.elapsed)
    monkeypatch.setattr(dhan, "time", lambda: TRADE_EPOCH + clock.elapsed)
    monkeypatch.setattr(dhan, "sleep", clock.sleep)
    return clock


@pytest.fixture
def provider(clock):
    return dhan.DhanMarketDataProvider(
        {"INFY": 1594, "TCS": 11536}, client_id="local-fixture", access_token="local-fixture",
        stale_after=5, reconnect_attempts=2,
    )


@pytest.fixture
def candles():
    return {
        "timestamp": [CANDLE_EPOCH, CANDLE_EPOCH + 86_400],
        "open": [100, 101], "high": [105, 106], "low": [99, 100],
        "close": [102, 104], "volume": [20, 0],
    }


def stub_history(monkeypatch, provider, *responses):
    responses = iter(responses)
    requests = []

    def open_(request, *, timeout):
        requests.append((request, timeout))
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return BytesIO(response if isinstance(response, bytes) else json.dumps(response).encode())

    monkeypatch.setattr(provider._http, "open", open_)
    return requests


def test_history_converts_ist_session_dates_and_spaces_requests(monkeypatch, provider, clock, candles):
    requests = stub_history(monkeypatch, provider, candles, {column: [] for column in candles})
    assert provider.history("INFY", START, END) == [
        DailyCandle("INFY", date(2025, 1, 2), 100, 105, 99, 102, 20),
        DailyCandle("INFY", date(2025, 1, 3), 101, 106, 100, 104, 0),
    ]
    assert provider.history("TCS", START, END) == []
    assert clock.sleeps == [0.25]
    request, timeout = requests[0]
    assert request.full_url == "https://api.dhan.co/v2/charts/historical"
    assert request.get_method() == "POST"
    assert request.get_header("Access-token") == "local-fixture"
    assert timeout == 10
    assert json.loads(request.data) == {
        "securityId": "1594", "exchangeSegment": "NSE_EQ", "instrument": "EQUITY",
        "fromDate": "2025-01-02", "toDate": "2025-01-04", "expiryCode": 0, "oi": False,
    }


@pytest.mark.parametrize("column,values", [
    ("open", None), ("volume", [20]), ("volume", [20, -1]), ("volume", [20, True]),
    ("open", [100, "101"]), ("high", [105, 103]), ("close", [102, float("nan")]),
    ("low", [99, 0]), ("timestamp", [CANDLE_EPOCH, CANDLE_EPOCH]),
    ("timestamp", [CANDLE_EPOCH + 86_400, CANDLE_EPOCH]),
    ("timestamp", [CANDLE_EPOCH, CANDLE_EPOCH + 2 * 86_400]),
])
def test_history_rejects_bad_payload(monkeypatch, provider, candles, column, values):
    candles[column] = values
    stub_history(monkeypatch, provider, candles)
    with pytest.raises(InvalidMarketData):
        provider.history("INFY", START, END)


def test_history_rejects_unknown_symbol_and_unfinished_session(monkeypatch, provider):
    requests = stub_history(monkeypatch, provider)
    with pytest.raises(ValueError, match="Unknown"):
        provider.history("ABSENT", START, END)
    with pytest.raises(ValueError, match="range"):
        provider.history("INFY", START, date.max)
    assert requests == []


def test_history_enforces_server_cooldown(monkeypatch, provider, clock, candles):
    headers = Message()
    headers["Retry-After"] = "3"
    limited = HTTPError("https://api.dhan.co", 429, "rate limit", headers, BytesIO(b"{}"))
    requests = stub_history(monkeypatch, provider, limited, candles)
    with pytest.raises(MarketDataRateLimited) as error:
        provider.history("INFY", START, END)
    assert error.value.retry_after == 3
    with pytest.raises(MarketDataRateLimited):
        provider.history("TCS", START, END)
    assert len(requests) == 1
    clock.elapsed = 3
    assert len(provider.history("TCS", START, END)) == 2


@pytest.mark.parametrize("status,body,error", [
    (400, b'{"errorCode":"DH-904"}', MarketDataRateLimited),
    (400, b'{"errorCode":"DH-901"}', MarketDataAccessError),
    (403, b"", MarketDataAccessError),
    (503, b"", MarketDataUnavailable),
])
def test_history_classifies_http_errors(monkeypatch, provider, status, body, error):
    response = HTTPError("https://api.dhan.co", status, "local-fixture", Message(), BytesIO(body))
    stub_history(monkeypatch, provider, response)
    with pytest.raises(error) as caught:
        provider.history("INFY", START, END)
    assert "local-fixture" not in str(caught.value)


def packet(epoch=TRADE_EPOCH, price=101.5, *, segment=1, security_id=1594, code=2, length=16):
    return pack("<BHBIfI", code, length, segment, security_id, price, epoch)


class Socket:
    def __init__(self, clock, *messages):
        self.clock = clock
        self.messages = iter(messages)
        self.sent = []
        self.closed = False

    def send(self, message):
        self.sent.append(json.loads(message))

    def recv(self, *, timeout):
        item = next(self.messages, (timeout, None))
        delay, message = item if isinstance(item, tuple) else (0, item)
        self.clock.elapsed += min(timeout, delay)
        if delay >= timeout:
            raise TimeoutError
        return message


def stub_sockets(monkeypatch, provider, *sockets):
    sockets = iter(sockets)

    @contextmanager
    def open_():
        socket = next(sockets)
        try:
            yield socket
        finally:
            socket.closed = True

    monkeypatch.setattr(provider, "_open_stream", open_)


def test_stream_filters_invalid_stale_and_unsubscribed_packets(monkeypatch, provider, clock):
    socket = Socket(
        clock, b"bad", packet(length=15), packet(code=6), packet(segment=2),
        packet(security_id=11536), packet(epoch=0), packet(epoch=TRADE_EPOCH - 6),
        packet(epoch=TRADE_EPOCH + 3), packet(price=float("inf")), packet(price=0),
        packet(), packet(), packet(epoch=TRADE_EPOCH - 1), packet(price=102),
    )
    stub_sockets(monkeypatch, provider, socket)
    with closing(provider.stream(["INFY"])) as stream:
        assert next(stream) == TradeTick(
            "INFY", datetime.fromtimestamp(TRADE_EPOCH, timezone.utc), 101.5,
        )
        assert next(stream).price == 102
    assert socket.sent == [{
        "RequestCode": 15, "InstrumentCount": 1,
        "InstrumentList": [{"ExchangeSegment": "NSE_EQ", "SecurityId": "1594"}],
    }]
    assert socket.closed


def test_quiet_symbol_keeps_the_stream_and_total_silence_resubscribes(monkeypatch, provider, clock):
    # TCS never trades on the first socket. The stream lives until INFY goes quiet too.
    first = Socket(clock, packet(), (4, packet(TRADE_EPOCH + 4)))
    second = Socket(clock, packet(TRADE_EPOCH + 4), packet(TRADE_EPOCH + 10, security_id=11536))
    stub_sockets(monkeypatch, provider, first, second)
    with closing(provider.stream(["INFY", "TCS"])) as stream:
        assert [next(stream).symbol for _ in range(3)] == ["INFY", "INFY", "TCS"]
    assert first.closed and second.closed
    assert second.sent == first.sent
    assert clock.sleeps == [1]


def test_stream_bounds_silence_retries(monkeypatch, provider, clock):
    sockets = [Socket(clock) for _ in range(3)]
    stub_sockets(monkeypatch, provider, *sockets)
    with pytest.raises(StaleMarketData, match="any of 1 subscribed"):
        next(provider.stream(["INFY"]))
    assert clock.sleeps == [1, 2]
    assert all(socket.closed for socket in sockets)


def test_stream_does_not_retry_expired_token(monkeypatch, provider, clock):
    socket = Socket(clock, pack("<BHBIH", 50, 10, 0, 0, 807))
    stub_sockets(monkeypatch, provider, socket)
    with pytest.raises(MarketDataAccessError, match="807"):
        next(provider.stream(["INFY"]))
    assert clock.sleeps == []
    assert socket.closed


def test_stream_handles_transport_failure_and_redacts_url(monkeypatch, provider, clock, caplog):
    client = pytest.importorskip("websockets.sync.client")
    attempts = []

    def fail(url, **kwargs):
        attempts.append((url, kwargs))
        raise OSError(f"Could not connect to {url}")

    monkeypatch.setattr(client, "connect", fail)
    with pytest.raises(MarketDataUnavailable) as caught:
        next(provider.stream(["INFY"]))
    assert len(attempts) == 3
    url, options = attempts[0]
    assert url == "wss://api-feed.dhan.co?version=2&token=local-fixture&clientId=local-fixture&authType=2"
    assert options["open_timeout"] == 10
    assert clock.sleeps == [1, 2]
    assert "local-fixture" not in str(caught.value)
    assert "local-fixture" not in caplog.text


def test_intraday_keeps_requested_sessions_and_uses_the_minute_endpoint(monkeypatch, provider, candles):
    first = int(datetime(2026, 11, 13, 9, 15, tzinfo=dhan._IST).timestamp())
    payload = candles | {"timestamp": [first + 300 * n for n in range(len(candles["timestamp"]))], "open_interest": [0]}
    payload["timestamp"][-1] = first + 3 * 86400  # Dhan's end date may be included in the answer.
    requests = stub_history(monkeypatch, provider, payload)
    bars = provider.intraday("INFY", date(2026, 11, 13), date(2026, 11, 13), 5)
    assert [epoch for epoch, _ in bars] == payload["timestamp"][:-1]
    assert requests[0][0].full_url == "https://api.dhan.co/v2/charts/intraday"
    body = json.loads(requests[0][0].data)
    assert (body["interval"], body["fromDate"], body["toDate"]) == ("5", "2026-11-13", "2026-11-14")


@pytest.mark.parametrize("first, last, minutes", [
    (date(2026, 11, 13), date(2026, 11, 13), 7), (date(2026, 11, 13), date(2026, 11, 12), 5),
    (date(2026, 1, 1), date(2026, 11, 13), 5), (date(2099, 1, 1), date(2099, 1, 2), 5),
])
def test_intraday_rejects_ranges_dhan_does_not_serve(provider, first, last, minutes):
    with pytest.raises(ValueError):
        provider.intraday("INFY", first, last, minutes)
