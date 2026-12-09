"""Session supervisor and tick-driven paper account."""

from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from queue import Empty, Full, Queue
from threading import Event, Thread
from uuid import uuid4

from alphacouncil.data.provider import (
    DailyCandle, MarketDataAccessError, MarketDataError, MarketDataProvider,
    MarketDataRateLimited, TradeTick,
)
from alphacouncil.live.calendar import IST, MarketSession, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import LiveState, OrderResult, PaperLedger, Quote, Trade
from alphacouncil.live.store import LiveStore
from alphacouncil.live.strategy import StrategyHistory, prepare_history, scan_entry


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class TickReceived:
    tick: TradeTick
    received_at: datetime


@dataclass(frozen=True)
class HistoryReady:
    as_of: date
    received_at: datetime
    candles: list[DailyCandle]
    history: dict[str, StrategyHistory]


@dataclass(frozen=True)
class FeedFailure:
    channel: str
    reason: str


FeedEvent = TickReceived | HistoryReady | FeedFailure


class SessionFeed:
    """Network I/O stays off the account loop so heartbeat and freshness keep running."""

    def __init__(self, provider: MarketDataProvider, config: LivePaperConfig, day: date, previous: date | None):
        self.provider = provider
        self.config = config
        self.day = day
        self.previous = previous
        self.events: Queue[FeedEvent] = Queue(maxsize=2048)
        self.stop = Event()
        self.threads = [Thread(target=worker, daemon=True) for worker in (self._history, self._stream)]
        for thread in self.threads:
            thread.start()

    def _emit(self, event: FeedEvent) -> None:
        while not self.stop.is_set():
            try:
                self.events.put(event, timeout=0.25)
                return
            except Full:
                continue

    def _history(self) -> None:
        if self.previous is None:
            self._emit(FeedFailure("history", "CALENDAR_PREVIOUS_SESSION_UNKNOWN"))
            return
        start = self.day - timedelta(days=self.config.history_days)
        while not self.stop.is_set():
            try:
                candles = []
                history = {}
                for symbol in self.config.security_ids:
                    if self.stop.is_set():
                        return
                    series = self.provider.history(symbol, start, self.day)
                    history[symbol] = prepare_history(series, symbol, self.previous)
                    candles.extend(series)
                self._emit(HistoryReady(self.previous, utc_now(), candles, history))
                return
            except MarketDataAccessError as exc:
                self._emit(FeedFailure("history", type(exc).__name__))
                return
            except MarketDataError as exc:
                self._emit(FeedFailure("history", type(exc).__name__))
                self.stop.wait(max(30, min(300, exc.retry_after)) if isinstance(exc, MarketDataRateLimited) else 30)
            except Exception:
                self._emit(FeedFailure("history", "WORKER_ERROR"))
                return

    def _stream(self) -> None:
        delay = 1.0
        while not self.stop.is_set():
            awaiting = set(self.config.security_ids)
            try:
                with closing(self.provider.stream(tuple(self.config.security_ids))) as ticks:
                    for tick in ticks:
                        if self.stop.is_set():
                            return
                        self._emit(TickReceived(tick, utc_now()))
                        awaiting.discard(tick.symbol)
                        if not awaiting:
                            delay = 1.0
                self._emit(FeedFailure("stream", "STREAM_ENDED"))
            except MarketDataAccessError as exc:
                self._emit(FeedFailure("stream", type(exc).__name__))
                return
            except MarketDataError as exc:
                self._emit(FeedFailure("stream", type(exc).__name__))
            except Exception:
                self._emit(FeedFailure("stream", "WORKER_ERROR"))
                return
            self.stop.wait(delay)
            delay = min(30.0, delay * 2)

    def drain(self) -> list[FeedEvent]:
        events = []
        for _ in range(512):
            try:
                events.append(self.events.get_nowait())
            except Empty:
                break
        return events


class LivePaperRuntime:
    def __init__(self, store: LiveStore, config: LivePaperConfig, calendar: NseCalendar):
        self.store = store
        self.config = config
        self.calendar = calendar
        self.ledger = PaperLedger(config)
        self.instance_id = uuid4().hex
        self.state = store.load()
        self._open_session: MarketSession | None = None
        self._fresh_symbols: set[str] = set()
        self._history: dict[str, StrategyHistory] = {}

    def _new_session(self, state: LiveState, day: date, now: datetime, orders: list[OrderResult]) -> None:
        if state.session == day:
            return
        equity, _ = self.ledger.valuation(state)
        state.intraday_hwm = max(0.0, equity)
        if state.session is None or (state.session.year, state.session.month) != (day.year, day.month):
            state.monthly_hwm = max(0.0, equity)
            state.monthly_frozen = False
        state.session_halted = state.monthly_frozen
        state.session = day
        state.evaluated.clear()
        for symbol, order in tuple(state.orders.items()):
            age = self.calendar.elapsed_sessions(order.placed_at.astimezone(IST).date(), day)
            if age is None or age > order.setup.expiry_bars:
                orders.append(self.ledger.finish(state, symbol, "EXPIRED", now))

    def _fresh(self, state: LiveState, now: datetime) -> bool:
        return len(self._fresh_symbols) == len(self.config.security_ids) and all(
            -2 <= (now - state.quotes[symbol].trade_at).total_seconds() < self.config.stale_after_seconds
            for symbol in self._fresh_symbols
        )

    def _stage(self, state: LiveState, now: datetime) -> None:
        if state.session_halted or not self._history or state.session is None:
            return
        equity, _ = self.ledger.valuation(state)
        for symbol, history in self._history.items():
            if symbol in state.evaluated:
                continue
            state.evaluated.add(symbol)
            if symbol in state.positions or symbol in state.orders:
                continue
            state.last_strategy_evaluation_at = now
            setup = scan_entry(symbol, history, equity, state.session)
            if setup is not None and state.quotes[symbol].price > setup.stop_loss:
                self.ledger.stage(state, setup, history, now)

    def _cancel_on_risk_halt(self, state: LiveState, now: datetime, orders: list[OrderResult]) -> None:
        if state.session_halted:
            for symbol in tuple(state.orders):
                orders.append(self.ledger.finish(state, symbol, "RISK_HALT", now))

    def _tick(
        self, state: LiveState, event: TickReceived, session: MarketSession, now: datetime,
        orders: list[OrderResult], trades: list[Trade],
    ) -> None:
        tick = event.tick
        if tick.symbol not in self.config.security_ids or not session.contains(tick.timestamp):
            return
        if not session.contains(event.received_at) or event.received_at > now:
            return
        if not -2 <= (now - tick.timestamp).total_seconds() < self.config.stale_after_seconds:
            return
        previous = state.quotes.get(tick.symbol)
        if previous is not None and tick.timestamp <= previous.trade_at:
            return
        quote = Quote(price=tick.price, trade_at=tick.timestamp, received_at=event.received_at)
        state.quotes[tick.symbol] = quote
        self._fresh_symbols.add(tick.symbol)
        if not self._fresh(state, now):
            return
        state.feed_status = "FRESH"
        if state.last_error and state.last_error.startswith("stream:"):
            state.last_error = None
        self.ledger.update_risk(state)
        if tick.symbol in state.positions:
            trade = self.ledger.exit(state, tick.symbol, quote)
            if trade is not None:
                trades.append(trade)
                self.ledger.update_risk(state)
        if not state.session_halted and self._history and tick.symbol in state.orders:
            result = self.ledger.fill(state, tick.symbol, quote)
            if result is not None:
                orders.append(result)
                self.ledger.update_risk(state)
        self._cancel_on_risk_halt(state, now, orders)

    def cycle(self, now: datetime, events: Iterable[FeedEvent] = (), *, stopping: bool = False) -> None:
        """Process a batch in event order and commit the account and journals together."""
        now = now.astimezone(timezone.utc)
        state = self.state.model_copy(deep=True)
        session = None if stopping else self.calendar.active(now)
        orders: list[OrderResult] = []
        trades: list[Trade] = []
        candles: list[DailyCandle] = []
        state.stopped = stopping
        state.session_open = session is not None
        if session != self._open_session:
            self._fresh_symbols.clear()
            self._history.clear()
            state.history_ready = False
            state.last_error = None
            state.feed_status = "CONNECTING" if session else "UNAVAILABLE"
            self._open_session = session
        if session is not None:
            self._new_session(state, session.day, now, orders)
            for event in events:
                if isinstance(event, TickReceived):
                    self._tick(state, event, session, now, orders, trades)
                elif isinstance(event, HistoryReady):
                    self._history = event.history
                    state.history_ready = True
                    if state.last_error and state.last_error.startswith("history:"):
                        state.last_error = None
                    state.history_as_of = event.as_of
                    state.history_received_at = event.received_at
                    candles = event.candles
                    for symbol, position in state.positions.items():
                        risk = position.entry_price - position.order.setup.stop_loss
                        close = self._history[symbol].bars[-1].close
                        if event.as_of >= position.entry_at.astimezone(IST).date() and close >= position.entry_price + 1.5 * risk:
                            position.stop = max(position.stop, round(position.entry_price + 0.10 * risk, 2))
                else:
                    state.last_error = f"{event.channel}: {event.reason}"
                    if event.channel == "stream":
                        self._fresh_symbols.clear()
                        state.feed_status = {
                            "MarketDataAccessError": "ACCESS_ERROR", "MarketDataRateLimited": "RATE_LIMITED",
                            "WORKER_ERROR": "ERROR",
                        }.get(event.reason, "RECONNECTING")
            if self._fresh(state, now):
                self._stage(state, now)
            elif state.feed_status == "FRESH":
                state.feed_status = "STALE"
        else:
            state.feed_status = "UNAVAILABLE"
            state.history_ready = False
            if not self.calendar.covers(now.astimezone(IST).date()):
                state.last_error = "NSE_CALENDAR_OUT_OF_COVERAGE"
        state.heartbeat_at = now
        state.runtime_instance_id = self.instance_id
        self.store.commit(state, orders, trades, candles)
        self.state = state

    def run(self, provider: MarketDataProvider, stop: Event) -> None:
        feed = None
        worker_session = None
        try:
            while not stop.is_set():
                now = utc_now()
                session = self.calendar.active(now)
                if session != worker_session:
                    if feed is not None:
                        feed.stop.set()
                    worker_session = session
                    feed = None if session is None else SessionFeed(
                        provider, self.config, session.day, self.calendar.previous_session(session.day),
                    )
                events = () if feed is None else feed.drain()
                self.cycle(utc_now(), events)
                stop.wait(1.0 if session is None else 0.25)
        finally:
            if feed is not None:
                feed.stop.set()
