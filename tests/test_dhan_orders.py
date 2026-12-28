"""Dhan order requests built from paper orders, and the sandbox-only client."""

from datetime import datetime, timezone
import io
import json
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from alphacouncil.execution import dhan_orders
from alphacouncil.execution.dhan_orders import (
    BrokerError, OrderStateUnknown, SandboxBroker, entry_request, limit_request, reconcile, super_order_request, tick_size,
)
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live.ledger import Order


def order(limit=1345.03, stop=1320.02, target=1407.58, shares=7):
    setup = PendingLimitOrder("RELIANCE", "NIFTY_ENERGY", "2026-12-09", limit, stop, target, shares, 7, 3, 2, 2, True, 606, 30)
    # 19:00 UTC on 9 December is already 10 December in India.
    placed = datetime(2026, 12, 9, 19, tzinfo=timezone.utc)
    return Order(order_id=42, setup=setup, placed_at=placed, shares=shares, reserved_cash=0, adv20=1e6, daily_volatility=0.02)


def test_super_order_matches_the_documented_request():
    assert super_order_request(order(), 2885, "1000000132") == {
        "dhanClientId": "1000000132", "correlationId": "AC-20261210-42", "transactionType": "BUY",
        "exchangeSegment": "NSE_EQ", "productType": "CNC", "orderType": "LIMIT", "securityId": "2885",
        "quantity": 7, "price": 1345.0, "targetPrice": 1407.5, "stopLossPrice": 1320.1, "trailingJump": 0,
    }


@pytest.mark.parametrize("price, step", [
    (249.99, "0.01"), (250, "0.05"), (1000, "0.05"), (1000.05, "0.10"), (5000, "0.10"),
    (5000.1, "0.50"), (10000.5, "1"), (20001, "5"),
])
def test_price_steps_follow_the_nse_bands(price, step):
    assert str(tick_size(price)) == step


@pytest.mark.parametrize("bad", [
    {"target": 1345.05}, {"stop": 1344.98}, {"shares": 0},
])
def test_unsafe_orders_are_refused(bad):
    with pytest.raises(ValueError):
        super_order_request(order(**bad), 2885, "1")


def test_reconcile_reports_every_difference_and_refuses_unknown_formats():
    holdings = [{"securityId": "2885", "totalQty": 5}, {"securityId": "14366", "totalQty": 1}]
    positions = [
        {"securityId": "2885", "netQty": 2, "productType": "CNC", "exchangeSegment": "NSE_EQ"},
        {"securityId": "1594", "netQty": 9, "productType": "INTRADAY", "exchangeSegment": "NSE_EQ"},
    ]
    assert reconcile({2885: 7, 1594: 3}, holdings, positions) == [
        {"security_id": 1594, "engine_shares": 3, "broker_shares": 0},
        {"security_id": 14366, "engine_shares": 0, "broker_shares": 1},
    ]
    with pytest.raises(BrokerError):
        reconcile({2885: 7}, [{"error": "expired token"}], [])


class Reply:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _):
        return self.body


def stub(monkeypatch, *replies):
    broker, sent, queue = SandboxBroker("1", "token"), [], list(replies)

    def open_(request, *, timeout):
        sent.append(request)
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Reply(reply)

    monkeypatch.setattr(broker._http, "open", open_)
    return broker, sent


def test_sandbox_send_and_cancel_use_the_documented_addresses(monkeypatch):
    broker, sent = stub(monkeypatch, {"orderId": "9", "orderStatus": "TRANSIT"}, {"orderId": "9", "orderStatus": "CANCELLED"})
    assert broker.send(entry_request(order(), 2885, "1")) == "9"
    broker.cancel("9")
    assert [(r.get_method(), r.full_url) for r in sent] == [
        ("POST", "https://sandbox.dhan.co/v2/orders"), ("DELETE", "https://sandbox.dhan.co/v2/orders/9"),
    ]
    with pytest.raises(BrokerError):
        broker.cancel("../positions")


def test_a_lost_answer_is_not_treated_as_a_refusal(monkeypatch):
    refusal = HTTPError("u", 400, "", {}, io.BytesIO(b'{"errorCode": "DH-905", "errorMessage": "private text"}'))
    broker, _ = stub(monkeypatch, URLError("timeout"), HTTPError("u", 502, "", {}, io.BytesIO(b"")), refusal)
    for _ in range(2):
        with pytest.raises(OrderStateUnknown):
            broker.send(entry_request(order(), 2885, "1"))
    with pytest.raises(BrokerError, match=r"HTTP 400, DH-905\)$") as caught:
        broker.send(entry_request(order(), 2885, "1"))
    assert not isinstance(caught.value, OrderStateUnknown)


def test_a_sale_never_takes_less_than_its_limit():
    assert limit_request("x", "SELL", 1, "1", 1, 1345.03)["price"] == 1345.1
    assert limit_request("x", "BUY", 1, "1", 1, 1345.03)["price"] == 1345.0


def test_no_production_order_address_exists_in_the_package():
    source = Path(dhan_orders.__file__).parents[1]
    for file in source.rglob("*.py"):
        text = file.read_text(encoding="utf-8")
        assert not any(path in text for path in ("api.dhan.co/v2/orders", "api.dhan.co/v2/super", "api.dhan.co/v2/forever")), file
    assert "api.dhan.co" not in Path(dhan_orders.__file__).read_text(encoding="utf-8")
