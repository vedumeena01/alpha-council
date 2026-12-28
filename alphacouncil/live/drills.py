"""Break things on purpose and check that the engine reacts safely.

Each drill runs the real engine code in a temporary folder, with made-up prices and a stand-in for Dhan. It never
opens the paper account or the network. A pass shows how the code reacts, not how Dhan's own systems behave.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from time import perf_counter, sleep, time

from alphacouncil.data.dhan import DhanMarketDataProvider, _decode_tick
from alphacouncil.data.provider import MarketDataAccessError, StaleMarketData, TradeTick
from alphacouncil.execution.broker_book import BrokerBlocked, BrokerBook
from alphacouncil.execution.dhan_orders import OrderStateUnknown, limit_request
from alphacouncil.execution.order_gate import GateLimits, LastPrice, OrderGate
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.execution.simulated_dhan import SimulatedDhan
from alphacouncil.live.calendar import NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.runtime import FeedFailure, HistoryReady, LivePaperRuntime, TickReceived
from alphacouncil.live.store import LiveStore, stop_file
from alphacouncil.live.strategy import StrategyBar, StrategyHistory

DAY, PRIOR = date(2026, 12, 9), date(2026, 12, 8)
START = datetime(2026, 12, 9, 4, 30, tzinfo=timezone.utc)
NEXT_DAY = 24 * 3600
IDS = {"INFY": 1594, "SBIN": 3045}
# A flat price history has no demand zone, so the scan adds no order of its own.
FLAT = StrategyHistory((StrategyBar(110, 112, 108, 110, 4),) * 31, 100_000, 0.02)


class DrillFailed(Exception):
    """The engine did not react as it should."""


def expect(condition: bool, otherwise: str) -> None:
    if not condition:
        raise DrillFailed(otherwise)


class Engine:
    """The real runtime and account on a clock that the drill moves."""

    def __init__(self, folder: Path):
        self.path = folder / "drill.sqlite3"
        self.config = LivePaperConfig(security_ids=IDS)
        self.store = LiveStore(self.path, self.config)
        self.bot = LivePaperRuntime(self.store, self.config, NseCalendar())

    @property
    def state(self):
        return self.bot.state

    def cycle(self, elapsed: float, *events, history: date | None = None, **prices: float) -> None:
        now = START + timedelta(seconds=elapsed)
        found = [HistoryReady(history, now, [], dict.fromkeys(IDS, FLAT))] if history else []
        found += events
        found += [TickReceived(TradeTick(symbol, now, price), now) for symbol, price in prices.items()]
        self.bot.cycle(now, found)

    def order(self, symbol: str, elapsed: float, shares: int = 100, stop: float = 94) -> None:
        """Place a virtual order through the engine's own risk check."""
        setup = PendingLimitOrder(
            symbol, f"SECTOR {symbol}", DAY.isoformat(), 100, stop, 115, shares, 7, 3, 2, 2, True, shares * (100 - stop), 30)
        placed = self.bot.ledger.stage(self.state, setup, FLAT, START + timedelta(seconds=elapsed))
        expect(placed, "The drill could not place its first order")

    def buy(self, symbol: str) -> int:
        self.cycle(0, history=PRIOR, INFY=110, SBIN=110)
        self.order(symbol, 0)
        self.cycle(1, **{"INFY": 110, "SBIN": 110, symbol: 99})
        expect(symbol in self.state.positions, "The drill could not buy its first shares")
        return self.state.positions[symbol].shares

    def reopen(self) -> None:
        self.store.close()
        self.store = LiveStore(self.path, self.config)
        self.bot = LivePaperRuntime(self.store, self.config, NseCalendar())


@contextmanager
def engine(folder: Path) -> Iterator[Engine]:
    rig = Engine(folder)
    try:
        yield rig
    finally:
        rig.store.close()


class Desk:
    """The real order journal and gate, connected to a stand-in for Dhan."""

    def __init__(self, folder: Path):
        self.time = START
        self.path = folder / "orders.sqlite3"
        self.dhan = SimulatedDhan()
        self.price: float | None = 1500
        self.stopped = False
        self.gate = OrderGate(
            GateLimits(max_order_value=20_000),
            lambda _: None if self.price is None else LastPrice(self.price, self.time), lambda: self.stopped)
        self.book = self.open()
        self.book.sync()

    def open(self) -> BrokerBook:
        return BrokerBook(self.path, self.dhan, self.gate, lambda: self.time)

    def request(self, number: int, shares: int = 10, price: float = 1500, security: int = 1594) -> dict:
        return limit_request(f"AC-20261209-{number}", "BUY", security, "1", shares, price)

    def refused(self, number: int, **order) -> str:
        """The gate's reason. Fails the drill if anything reached the broker."""
        before = self.dhan.sent
        try:
            self.book.place(self.request(number, **order))
        except BrokerBlocked as exc:
            expect(self.dhan.sent == before, "The refused order was sent anyway")
            return str(exc)
        raise DrillFailed("The order went out")


@contextmanager
def desk(folder: Path) -> Iterator[Desk]:
    rig = Desk(folder)
    try:
        yield rig
    finally:
        rig.book.close()


def _packet(price: float, at: float, security: int = 1594) -> bytes:
    return pack("<BHBIfI", 2, 16, 1, security, price, int(at))


def feed_drops(folder: Path) -> str:
    with engine(folder) as rig:
        held = rig.buy("INFY")
        rig.order("SBIN", 1)
        rig.cycle(40, FeedFailure("stream", "MarketDataUnavailable"))
        expect(rig.state.feed_status == "RECONNECTING", "The engine did not notice the lost feed")
        rig.cycle(41, SBIN=99)  # Good for a purchase, but the holding still has no price.
        expect("SBIN" not in rig.state.positions, "It bought while a holding had no current price")
        rig.cycle(42, INFY=99)
        rig.cycle(43, SBIN=99)
        expect("SBIN" in rig.state.positions, "It did not continue after the feed came back")
        return f"Kept {held} INFY shares and made no purchase until every holding had a fresh price again"


def bad_messages(folder: Path) -> str:
    now = time()
    good = _packet(1500, now)
    messages = [b"\x02", _packet(1500, now, security=9), _packet(-5, now), _packet(900, now - 300), good, good]

    class Socket:
        def recv(self, timeout):
            if not messages:
                raise TimeoutError
            return messages.pop(0)

    provider = DhanMarketDataProvider(IDS, client_id="drill", access_token="drill")
    used = []
    try:
        for tick in provider._fresh_ticks(Socket(), {1594: "INFY"}, {}):
            used.append(tick.price)
    except StaleMarketData:
        pass
    expect(used == [1500], f"It used {len(used)} of 6 messages")
    return "Used 1 of 6 messages. A broken, a foreign, a negative, a 5-minute-old and a repeated price were dropped"


def token_expires(folder: Path) -> str:
    try:
        _decode_tick(pack("<BHBIH", 50, 10, 0, 0, 807), {})
    except MarketDataAccessError as exc:
        reason = type(exc).__name__
    else:
        raise DrillFailed("Dhan's expired-token message was not recognised")
    with engine(folder) as rig:
        rig.buy("INFY")
        rig.order("SBIN", 1)
        rig.cycle(40, FeedFailure("stream", reason))
        expect(rig.state.feed_status == "ACCESS_ERROR", "The dashboard would not show the refusal")
        expect(rig.state.positions.keys() == {"INFY"} and rig.state.orders.keys() == {"SBIN"}, "The account changed")
        return "Showed an access error, kept the account as it was and made no purchase"


def price_halves(folder: Path) -> str:
    with engine(folder) as rig:
        held = rig.buy("INFY")
        rig.cycle(NEXT_DAY, history=DAY, INFY=49.5, SBIN=110)
        rig.cycle(NEXT_DAY + 1, INFY=49.6, SBIN=110)
        position = rig.state.positions.get("INFY")
        expect(position is not None and position.shares == held, "It sold at a price that a share split can explain")
        expect("INFY" in rig.state.paused, "It did not ask the operator to check")
        return f"Paused INFY and kept {held} shares, because a split looks like a crash. The operator decides"


def daily_loss(folder: Path) -> str:
    with engine(folder) as rig:
        held = rig.buy("INFY")
        rig.order("SBIN", 1)
        before = rig.bot.ledger.valuation(rig.state)[0]
        crash = 99 - 1.05 * 0.02 * before / held  # Far below the stop, as in a sudden crash.
        rig.cycle(2, INFY=crash, SBIN=110)
        after = rig.bot.ledger.valuation(rig.state)[0]
        expect(rig.state.session_halted, "Trading was not halted")
        expect(not rig.state.positions, "The stop did not sell")
        expect(not rig.state.orders, "A waiting order survived the halt")
        rig.cycle(3, INFY=crash, SBIN=99)
        expect(not rig.state.positions, "It bought again on the same day")
        return f"Lost {1 - after / before:.1%} in a crash through the stop. It sold, cancelled the waiting order and bought nothing more that day"


def stop_sign(folder: Path) -> str:
    with engine(folder) as rig:
        rig.buy("INFY")
        rig.order("SBIN", 1)
        stop_file(rig.path).touch()
        rig.cycle(2, INFY=99, SBIN=99)
        expect(not rig.state.orders and "SBIN" not in rig.state.positions, "A purchase survived the stop sign")
        rig.cycle(3, INFY=93, SBIN=99)
        expect(not rig.state.positions, "The holding lost its stop")
        return "Cancelled the waiting order on the next step. The stop of the holding still worked"


def restart(folder: Path) -> str:
    with engine(folder) as rig:
        held = rig.buy("INFY")
        rig.cycle(2, INFY=99, SBIN=110)
        cash = rig.state.cash
        rig.reopen()
        expect(rig.state.cash == cash and rig.state.positions["INFY"].shares == held, "The account changed")
        try:
            LiveStore(rig.path, rig.config).close()
        except ValueError:
            return f"Continued with the same ₹{cash:,.2f} and {held} shares. A second copy of the engine was refused"
        raise DrillFailed("Two engines could write to one account")


def answer_lost(folder: Path) -> str:
    with desk(folder) as rig:
        rig.dhan.failure = OrderStateUnknown("no answer")
        first = rig.request(1)
        expect(rig.book.place(first).status == "UNKNOWN", "A lost answer was taken as a result")
        rig.book.place(first)
        rig.refused(2, shares=1)
        expect(rig.dhan.sent == 1, "The order was sent twice")
        expect(rig.book.sync() == [] and rig.book.order(first["correlationId"]).status == "OPEN", "It did not find the order")
        rig.book.place(rig.request(3, shares=1))
        return "Sent nothing again, blocked new orders, found the order in the order book, then continued"


def crash_while_sending(folder: Path) -> str:
    with desk(folder) as rig:
        rig.dhan.failure, rig.dhan.delivers = KeyboardInterrupt(), False
        try:
            rig.book.place(rig.request(1))
        except KeyboardInterrupt:
            pass
        rig.book.close()
        rig.book = rig.open()
        rig.book.sync()
        rig.book.place(rig.request(1))
        expect(rig.dhan.sent == 1, "The order was sent again after the restart")
        rig.refused(2, shares=1)
        return "The order was saved before sending, so the restart did not send it again and blocked new ones"


def part_fill(folder: Path) -> str:
    with desk(folder) as rig:
        order = rig.book.place(rig.request(1))
        rig.dhan.fill(0, 4, 1499.5, "PART_TRADED")
        rig.book.cancel(order.correlation_id)
        rig.book.sync()
        expect(rig.book.shares() == {1594: 4}, "The share count is wrong")
        return "Ordered 10, got 4, cancelled the rest. The account holds exactly 4 shares"


def broker_disagrees(folder: Path) -> str:
    with desk(folder) as rig:
        rig.book.place(rig.request(1))
        rig.dhan.fill(0, 10, 1500, "TRADED")
        expect(rig.book.sync() == [], "Matching shares were reported as different")
        rig.dhan.held[1594] = 7
        rig.book.sync()
        rig.refused(2, shares=1)
        return "Engine 10 shares, broker 7. It blocked new orders until the difference is explained"


def wrong_size(folder: Path) -> str:
    with desk(folder) as rig:
        return rig.refused(1, shares=1000)


def wrong_price(folder: Path) -> str:
    with desk(folder) as rig:
        reason = rig.refused(1, price=1650)
        rig.price = None
        rig.refused(2)
        return f"{reason}. With no market price at all, it also refused"


def order_burst(folder: Path) -> str:
    with desk(folder) as rig:
        placed = 0
        for number in range(1, 101):
            try:
                rig.book.place(rig.request(number, shares=1, security=1000 + number))
                placed += 1
            except BrokerBlocked:
                pass
        limit = rig.gate.limits.max_per_second
        expect(placed == rig.dhan.sent == limit, f"{rig.dhan.sent} orders went out")
        return f"100 orders in one second: {limit} went out and {100 - limit} were refused. Dhan allows 10 a second"


DRILLS: tuple[tuple[str, str, str, Callable[[Path], str]], ...] = (
    ("feed_drops", "Prices", "The live feed drops", feed_drops),
    ("bad_messages", "Prices", "Dhan's feed sends bad messages", bad_messages),
    ("token_expires", "Prices", "The access token expires", token_expires),
    ("price_halves", "Prices", "A held share opens 50% lower", price_halves),
    ("daily_loss", "Account", "A crash costs the account more than 2% in a day", daily_loss),
    ("stop_sign", "Account", "The owner presses stop", stop_sign),
    ("restart", "Account", "The program restarts during the day", restart),
    ("answer_lost", "Orders", "The broker's answer is lost", answer_lost),
    ("crash_while_sending", "Orders", "The program crashes while sending", crash_while_sending),
    ("part_fill", "Orders", "Only part of an order is filled", part_fill),
    ("broker_disagrees", "Orders", "The broker shows fewer shares", broker_disagrees),
    ("wrong_size", "Order gate", "An order is 100 times too large", wrong_size),
    ("wrong_price", "Order gate", "A price is 10% above the market", wrong_price),
    ("order_burst", "Order gate", "A fault sends 100 orders at once", order_burst),
)


def run_drills(report: Callable[[dict], None] = lambda row: None, drills=DRILLS) -> dict:
    begun, rows = perf_counter(), []
    for key, group, name, drill in drills:
        with TemporaryDirectory(prefix="alpha-drill-", ignore_cleanup_errors=True) as folder:
            try:
                ok, detail = True, drill(Path(folder))
            except DrillFailed as exc:
                ok, detail = False, str(exc)
            except Exception as exc:
                ok, detail = False, f"The drill stopped with {type(exc).__name__}"
        rows.append({"id": key, "group": group, "name": name, "ok": ok, "detail": detail})
        report(rows[-1])
    return {
        "at": datetime.now(timezone.utc).isoformat(), "simulated_broker": True,
        "seconds": round(perf_counter() - begun, 1), "passed": sum(row["ok"] for row in rows), "total": len(rows), "drills": rows,
    }


def save(result: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(partial, path)


def show(pause: float) -> Callable[[dict], None]:
    def line(row: dict) -> None:
        print(f"{'PASS' if row['ok'] else 'FAIL'}  {row['name']}\n      {row['detail']}", flush=True)
        sleep(pause)
    return line
