"""Failures that other people reported, tried on this engine.

Each case names its public report. The reports come from Dhan's own Python client, OpenAlgo, Freqtrade,
NautilusTrader, the MadeForTrade forum and the SEC. The cases copy the situation, not the reporter's code.
"""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from email.message import Message
from io import BytesIO
import json
from struct import pack
from urllib.error import HTTPError, URLError

import pytest

from alphacouncil.data import dhan
from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import DailyCandle, InvalidMarketData, MarketDataAccessError, MarketDataError
from alphacouncil.execution.broker_book import BrokerBlocked, BrokerBook
from alphacouncil.execution.dhan_orders import BrokerError, OrderStateUnknown, SandboxBroker, limit_request
from alphacouncil.execution.order_gate import GateLimits, LastPrice, OrderGate
from alphacouncil.execution.simulated_dhan import SimulatedDhan
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.instruments import check_instruments
from alphacouncil.live.runtime import load_symbol

NOW = datetime(2026, 12, 29, 5, tzinfo=timezone.utc)
EPOCH = int(NOW.timestamp())
IDS = {"INFY": 1594, "TCS": 11536}
MIDNIGHT_IST = int(datetime(2026, 12, 27, 18, 30, tzinfo=timezone.utc).timestamp())


def ticker(price: float, security: int = 1594, epoch: int = EPOCH) -> bytes:
    return pack("<BHBIfI", 2, 16, 1, security, price, epoch)


class Socket:
    def __init__(self, *messages: bytes):
        self.messages = list(messages)

    def recv(self, *, timeout: float) -> bytes:
        if not self.messages:
            raise TimeoutError
        return self.messages.pop(0)


def read(monkeypatch, *messages: bytes) -> list[tuple[str, float, datetime]]:
    """Every price that the engine accepts from these WebSocket messages."""
    monkeypatch.setattr(dhan, "time", lambda: float(EPOCH))
    provider = DhanMarketDataProvider(IDS, client_id="1", access_token="local")
    ticks = provider._fresh_ticks(Socket(*messages), {number: name for name, number in IDS.items()}, {})
    found = []
    try:
        for tick in ticks:
            found.append((tick.symbol, round(tick.price, 2), tick.timestamp))
    except dhan.StaleMarketData:
        return found


# ---- Live prices

def test_a_price_equal_to_the_stop_is_not_read_as_slightly_above_it(monkeypatch):
    """Found while building the local copy of Dhan: prices arrive as 4-byte numbers, so 980.4 became 980.4000244."""
    monkeypatch.setattr(dhan, "time", lambda: float(EPOCH))
    provider = DhanMarketDataProvider(IDS, client_id="1", access_token="local")
    assert next(provider._fresh_ticks(Socket(ticker(980.4)), {1594: "INFY"}, {})).price == 980.4


def test_two_packets_in_one_message_are_both_read(monkeypatch):
    """https://github.com/marketcalls/openalgo/issues/2502"""
    assert read(monkeypatch, ticker(1500) + ticker(4000, 11536)) == [("INFY", 1500, NOW), ("TCS", 4000, NOW)]


def test_zero_padding_after_a_packet_does_not_freeze_the_feed(monkeypatch):
    """https://github.com/marketcalls/openalgo/issues/2502"""
    assert read(monkeypatch, ticker(1500) + bytes(12), bytes(8), ticker(1501)) == [("INFY", 1500, NOW), ("INFY", 1501, NOW)]


def test_a_cut_packet_does_not_lose_the_one_before_it(monkeypatch):
    """https://github.com/marketcalls/openalgo/issues/2502"""
    assert read(monkeypatch, ticker(1500) + ticker(4000, 11536)[:11]) == [("INFY", 1500, NOW)]


def test_trade_times_written_in_india_time_are_understood(monkeypatch):
    """https://madefortrade.in/t/96167: the time base changed on 20 November 2026 without a notice in the documents."""
    assert read(monkeypatch, ticker(1500, epoch=EPOCH + 19_800)) == [("INFY", 1500, NOW)]


def test_an_old_price_is_not_taken_for_a_fresh_one_in_either_time_base(monkeypatch):
    """https://madefortrade.in/t/96167"""
    assert read(monkeypatch, *(ticker(1500, epoch=EPOCH + base - 60) for base in (0, 19_800))) == []


def test_a_disconnect_notice_behind_a_price_is_seen(monkeypatch):
    """https://github.com/dhan-oss/DhanHQ-py/issues/164"""
    with pytest.raises(MarketDataAccessError, match="807"):
        read(monkeypatch, ticker(1500) + pack("<BHBIH", 50, 10, 0, 0, 807))


# ---- Daily candles

def history(monkeypatch, body: object) -> list:
    class Reply(BytesIO):
        pass

    provider = DhanMarketDataProvider(IDS, client_id="1", access_token="local")
    monkeypatch.setattr(provider._http, "open", lambda *_, **__: Reply(json.dumps(body).encode()))
    return provider.history("INFY", date(2026, 12, 20), date(2026, 12, 29))


def candle(**change) -> dict:
    row = {"timestamp": MIDNIGHT_IST, "open": 100, "high": 104, "low": 98, "close": 103, "volume": 10} | change
    return {name: [value] for name, value in row.items()}


def test_whole_seconds_sent_as_decimals_are_accepted(monkeypatch):
    """https://github.com/dhan-oss/DhanHQ-py/issues/142: Dhan has served whole seconds as decimals."""
    assert [c.session for c in history(monkeypatch, candle(timestamp=float(MIDNIGHT_IST)))] == [date(2026, 12, 28)]


@pytest.mark.parametrize("body", [
    None, {name: None for name in candle()}, {"status": "success", "data": []},
])
def test_an_empty_answer_is_an_error_and_not_a_quiet_stock(monkeypatch, body):
    """https://github.com/dhan-oss/DhanHQ-py/issues/142 and https://github.com/marketcalls/openalgo/issues/1765"""
    with pytest.raises(InvalidMarketData):
        history(monkeypatch, body)


@pytest.mark.parametrize("change", [{"close": 97}, {"open": 0}, {"high": None}])
def test_an_impossible_candle_is_refused(monkeypatch, change):
    """https://github.com/marketcalls/openalgo/issues/2805"""
    with pytest.raises(InvalidMarketData):
        history(monkeypatch, candle(**change))


def test_a_missing_last_day_stops_that_stock():
    """https://github.com/dhan-oss/DhanHQ-py/issues/182 and https://github.com/marketcalls/openalgo/issues/1765"""
    first, config = date(2025, 1, 1), LivePaperConfig(security_ids=IDS)
    candles = [DailyCandle("INFY", first + timedelta(days=n), 100, 101, 99, 100, 1000) for n in range(400)]
    assert load_symbol(candles, config, "INFY", candles[-1].session)[2] is not None
    with pytest.raises(MarketDataError):
        load_symbol(candles[:-1], config, "INFY", candles[-1].session)


def test_a_warrant_with_the_same_name_is_not_traded():
    """https://github.com/marketcalls/openalgo/issues/1930"""
    lines = [
        "SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_SMST_SECURITY_ID,SEM_TRADING_SYMBOL,SEM_TICK_SIZE,SEM_SERIES",
        "NSE,E,1594,INFY,5,W1", "NSE,E,11536,TCS,10,EQ",
    ]
    assert "INFY" in " ".join(check_instruments(lines, IDS)["problems"])


# ---- Orders

@pytest.fixture
def rig(tmp_path):
    broker, clock = SimulatedDhan(), [NOW]
    gate = OrderGate(GateLimits(max_order_value=20_000), lambda _: LastPrice(1500, clock[0]), lambda: False)
    with closing(BrokerBook(tmp_path / "orders.db", broker, gate, lambda: clock[0])) as book:
        book.sync()
        yield broker, clock, book


def order(number: int = 1, shares: int = 10, security: int = 1594) -> dict:
    return limit_request(f"AC-20261229-{number}", "BUY", security, "1", shares, 1500)


def test_a_timeout_never_sends_the_order_twice(rig):
    """https://github.com/dhan-oss/DhanHQ-py/issues/186"""
    broker, _, book = rig
    broker.failure = OrderStateUnknown("timeout")
    assert book.place(order()).status == "UNKNOWN"
    assert book.place(order()).status == "UNKNOWN"
    with pytest.raises(BrokerBlocked):
        book.place(order(2))
    assert broker.sent == 1
    assert book.sync() == [] and book.order("AC-20261229-1").status == "OPEN"


def test_an_open_order_missing_from_the_list_blocks_new_ones(rig):
    """https://github.com/dhan-oss/DhanHQ-py/issues/180"""
    broker, _, book = rig
    book.place(order())
    hidden = broker.book.pop()
    assert book.sync()
    with pytest.raises(BrokerBlocked):
        book.place(order(2))
    broker.book.append(hidden)
    assert book.sync() == []


def test_an_order_that_filled_while_it_was_cancelled_keeps_its_shares(rig):
    """https://github.com/freqtrade/freqtrade/issues/1858 and https://github.com/freqtrade/freqtrade/issues/3647"""
    broker, _, book = rig
    book.place(order())
    book.cancel("AC-20261229-1")
    broker.fill(0, 10, 1500, "TRADED")
    assert book.sync() == [] and book.shares() == {1594: 10}


def test_a_fill_that_arrives_after_the_cancellation_is_counted(rig):
    """https://github.com/freqtrade/freqtrade/issues/1858"""
    broker, _, book = rig
    book.place(order())
    book.cancel("AC-20261229-1")
    assert book.sync() == [] and book.shares() == {}
    broker.fill(0, 4, 1500, "CANCELLED")
    assert book.sync() == [] and book.shares() == {1594: 4}


def test_an_expired_order_leaves_no_ghost_shares(rig):
    """https://github.com/freqtrade/freqtrade/issues/9128 and https://github.com/freqtrade/freqtrade/issues/5482"""
    broker, _, book = rig
    book.place(order())
    broker.fill(0, 0, 0, "EXPIRED")
    assert book.sync() == [] and book.shares() == {}


def test_reading_the_same_fill_again_does_not_count_it_twice(rig):
    """https://github.com/nautechsystems/nautilus_trader/issues/5874"""
    broker, _, book = rig
    book.place(order())
    broker.fill(0, 10, 1500, "TRADED")
    for _ in range(3):
        assert book.sync() == []
    assert book.shares() == {1594: 10}


@pytest.mark.parametrize(("filled", "status"), [(0, "TRADED"), (11, "TRADED")])
def test_a_fill_that_cannot_be_true_blocks_new_orders(rig, filled, status):
    """https://github.com/nautechsystems/nautilus_trader/issues/4957 and https://github.com/nautechsystems/nautilus_trader/issues/5939"""
    broker, _, book = rig
    book.place(order())
    broker.book[0].update(filledQty=filled, averageTradedPrice=1500 if filled else 0, orderStatus=status)
    assert book.sync()
    with pytest.raises(BrokerBlocked):
        book.place(order(2))


def test_many_small_orders_cannot_spend_more_than_the_account(tmp_path):
    """https://www.sec.gov/news/press-release/2013-222: Knight Capital had no limit on the total."""
    broker, clock = SimulatedDhan(), [NOW]
    gate = OrderGate(
        GateLimits(max_order_value=20_000, max_day_value=100_000), lambda _: LastPrice(1500, clock[0]), lambda: False)
    with closing(BrokerBook(tmp_path / "orders.db", broker, gate, lambda: clock[0])) as book:
        for number in range(20):
            clock[0] += timedelta(seconds=5)
            book.sync()
            try:
                book.place(order(number, 10, 1000 + number))
            except BrokerBlocked:
                pass
    assert broker.sent == 6  # Each is worth ₹15,000.


def test_a_share_that_gained_can_be_sold_but_never_more_than_was_bought(tmp_path):
    """Found in our own review: a limit in rupees refused to sell a holding that had more than doubled."""
    broker, clock, price = SimulatedDhan(), [NOW], [1000]
    gate = OrderGate(GateLimits(max_order_value=20_000), lambda _: LastPrice(price[0], clock[0]), lambda: False)
    with closing(BrokerBook(tmp_path / "orders.db", broker, gate, lambda: clock[0])) as book:
        book.sync()
        book.place(limit_request("AC-20261229-1", "BUY", 1594, "1", 20, 1000))
        broker.fill(0, 20, 1000, "TRADED")
        assert book.sync() == []
        price[0] = 2100
        with pytest.raises(BrokerBlocked, match="21 shares, and the engine has 20"):
            book.place(limit_request("AC-20261229-2", "SELL", 1594, "1", 21, 2100))
        assert book.place(limit_request("AC-20261229-3", "SELL", 1594, "1", 20, 2100)).status == "OPEN"
        with pytest.raises(BrokerBlocked, match="the engine has 0"):  # The first sale is still open.
            book.place(limit_request("AC-20261229-4", "SELL", 1594, "1", 20, 2100))


# ---- Holdings

def sandbox(monkeypatch, answers: dict) -> SandboxBroker:
    broker = SandboxBroker("1", "token")

    def open_(request, *, timeout):
        answer = answers[request.full_url.rsplit("/", 1)[-1]]
        if isinstance(answer, Exception):
            raise answer
        return closing(BytesIO(json.dumps(answer).encode()))

    monkeypatch.setattr(broker._http, "open", open_)
    return broker


def refusal(status: int, code: str, message: str = "") -> HTTPError:
    body = {"errorType": "HOLDING_ERROR", "errorCode": code, "errorMessage": message}
    return HTTPError("u", status, "", Message(), BytesIO(json.dumps(body).encode()))


def test_an_account_without_shares_is_not_a_failure(monkeypatch):
    """OpenAlgo's Dhan code: broker/dhan/mapping/order_data.py. Dhan answers an empty account with error DH-1111."""
    broker = sandbox(monkeypatch, {"holdings": refusal(500, "DH-1111", "No holdings available"), "positions": []})
    assert broker.reconcile({}) == []


@pytest.mark.parametrize("answer", [refusal(429, "DH-904"), refusal(500, "DH-908"), refusal(401, "DH-901"), URLError("x"), None, {}])
def test_a_failed_read_is_never_an_empty_account(monkeypatch, answer):
    """https://github.com/marketcalls/openalgo/issues/2970 and https://github.com/nautechsystems/nautilus_trader/issues/4729"""
    broker = sandbox(monkeypatch, {"holdings": answer, "positions": []})
    with pytest.raises(BrokerError):
        broker.reconcile({1594: 10})
