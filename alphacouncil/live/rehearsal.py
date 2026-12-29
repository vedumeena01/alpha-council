"""Replay recorded days through a local copy of Dhan, over real network connections.

The engine reads each price from a WebSocket and each daily candle over HTTP, with the same code that would read them
from Dhan. When the engine buys or sells, a matching order passes the order gate, goes out over HTTP, fills in the copy
and comes back as an order update. After each day the engine's shares must equal the shares at the copy.
One price connection is cut on purpose. At the end, both stop switches are tested.
"""

from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil, floor
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread

from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import MarketDataError, TradeTick
from alphacouncil.execution.broker_book import BrokerBlocked, BrokerBook
from alphacouncil.execution.dhan_orders import BrokerError, SandboxBroker, limit_request
from alphacouncil.execution.local_dhan import CLIENT_ID, TOKEN, LocalDhan
from alphacouncil.execution.order_gate import GateLimits, LastPrice, OrderGate
from alphacouncil.execution.order_updates import OrderUpdates
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.files import save_json
from alphacouncil.live.ledger import LiveState, PaperLedger
from alphacouncil.live.replay import RecordedMarket, Replay, ReplayError
from alphacouncil.live.runtime import TickReceived
from alphacouncil.live.store import LiveStore

_WAIT = 10  # Real seconds for one answer from the copy.
_SILENCE = 5 * 3600  # A frozen window or a sleeping laptop is no feed failure here. Below 5.5 hours, see the clock check in dhan.py.


@dataclass(frozen=True)
class Deal:
    order_id: int
    symbol: str
    side: str
    shares: int


class _Ledger(PaperLedger):
    """The engine's own ledger, which also notes each purchase and sale for the broker."""

    def __init__(self, config: LivePaperConfig):
        super().__init__(config)
        self.deals: list[Deal] = []

    def fill(self, state, symbol, quote):
        result = super().fill(state, symbol, quote)
        if result is not None and result.status == "FILLED":
            self.deals.append(Deal(result.order.order_id, symbol, "BUY", result.filled_shares))
        return result

    def exit(self, state, symbol, quote):
        trade = super().exit(state, symbol, quote)
        if trade is not None:
            self.deals.append(Deal(trade.position.order.order_id, symbol, "SELL", trade.position.shares))
        return trade


class Rehearsal(Replay):
    def __init__(
        self, market: RecordedMarket, store: LiveStore, config: LivePaperConfig, sessions: int, folder: Path, out: Path,
    ):
        self.ids = market.security_ids
        self.names = {number: symbol for symbol, number in self.ids.items()}
        self.out = out
        self.account = store.name
        self.clock = datetime.now(timezone.utc)
        self.counts = dict.fromkeys(("prices", "orders", "fills", "updates", "cuts", "days_matched", "days_different"), 0)
        self.stops: list[dict] = []
        self.last: dict[int, LastPrice] = {}
        self.ticks: Queue[TradeTick | Exception] = Queue()
        self.updated: Queue[str] = Queue()
        self.copy = LocalDhan({self.ids[symbol]: candles for symbol, candles in market.daily.items()})
        try:
            self.provider = DhanMarketDataProvider(
                self.ids, client_id=CLIENT_ID, access_token=TOKEN, stale_after=_SILENCE, history_requests_per_second=5,
                local_copy=(self.copy.api, self.copy.feed), clock=lambda: self.clock.timestamp())
            self._read_history(market)
            super().__init__(market, store, config, sessions)
            self.bot.ledger = self.ledger = _Ledger(config)
            self.broker = SandboxBroker(CLIENT_ID, TOKEN, self.copy.api)
            self.gate = OrderGate(self._limits(), self.last.get, lambda: self.bot.state.operator_stop)
            self.book = BrokerBook(folder / "orders.sqlite3", self.broker, self.gate, lambda: self.clock)
            self.updates = OrderUpdates(self.copy.updates, CLIENT_ID, TOKEN, self.updated.put)
            Thread(target=self._listen, daemon=True, name="rehearsal-prices").start()
            if not (self.updates.connected.wait(_WAIT) and self.copy.wait_for_subscription(1, _WAIT)):
                raise ReplayError("The local copy of Dhan did not connect")
        except BaseException:
            self.copy.close()
            raise

    def _limits(self) -> GateLimits:
        """The engine plans up to 20% of the account for one stock, so the limits must grow with the account."""
        value = float(self.bot.state.peak_equity)
        return GateLimits(max_order_value=0.21 * value, max_day_value=value)

    def close(self) -> None:
        self.updates.close()
        self.copy.close()
        self.book.close()

    def _read_history(self, market: RecordedMarket) -> None:
        """Read every candle over HTTP and check that nothing changed on the way."""
        for symbol, candles in market.daily.items():
            if self.provider.history(symbol, candles[0].session, candles[-1].session + timedelta(days=1)) != candles:
                raise ReplayError(f"The candles of {symbol} changed on the way through the local copy of Dhan")

    def _listen(self) -> None:
        try:
            for tick in self.provider.stream(list(self.ids)):
                self.ticks.put(tick)
        except MarketDataError as exc:
            self.ticks.put(exc)

    def _cut(self) -> None:
        """Break the price connection, and go on when the engine has subscribed again by itself."""
        before = self.copy.subscriptions
        self.copy.cut()
        if not self.copy.wait_for_subscription(before + 1, _WAIT):
            raise ReplayError("The engine did not come back after the price connection was cut")
        self.counts["cuts"] += 1

    def _through_dhan(self, events: list[TickReceived]) -> list[TickReceived]:
        """Send prices through the WebSocket and return what the engine's own reader made of them."""
        before: dict[str, float] = {}
        trades, times = [], {}
        for event in events:
            tick = event.tick
            old = before.get(tick.symbol, tick.price)
            before[tick.symbol] = tick.price
            # Exchange prices are whole paise. Round so that a level which was reached stays reached.
            rounding = floor if tick.price < old else ceil if tick.price > old else round
            at = int(tick.timestamp.timestamp())
            trades.append((self.ids[tick.symbol], rounding(round(tick.price * 100, 4)) / 100, at))
            times[tick.symbol, at] = event.received_at
        found = []
        for tick in self._deliver(trades):
            self.last[self.ids[tick.symbol]] = LastPrice(tick.price, tick.timestamp)
            found.append(TickReceived(tick, times[tick.symbol, int(tick.timestamp.timestamp())]))
        self.counts["prices"] += len(found)
        return found

    def _deliver(self, trades: list[tuple[int, float, int]]) -> Iterator[TradeTick]:
        """Send prices until all have arrived. A connection lost meanwhile only costs a repeat, as the reader skips doubles."""
        for wait in (2, 2, _WAIT):
            if not self.copy.wait_for_reader(_WAIT):
                break
            self.copy.publish(trades)
            while trades:
                try:
                    tick = self.ticks.get(timeout=wait)
                except Empty:
                    break
                if isinstance(tick, Exception):
                    raise ReplayError(f"The price connection failed: {tick}")
                key = self.ids[tick.symbol], int(tick.timestamp.timestamp())
                trades = [trade for trade in trades if (trade[0], trade[2]) != key]
                yield tick
            if not trades:
                return
        raise ReplayError("A price did not arrive through the local copy of Dhan")

    def _cycle(self, now: datetime, events: list, *, stopping: bool = False) -> None:
        self.clock = now.astimezone(timezone.utc)
        prices = [event for event in events if isinstance(event, TickReceived)]
        if prices:
            events = [event for event in events if not isinstance(event, TickReceived)] + self._through_dhan(prices)
        super()._cycle(now, events, stopping=stopping)
        self.gate.limits = self._limits()
        deals, self.ledger.deals = self.ledger.deals, []
        for deal in deals:
            self._send(deal)

    def _send(self, deal: Deal) -> None:
        """Follow the engine's virtual deal with an order close to the market, and wait for its fill."""
        security = self.ids[deal.symbol]
        price = self.last[security].price * (1.01 if deal.side == "BUY" else 0.99)
        # The clock stands still within a step, so the ID tells a purchase and a sale of one trade apart.
        request = limit_request(
            f"AC-{self.clock:%Y%m%d}-{deal.order_id}-{deal.side[0]}", deal.side, security, CLIENT_ID, deal.shares, price)
        self.book.sync()
        self.book.place(request)
        self.counts["orders"] += 1
        try:
            while self.updated.get(timeout=_WAIT) != request["correlationId"]:
                pass
            self.counts["updates"] += 1
        except Empty:
            pass  # The order book below still has the answer.
        self.book.sync()
        self.counts["fills"] += self.book.order(request["correlationId"]).status == "TRADED"

    def _compare(self) -> None:
        engine = {self.ids[symbol]: position.shares for symbol, position in self.bot.state.positions.items()}
        problems = self.book.sync()
        same = not problems and engine == self.book.shares() == {key: n for key, n in self.copy.held.items() if n}
        self.counts["days_matched" if same else "days_different"] += 1

    def _test_stops(self) -> None:
        """Try to buy after each stop switch. Both must refuse."""
        security = next(iter(self.last))
        request = limit_request(f"AC-{self.clock:%Y%m%d}-0-B", "BUY", security, CLIENT_ID, 1, self.last[security].price)
        self.bot.state.operator_stop = True
        before = self.copy.requests
        self.book.sync()
        after_sync = self.copy.requests
        try:
            self.book.place(request)
            refused = False
        except BrokerBlocked as exc:
            only_reason = str(exc) == "The stop sign is set, so no purchase may go out"
            refused = only_reason and self.copy.requests == after_sync > before
        self.bot.state.operator_stop = False
        self.stops.append({"name": "The engine's own stop sign", "ok": refused, "detail": "The order never left the engine"})
        self.broker.kill_switch(True)
        try:
            self.broker.send(request)
            refused = False
        except BrokerError as exc:
            refused = exc.code == "DH-906" and not any(row["correlationId"] == request["correlationId"] for row in self.copy.book)
        self.broker.kill_switch(False)
        self.stops.append({
            "name": "Dhan's kill switch", "ok": refused, "detail": "An order sent past the engine's checks was refused by the copy"})

    def save(self, finished: bool) -> dict:
        state: LiveState = self.bot.state
        result = {
            "account": self.account, "at": datetime.now(timezone.utc).isoformat(), "finished": finished, "sessions": len(self.days),
            "sessions_done": state.recording.sessions_done, **self.counts, "requests": self.copy.requests, "stops": self.stops,
        }
        # The counts are only for display. A missed save must not stop the run, and the next day saves them again.
        save_json(self.out, result, tries=40 if finished else 1)
        return result

    def run(self, seconds_per_session: float, stop: Event, report: Callable[[LiveState], None] | None = None) -> None:
        cut_after = max(1, len(self.days) // 6)

        def after_day(state: LiveState) -> None:
            self._compare()
            if state.recording.sessions_done == cut_after:
                self._cut()
            if state.recording.sessions_done == len(self.days):
                self._test_stops()
            self.save(False)
            if report:
                report(state)

        super().run(seconds_per_session, stop, after_day)
        self.save(self.bot.state.recording.finished)


def rehearse(
    market: RecordedMarket, store: LiveStore, config: LivePaperConfig, sessions: int, folder: Path, out: Path,
    seconds: float, stop: Event, report: Callable[[LiveState], None] | None = None,
) -> dict:
    with closing(Rehearsal(market, store, config, sessions, folder, out)) as show:
        show.run(seconds, stop, report)
        return show.save(show.bot.state.recording.finished)
