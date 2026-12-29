"""The engine against the local copy of Dhan, over real connections on this computer."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from queue import Queue
import socket
import sys
from threading import Event

from fastapi.testclient import TestClient
import pytest

pytest.importorskip("websockets")

from alphacouncil.api.app import create_app
from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import DailyCandle, MarketDataAccessError, TradeTick
from alphacouncil.execution.dhan_orders import BrokerError, SandboxBroker, limit_request
from alphacouncil.execution.local_dhan import CLIENT_ID, TOKEN, LocalDhan
from alphacouncil.execution.order_updates import OrderUpdates, changed_order
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live import files
from alphacouncil.live.rehearsal import Rehearsal, rehearse
from alphacouncil.live.replay import load_market
from alphacouncil.live.runtime import TickReceived
from alphacouncil.live.store import LiveStore

ROOT = Path(__file__).resolve().parent.parent
CONFIG = LivePaperConfig.load(ROOT / "config" / "recorded-demo.json")


@pytest.fixture
def dhan():
    with closing(LocalDhan({1594: [DailyCandle("INFY", date(2026, 10, 5), 100, 110, 90, 105, 1000)]})) as copy:
        yield copy


def order(side="BUY", price=100.0, number=1):
    return limit_request(f"AC-20261005-{number}", side, 1594, CLIENT_ID, 5, price)


def test_ten_recorded_days_agree_on_both_sides(tmp_path):
    out = tmp_path / "rehearsal.json"
    market = load_market(ROOT / "alphacouncil/data/real_cache", CONFIG.security_ids)
    with closing(LiveStore(tmp_path / "account.sqlite3", CONFIG)) as store:
        result = rehearse(market, store, CONFIG, 10, tmp_path, out, 0, Event())
    assert result["finished"] and result["days_matched"] == result["sessions"] == 10 and not result["days_different"]
    assert result["cuts"] == 1 and result["prices"] > 100
    assert result["fills"] == result["orders"] == result["updates"]
    assert [stop["ok"] for stop in result["stops"]] == [True, True]
    view = TestClient(create_app(live_db_path=str(tmp_path / "account.sqlite3"), rehearsal_path=str(out))).get("/api/dhan").json()
    assert view["rehearsal"]["days_matched"] == 10 and view["sent"] is False
    other = TestClient(create_app(live_db_path=str(tmp_path / "other.sqlite3"), rehearsal_path=str(out))).get("/api/dhan").json()
    assert other["rehearsal"] is None  # The result of an earlier run is not this account's.


def test_a_share_difference_is_counted(tmp_path):
    market = load_market(ROOT / "alphacouncil/data/real_cache", CONFIG.security_ids)
    with closing(LiveStore(tmp_path / "account.sqlite3", CONFIG)) as store, closing(
        Rehearsal(market, store, CONFIG, 2, tmp_path, tmp_path / "out.json")
    ) as show:
        show.copy.held[1594] = 7
        show._compare()
        assert (show.counts["days_matched"], show.counts["days_different"]) == (0, 1)


@pytest.fixture
def show(tmp_path):
    market = load_market(ROOT / "alphacouncil/data/real_cache", CONFIG.security_ids)
    with closing(LiveStore(tmp_path / "account.sqlite3", CONFIG)) as store, closing(
        Rehearsal(market, store, CONFIG, 2, tmp_path, tmp_path / "out.json")
    ) as running:
        yield running


def test_prices_sent_while_the_connection_is_down_arrive_later(show):
    """After a sleeping laptop or a frozen window, the first prices found no reader and the demo stopped."""
    at = show.clock = datetime.now(timezone.utc).replace(microsecond=0)
    event = TickReceived(TradeTick("INFY", at, 1500.0), at)
    show.copy.cut()
    assert [found.tick.price for found in show._through_dhan([event])] == [1500.0]
    for connection in list(show.copy._feeds):
        connection.socket.shutdown(socket.SHUT_RDWR)  # The copy has not noticed this break yet.
    later = at + timedelta(seconds=1)
    show.clock = later
    assert [found.tick.price for found in show._through_dhan([TickReceived(TradeTick("INFY", later, 1501.0), later)])] == [1501.0]


def test_the_order_limit_grows_with_the_account(show):
    """An account that gained 4% planned a larger order than the fixed limit allowed, and the demo stopped."""
    show.bot.state.peak_equity = 2 * CONFIG.initial_capital
    show._cycle(show.clock, [])
    assert show.gate.limits.max_order_value == pytest.approx(0.42 * CONFIG.initial_capital)


def test_a_company_proxy_does_not_stand_in_the_way(tmp_path, monkeypatch):
    for name in ("http_proxy", "https_proxy", "all_proxy", "ws_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
        monkeypatch.setenv(name.upper(), "http://127.0.0.1:9")
    market = load_market(ROOT / "alphacouncil/data/real_cache", CONFIG.security_ids)
    with closing(LiveStore(tmp_path / "account.sqlite3", CONFIG)) as store:
        assert rehearse(market, store, CONFIG, 1, tmp_path, tmp_path / "out.json", 0, Event())["finished"]


def test_a_result_file_that_cannot_be_replaced_does_not_stop_the_run(tmp_path, monkeypatch):
    """Seen on Windows on 29 December 2026: the dashboard was reading the file, and the demo stopped on day 12."""
    def refuse(*_):
        raise PermissionError
    monkeypatch.setattr(files.os, "replace", refuse)
    market = load_market(ROOT / "alphacouncil/data/real_cache", CONFIG.security_ids)
    with closing(LiveStore(tmp_path / "account.sqlite3", CONFIG)) as store:
        assert rehearse(market, store, CONFIG, 2, tmp_path, tmp_path / "out.json", 0, Event())["finished"]


def test_an_order_waits_fills_and_reports_itself(dhan):
    seen: Queue[str] = Queue()
    broker = SandboxBroker(CLIENT_ID, TOKEN, dhan.api)
    updates = OrderUpdates(dhan.updates, CLIENT_ID, TOKEN, seen.put)
    try:
        assert updates.connected.wait(5)
        while not dhan._listeners:
            pass
        dhan.publish([(1594, 101.0, 1_791_177_000)])
        broker.send(order())
        assert dhan.book[0]["orderStatus"] == "PENDING"
        dhan.publish([(1594, 99.5, 1_791_177_001)])
        assert seen.get(timeout=5) == "AC-20261005-1"
        assert dhan.book[0]["orderStatus"] == "TRADED" and dhan.held == {1594: 5}
    finally:
        updates.close()


def test_the_copy_refuses_what_dhan_would_refuse(dhan):
    broker = SandboxBroker(CLIENT_ID, TOKEN, dhan.api)
    with pytest.raises(BrokerError):
        SandboxBroker(CLIENT_ID, "wrong", dhan.api).send(order())
    with pytest.raises(BrokerError):
        broker.send(order("SELL"))  # Nothing is held.
    assert broker.kill_switch(True) == "ACTIVATE"
    with pytest.raises(BrokerError):
        broker.send(order())
    assert not dhan.book


def test_a_wrong_token_on_the_price_feed_stops_the_engine(dhan):
    provider = DhanMarketDataProvider({"INFY": 1594}, client_id=CLIENT_ID, access_token="wrong", local_copy=(dhan.api, dhan.feed))
    with pytest.raises(MarketDataAccessError):
        next(provider.stream(["INFY"]))


@pytest.mark.parametrize("address", ["https://api.dhan.co/v2", "http://127.0.0.1.example.com", "http://192.168.1.5"])
def test_only_this_computer_or_the_sandbox_can_receive_an_order(address):
    with pytest.raises(BrokerError):
        SandboxBroker(CLIENT_ID, TOKEN, address)
    with pytest.raises(ValueError):
        DhanMarketDataProvider({"INFY": 1594}, client_id="1", access_token="1", local_copy=(address, address))
    with pytest.raises(ValueError):
        OrderUpdates(address, CLIENT_ID, TOKEN, print)


def test_both_spellings_of_an_order_update_are_read_and_noise_is_not():
    for name in ("correlationId", "CorrelationId"):
        assert changed_order(json.dumps({"Type": "order_alert", "Data": {name: "A-1"}})) == "A-1"
    for noise in ("", "[]", "{}", '{"Type":"order_alert","Data":[]}', '{"Type":"order_alert","Data":{"correlationId":7}}'):
        assert changed_order(noise) is None


def test_the_method_page_takes_its_limits_from_the_code():
    view = TestClient(create_app()).get("/api/method").json()
    assert sum(part["points"] for part in view["score"]) == 7
    assert {"name": "One stock", "value": "20% of the account"} in view["limits"]
    assert view["data"][0]["size"] == "10 stocks, 4,960 daily candles, 2024-11-21 to 2026-11-20"


def test_the_dashboard_program_answers_only_its_own_name(monkeypatch):
    from alphacouncil.api import __main__ as program
    served = []
    monkeypatch.setattr(program.uvicorn, "run", lambda app, **_: served.append(app))
    monkeypatch.setattr(sys, "argv", ["api"])
    program.main()
    client = TestClient(served[0], base_url="http://127.0.0.1:8000")
    assert client.get("/api/method").status_code == 200
    assert client.get("/api/method", headers={"Host": "evil.example"}).status_code == 400
