"""The safety drills and the order gate. A drill that cannot fail proves nothing, so each group is also broken here."""

from datetime import datetime, timedelta, timezone
import json

import pytest

from alphacouncil.execution.broker_book import BrokerBook
from alphacouncil.execution.dhan_orders import limit_request
from alphacouncil.execution.order_gate import GateLimits, LastPrice, OrderGate, Sent
from alphacouncil.live import drills
from alphacouncil.live.ledger import PaperLedger
from alphacouncil.live.runtime import LivePaperRuntime

NOW = datetime(2026, 12, 29, 5, tzinfo=timezone.utc)


def test_every_drill_passes_and_the_result_is_saved(tmp_path):
    seen = []
    result = drills.run_drills(seen.append)
    assert [row["detail"] for row in result["drills"] if not row["ok"]] == []
    assert result["passed"] == result["total"] == len(drills.DRILLS) == len(seen) and result["simulated_broker"]
    drills.save(result, tmp_path / "new" / "drills.json")
    assert json.loads((tmp_path / "new" / "drills.json").read_text(encoding="utf-8")) == result


@pytest.mark.parametrize(("target", "name", "value", "failing"), [
    (LivePaperRuntime, "_marks_fresh", lambda *_: True, "feed_drops"),
    (LivePaperRuntime, "_hold_for_gap", lambda *_: False, "price_halves"),
    (LivePaperRuntime, "_cancel_on_halt", lambda *_: None, "stop_sign"),
    (LivePaperRuntime, "_cancel_on_halt", lambda *_: None, "daily_loss"),
    (PaperLedger, "update_risk", lambda *_: None, "daily_loss"),
    (BrokerBook, "problems", lambda _: [], "answer_lost"),
    (BrokerBook, "problems", lambda _: [], "broker_disagrees"),
    (OrderGate, "refusals", lambda *_: [], "wrong_size"),
    (OrderGate, "refusals", lambda *_: [], "wrong_price"),
    (OrderGate, "refusals", lambda *_: [], "order_burst"),
])
def test_a_drill_fails_when_its_protection_is_removed(monkeypatch, target, name, value, failing):
    monkeypatch.setattr(target, name, value)
    chosen = [row for row in drills.DRILLS if row[0] == failing]
    assert drills.run_drills(drills=chosen)["passed"] == 0


def test_a_crashing_drill_is_reported_as_failed():
    def broken(_):
        raise RuntimeError("private detail")
    result = drills.run_drills(drills=[("x", "Orders", "Broken", broken)])
    assert result["passed"] == 0 and result["drills"][0]["detail"] == "The drill stopped with RuntimeError"


def gate(price=LastPrice(1500, NOW), stopped=False, **limits):
    return OrderGate(GateLimits(**{"max_order_value": 20_000} | limits), lambda _: price, lambda: stopped)


def order(side="BUY", shares=10, price=1500.0):
    return limit_request("AC-1", side, 1594, "1", shares, price)


def test_the_gate_accepts_an_ordinary_order_and_checks_each_side():
    assert gate().refusals(order(), [], NOW) == []
    assert gate().refusals(order(price=1300), [], NOW) == []  # A low bid can only wait.
    assert gate().refusals(order("SELL", price=1700), [], NOW) == []
    assert "worse than the market" in gate().refusals(order(price=1550), [], NOW)[0]
    assert "worse than the market" in gate().refusals(order("SELL", price=1400), [], NOW)[0]
    assert "₹21,000, above the limit of ₹20,000" in gate().refusals(order(shares=14), [], NOW)[0]
    assert "₹1,50,00,000, above" in gate().refusals(order(shares=10_000), [], NOW)[0]
    assert "stop sign" in gate(stopped=True).refusals(order(), [], NOW)[0]
    assert gate(stopped=True).refusals(order("SELL"), [], NOW) == []


@pytest.mark.parametrize("price", [
    None, LastPrice(float("nan"), NOW), LastPrice(0, NOW), LastPrice(1500, NOW - timedelta(seconds=31)),
    LastPrice(1500, NOW + timedelta(seconds=5)),
])
def test_the_gate_refuses_when_it_cannot_check_the_price(price):
    assert len(gate(price).refusals(order(), [], NOW)) == 1


def test_the_gate_counts_from_the_journal_by_indian_day():
    earlier = [Sent(NOW - timedelta(minutes=i), "1594", "BUY", 1) for i in range(1, 4)]
    assert "for this stock and side" in gate().refusals(order(), earlier, NOW)[0]
    assert gate().refusals(order("SELL"), earlier, NOW) == []
    assert gate().refusals(order(), earlier, NOW + timedelta(days=1)) != []  # The price is a day old.
    fresh = gate(LastPrice(1500, NOW + timedelta(days=1)))
    assert fresh.refusals(order(), earlier, NOW + timedelta(days=1)) == []
    others = [Sent(NOW - timedelta(minutes=1), str(i), "BUY", 1) for i in range(50)]
    assert "today" in gate().refusals(order(), others, NOW)[0]


@pytest.mark.parametrize("bad", [
    {"max_order_value": 0}, {"max_order_value": float("inf")}, {"max_price_gap": 0}, {"max_per_second": 11},
    {"max_per_day": 7001}, {"max_per_second": 0},
])
def test_gate_limits_cannot_be_looser_than_dhans(bad):
    with pytest.raises(ValueError):
        gate(**bad)


def test_the_dhan_page_shows_requests_and_never_a_client_id(tmp_path):
    from alphacouncil.api.dhan_view import read_dhan, uses_dhan
    from alphacouncil.api.method_view import read_method
    empty = read_dhan(tmp_path / "none.sqlite3", tmp_path / "none.json", tmp_path / "none.json")
    assert empty["orders"] == [] and empty["drills"] is None and empty["problem"] is None and empty["sent"] is False
    with drills.engine(tmp_path) as rig:
        rig.buy("INFY")
        rig.order("SBIN", 1)
        rig.cycle(2, INFY=99, SBIN=110)
        drills.save(drills.run_drills(drills=drills.DRILLS[-2:]), tmp_path / "drills.json")
        view = read_dhan(rig.path, tmp_path / "drills.json", tmp_path / "none.json")
    # The account received live prices, so neither page may say that Dhan's prices are unused.
    assert view["connections"][0]["state"] == "BUILT" and empty["connections"][0]["state"] == "NEEDS_ACCESS"
    assert read_method(uses_dhan(rig.path))["data"][-1]["used"] is True
    assert read_method(uses_dhan(tmp_path / "none.sqlite3"))["data"][-1]["used"] is False
    assert [(order["symbol"], order["status"]) for order in view["orders"]] == [("SBIN", "WAITING"), ("INFY", "FILLED")]
    body = view["orders"][0]["body"]
    assert body["securityId"] == "3045" and body["stopLossPrice"] < body["price"] < body["targetPrice"]
    assert body["dhanClientId"] == "<client id>" and view["drills"]["passed"] == view["drills"]["total"] == 2
    (tmp_path / "drills.json").write_text("[1]", encoding="utf-8")
    (tmp_path / "bad.sqlite3").write_text("not a database", encoding="utf-8")
    broken = read_dhan(tmp_path / "bad.sqlite3", tmp_path / "drills.json", tmp_path / "none.json")
    assert broken["orders"] == [] and broken["problem"] and broken["drills"] is None
