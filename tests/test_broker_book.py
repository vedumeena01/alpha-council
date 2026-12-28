"""The broker order journal against a simulated broker that loses answers, fills in parts and disagrees."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from alphacouncil.execution.broker_book import BrokerBlocked, BrokerBook
from alphacouncil.execution.broker_drill import drill
from alphacouncil.execution.dhan_orders import BrokerError, OrderStateUnknown, limit_request, reconcile

START = datetime(2026, 12, 29, 5, tzinfo=timezone.utc)


class FakeDhan:
    """Keeps orders and shares the way Dhan documents them."""

    def __init__(self):
        self.book, self.sent, self.held, self.failure, self.delivers = [], 0, {}, None, True

    def send(self, request):
        self.sent += 1
        failure, self.failure = self.failure, None
        if isinstance(failure, BrokerError) and not isinstance(failure, OrderStateUnknown):
            raise failure
        if self.delivers:
            self.book.append({
                "orderId": str(len(self.book) + 1), "orderStatus": "PENDING", "filledQty": 0, "averageTradedPrice": 0.0,
                **{name: request[name] for name in ("correlationId", "securityId", "transactionType", "quantity", "price")},
            })
        if failure:
            raise failure
        return self.book[-1]["orderId"]

    def fill(self, index, filled, price, status):
        row = self.book[index]
        change = (filled - row["filledQty"]) * (1 if row["transactionType"] == "BUY" else -1)
        self.held[int(row["securityId"])] = self.held.get(int(row["securityId"]), 0) + change
        row.update(filledQty=filled, averageTradedPrice=price, orderStatus=status)

    def cancel(self, order_id):
        self.book[int(order_id) - 1]["orderStatus"] = "CANCELLED"

    def orders(self):
        return [dict(row) for row in self.book]

    def reconcile(self, expected):
        return reconcile(expected, [{"securityId": str(k), "totalQty": v} for k, v in self.held.items()], [])


class Clock:
    def __init__(self):
        self.time = START

    def __call__(self):
        return self.time


def request(number=1, side="BUY", shares=10, security=1594):
    return limit_request(f"AC-20261229-{number}", side, security, "1", shares, 1500)


@pytest.fixture
def rig(tmp_path):
    broker, clock = FakeDhan(), Clock()
    with closing(BrokerBook(tmp_path / "orders.db", broker, clock)) as book:
        book.sync()
        yield broker, clock, book


def test_a_part_filled_then_cancelled_order_keeps_its_shares(rig):
    broker, _, book = rig
    book.place(request())
    broker.fill(0, 4, 1499.5, "PART_TRADED")
    assert book.sync() == []
    assert (book.order("AC-20261229-1").status, book.shares()) == ("PART_TRADED", {1594: 4})
    book.cancel("AC-20261229-1")
    assert book.order("AC-20261229-1").status == "PART_TRADED"  # Only the broker's book decides.
    assert book.sync() == []
    assert (book.order("AC-20261229-1").status, book.shares()) == ("CANCELLED", {1594: 4})
    book.place(request(2, "SELL", 4))
    broker.fill(1, 4, 1510, "TRADED")
    assert book.sync() == [] and book.shares() == {}


def test_a_lost_answer_blocks_new_orders_until_the_book_explains_it(rig):
    broker, clock, book = rig
    broker.failure = OrderStateUnknown("no answer")
    assert book.place(request()).status == "UNKNOWN"
    assert book.place(request()).status == "UNKNOWN" and broker.sent == 1  # Never sent twice.
    with pytest.raises(BrokerBlocked, match="not known whether"):
        book.place(request(2))
    assert book.sync() == [] and book.order("AC-20261229-1").order_id == "1"

    broker.failure, broker.delivers = OrderStateUnknown("no answer"), False
    book.place(request(2))
    clock.time += timedelta(seconds=30)
    assert len(book.sync()) == 1  # It may still arrive.
    clock.time += timedelta(seconds=31)
    assert book.sync() == [] and book.order("AC-20261229-2").status == "NOT_FOUND"
    assert broker.sent == 2
    broker.book.append(dict(broker.book[0], orderId="2", correlationId="AC-20261229-2"))
    assert book.sync() == [] and book.order("AC-20261229-2").status == "OPEN"  # A very late arrival.


def test_a_crash_between_saving_and_sending_never_sends_twice(tmp_path):
    broker, clock, path = FakeDhan(), Clock(), tmp_path / "orders.db"
    with closing(BrokerBook(path, broker, clock)) as book:
        book.sync()
        broker.failure = KeyboardInterrupt()
        with pytest.raises(KeyboardInterrupt):
            book.place(request())
        with pytest.raises(sqlite3.OperationalError):
            BrokerBook(path, broker, clock)  # A second sender is refused.
    with closing(BrokerBook(path, broker, clock)) as book:
        assert book.order("AC-20261229-1").status == "SAVED"
        assert book.sync() == []
        assert book.place(request()).status == "OPEN" and broker.sent == 1


def test_a_refused_order_is_final_and_a_changed_repeat_is_an_error(rig):
    broker, _, book = rig
    broker.failure = BrokerError("HTTP 400")
    assert book.place(request()).status == "REJECTED"
    assert book.sync() == [] and book.problems() == []
    with pytest.raises(BrokerBlocked, match="already used"):
        book.place(request(shares=11))


@pytest.mark.parametrize("change", [
    {"quantity": 11}, {"securityId": "1333"}, {"transactionType": "SELL"}, {"orderStatus": "SETTLED"},
    {"filledQty": 11, "averageTradedPrice": 1500}, {"filledQty": 5}, {"orderStatus": "TRADED", "filledQty": 5, "averageTradedPrice": 1500},
    {"filledQty": "many"}, {"orderId": "77"},
])
def test_a_broker_row_that_cannot_be_true_changes_nothing_and_blocks(rig, change):
    broker, _, book = rig
    book.place(request())
    broker.book[0].update(change)
    assert any(problem.startswith("AC-20261229-1") for problem in book.sync())
    assert book.shares() == {}
    with pytest.raises(BrokerBlocked):
        book.place(request(2))


def test_an_older_answer_cannot_undo_a_fill(rig):
    broker, _, book = rig
    book.place(request())
    broker.fill(0, 10, 1500, "TRADED")
    book.sync()
    broker.book[0].update(filledQty=4, orderStatus="PART_TRADED")
    book.sync()
    assert (book.order("AC-20261229-1").status, book.shares()) == ("TRADED", {1594: 10})


def test_shares_from_before_are_ignored_but_a_later_difference_blocks(tmp_path):
    broker, clock = FakeDhan(), Clock()
    broker.held = {1333: 25, 1594: 3}  # The owner's own shares.
    with closing(BrokerBook(tmp_path / "orders.db", broker, clock)) as book:
        assert book.sync() == []
        book.place(request())
        broker.fill(0, 10, 1500, "TRADED")
        assert book.sync() == [] and book.shares() == {1594: 10}
    broker.held[1333] = 20
    with closing(BrokerBook(tmp_path / "orders.db", broker, clock)) as book:
        assert book.sync() == ["Security 1333: the engine has 25 shares, the broker 20"]
        with pytest.raises(BrokerBlocked):
            book.place(request(2))


def test_a_stale_view_an_unknown_engine_order_and_overnight_expiry(rig):
    broker, clock, book = rig
    book.place(request())
    clock.time += timedelta(seconds=61)
    with pytest.raises(BrokerBlocked, match="last minute"):
        book.place(request(2))
    broker.book.append(dict(broker.book[0], orderId="2", correlationId="AC-20261229-99"))
    assert book.sync() == ["AC-20261229-99: the broker has an engine order that this journal does not know"]
    broker.book.clear()
    clock.time += timedelta(days=1)
    assert book.sync() == [] and book.order("AC-20261229-1").status == "EXPIRED"


class SandboxLike(FakeDhan):
    def send(self, request):
        order_id = super().send(request)
        if request["price"] > 1500:
            self.fill(int(order_id) - 1, request["quantity"], request["price"], "TRADED")
        return order_id


def test_the_drill_passes_only_when_every_step_worked(tmp_path):
    good = drill(SandboxLike(), "1", tmp_path / "a.db", 1594, 1500, wait=lambda _: None, now=START)
    assert good["passed"] and len(good["steps"]) == 7 and not good["real_money"]
    stuck = drill(FakeDhan(), "1", tmp_path / "b.db", 1594, 1500, wait=lambda _: None, now=START)
    assert not stuck["passed"] and stuck["steps"][-2]["detail"].startswith("Final status OPEN")
    refusing = FakeDhan()
    refusing.failure = BrokerError("Dhan sandbox refused the request (HTTP 401)")
    assert not drill(refusing, "1", tmp_path / "c.db", 1594, 1500, wait=lambda _: None, now=START)["passed"]
