"""Session supervisor and tick-driven paper account."""

from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from queue import Empty, Full, Queue
from threading import Event, Thread
from uuid import uuid4

from alphacouncil.data.provider import (
    DailyCandle, MarketDataAccessError, MarketDataError, MarketDataProvider,
    MarketDataRateLimited, TradeTick,
)
from alphacouncil.execution.entry_rules import sector_support
from alphacouncil.live.calendar import IST, MarketSession, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.corporate_actions import adjust_candles, is_large_gap, unchecked_gap
from alphacouncil.live.ledger import DailyEquity, LiveState, OrderResult, PaperLedger, Quote, Trade
from alphacouncil.live.store import LiveStore
from alphacouncil.live.strategy import StrategyHistory, prepare_history, scan_entry
from alphacouncil.live.version import STRATEGY_VERSION


class RecordedAccountError(Exception):
    """A replay database was opened for live prices."""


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
    failed: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class FeedFailure:
    channel: str
    reason: str


FeedEvent = TickReceived | HistoryReady | FeedFailure


def load_symbol(
    candles: list[DailyCandle], config: LivePaperConfig, symbol: str, previous: date,
) -> tuple[list[DailyCandle], date | None, StrategyHistory | None]:
    """Return adjusted candles, the date of an unchecked price gap, and the history if it is usable."""
    actions = config.corporate_actions.get(symbol, {})
    series = adjust_candles(candles, actions)
    gap = unchecked_gap(series, actions)
    return series, gap, prepare_history(series, symbol, previous) if gap is None else None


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
        pending = list(self.config.security_ids)
        history: dict[str, StrategyHistory] = {}
        failed: dict[str, str] = {}
        candles: list[DailyCandle] = []
        wait = 30.0
        while pending and not self.stop.is_set():
            limited = None
            loaded = len(history)
            try:
                for symbol in tuple(pending):
                    if self.stop.is_set():
                        return
                    try:
                        series, gap, ready = load_symbol(
                            self.provider.history(symbol, start, self.day), self.config, symbol, self.previous)
                        if ready is not None:
                            history[symbol] = ready
                    except (MarketDataAccessError, MarketDataRateLimited):
                        raise
                    except MarketDataError as exc:  # One unusable stock must not stop the others.
                        failed[symbol] = f"HISTORY_{type(exc).__name__}"
                        continue
                    pending.remove(symbol)
                    candles.extend(series)
                    failed.pop(symbol, None)
                    if gap is not None:
                        failed[symbol] = f"CHECK_PRICE_GAP_{gap.isoformat()}"
            except MarketDataRateLimited as exc:
                limited = exc
            except MarketDataAccessError as exc:
                self._emit(FeedFailure("history", type(exc).__name__))
                return
            except Exception:
                self._emit(FeedFailure("history", "WORKER_ERROR"))
                return
            # Entries compare stocks with their sector, so wait until every stock was tried.
            if limited is None:
                self._emit(HistoryReady(self.previous, utc_now(), candles, dict(history), dict(failed)))
                candles = []
            if limited is not None or not history:
                reason = type(limited).__name__ if limited else next(iter(failed.values()))
                self._emit(FeedFailure("history", reason))
            if not pending:
                return
            wait = 30.0 if len(history) > loaded else wait
            self.stop.wait(max(30, min(300, limited.retry_after)) if limited else wait)
            wait = min(900.0, wait * 2)

    def _stream(self) -> None:
        delay = 1.0
        while not self.stop.is_set():
            try:
                with closing(self.provider.stream(tuple(self.config.security_ids))) as ticks:
                    for tick in ticks:
                        if self.stop.is_set():
                            return
                        self._emit(TickReceived(tick, utc_now()))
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
        self._ready_at: datetime | None = None
        # A restart is how the operator answers a price check, so look at those stocks again.
        self.state.evaluated -= {s for s, reason in self.state.skipped.items() if reason.startswith("CHECK_")}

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
        state.decisions.clear()
        state.skipped.clear()
        for symbol, order in tuple(state.orders.items()):
            age = self.calendar.elapsed_sessions(order.placed_at.astimezone(IST).date(), day)
            if age is None or age > order.setup.expiry_bars:
                orders.append(self.ledger.finish(state, symbol, "EXPIRED", now))

    def _factors(self, symbol: str, after: date | None, day: date) -> set[float]:
        """Multipliers that took effect since an earlier session. An ex-date can fall on a holiday."""
        return {
            factor for ex_date, factor in self.config.corporate_actions.get(symbol, {}).items()
            if ex_date == day or (after is not None and after < ex_date < day)
        }

    def _ex_date(self, symbol: str, day: date) -> bool:
        return any(factor != 1 for factor in self._factors(symbol, self.calendar.previous_session(day), day))

    def _apply_actions(self, state: LiveState, day: date, now: datetime, orders: list[OrderResult]) -> None:
        """Apply each operator-entered action once, to holdings and quotes from before its ex-date."""
        for symbol, actions in self.config.corporate_actions.items():
            for ex_date, factor in sorted(actions.items()):
                key = f"{symbol}:{ex_date}"
                if ex_date > day or key in state.applied_actions:
                    continue
                state.applied_actions.add(key)
                quote = state.quotes.get(symbol)
                position = state.positions.get(symbol)
                order = state.orders.get(symbol)
                if factor != 1 and order is not None and order.placed_at.astimezone(IST).date() < ex_date:
                    orders.append(self.ledger.finish(state, symbol, "CORPORATE_ACTION", now))
                if position is not None and position.entry_at.astimezone(IST).date() < ex_date:
                    self.ledger.adjust_position(state, symbol, factor)
                if quote is not None and quote.trade_at.astimezone(IST).date() < ex_date:
                    quote.price /= factor
                    state.paused.pop(symbol, None)
                    seen = state.paused_quotes.pop(symbol, None)
                    # A move confirmed as real is the new reference, or it would hide the next jump.
                    if factor == 1 and seen is not None and seen.trade_at.astimezone(IST).date() >= ex_date:
                        state.quotes[symbol] = seen

    def _hold_for_gap(
        self, state: LiveState, tick: TradeTick, day: date, now: datetime, orders: list[OrderResult],
    ) -> bool:
        """Stop acting on a held stock whose price jumped overnight, until the operator checks it.

        An unrecorded bonus or split looks like a crash and would otherwise trigger the stop.
        """
        symbol = tick.symbol
        quote = Quote(price=tick.price, trade_at=tick.timestamp, received_at=now)
        if symbol in state.paused:
            seen = state.paused_quotes.get(symbol)
            if seen is not None and seen.trade_at.astimezone(IST).date() == day and tick.timestamp > seen.trade_at:
                state.paused_quotes[symbol] = quote
            return True
        previous = state.quotes.get(symbol)
        if previous is None or not is_large_gap(previous.price, tick.price):
            return False
        last_day = previous.trade_at.astimezone(IST).date()
        if last_day == day or 1 in self._factors(symbol, last_day, day):
            return False
        if symbol in state.orders:
            orders.append(self.ledger.finish(state, symbol, "PRICE_GAP", now))
        if symbol not in state.positions:
            return False
        state.paused[symbol] = f"CHECK_PRICE_GAP_{day.isoformat()}"
        state.paused_quotes[symbol] = quote
        return True

    def _fresh(self, state: LiveState, symbol: str, now: datetime) -> bool:
        return symbol in self._fresh_symbols and (
            -2 <= (now - state.quotes[symbol].trade_at).total_seconds() < self.config.stale_after_seconds
        )

    def _marks_fresh(self, state: LiveState, now: datetime) -> bool:
        """New risk and drawdown checks need a current price for every holding that is not paused."""
        return all(self._fresh(state, symbol, now) for symbol in state.positions if symbol not in state.paused)

    def _stage(self, state: LiveState, now: datetime) -> None:
        if state.session_halted or state.operator_stop or not self._history or state.session is None or not self._marks_fresh(state, now):
            return
        ready = {symbol for symbol in self._history if self._fresh(state, symbol, now)}
        self._ready_at = self._ready_at or now
        # Give every stock one freshness window, so config order decides who gets the cash first.
        if len(ready) < len(self._history) and (
            (now - self._ready_at).total_seconds() < self.config.stale_after_seconds
        ):
            return
        waiting = [symbol for symbol in self._history if symbol in ready and symbol not in state.evaluated]
        if not waiting:
            return
        equity, _ = self.ledger.valuation(state)
        support = sector_support({symbol: history.bars for symbol, history in self._history.items()})
        for symbol in waiting:
            history = self._history[symbol]
            state.evaluated.add(symbol)
            if symbol in state.positions or symbol in state.orders:
                state.decisions[symbol] = "IN_POSITION" if symbol in state.positions else "ORDER_WAITING"
                continue
            state.last_strategy_evaluation_at = now
            price = state.quotes[symbol].price
            if self._ex_date(symbol, state.session):
                state.skipped[symbol] = "EX_DATE"
                state.decisions[symbol] = "PAUSED"
                continue
            if is_large_gap(history.bars[-1].close, price) and (
                1 not in self._factors(symbol, state.history_as_of, state.session)
            ):
                state.skipped[symbol] = f"CHECK_PRICE_GAP_{state.session.isoformat()}"
                state.decisions[symbol] = "PAUSED"
                continue
            setup = scan_entry(symbol, history, equity, state.session, support[symbol])
            if setup is None:
                state.decisions[symbol] = "NO_SETUP"
            elif price <= setup.stop_loss:
                state.decisions[symbol] = "PRICE_BELOW_STOP"
            else:
                staged = self.ledger.stage(state, setup, history, now)
                state.decisions[symbol] = "ORDER_PLACED" if staged else "RISK_LIMIT"

    def _cancel_on_halt(self, state: LiveState, now: datetime, orders: list[OrderResult]) -> None:
        if state.operator_stop or state.session_halted:
            status = "OPERATOR_STOP" if state.operator_stop else "RISK_HALT"
            for symbol in tuple(state.orders):
                orders.append(self.ledger.finish(state, symbol, status, now))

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
        state.feed_status = "FRESH"
        if state.last_error and state.last_error.startswith("stream:"):
            state.last_error = None
        if self._hold_for_gap(state, tick, session.day, now, orders):
            return
        quote = Quote(price=tick.price, trade_at=tick.timestamp, received_at=event.received_at)
        state.quotes[tick.symbol] = quote
        self._fresh_symbols.add(tick.symbol)
        if self._marks_fresh(state, now):
            self.ledger.update_risk(state)
        if tick.symbol in state.positions:
            trade = self.ledger.exit(state, tick.symbol, quote)
            if trade is not None:
                trades.append(trade)
                if self._marks_fresh(state, now):
                    self.ledger.update_risk(state)
        if not state.session_halted and tick.symbol in self._history and tick.symbol in state.orders and (
            self._marks_fresh(state, now)
        ):
            result = self.ledger.fill(state, tick.symbol, quote)
            if result is not None:
                orders.append(result)
                self.ledger.update_risk(state)
        self._cancel_on_halt(state, now, orders)

    def cycle(self, now: datetime, events: Iterable[FeedEvent] = (), *, stopping: bool = False) -> None:
        """Process a batch in event order and commit the account and journals together."""
        now = now.astimezone(timezone.utc)
        state = self.state.model_copy(deep=True)
        session = None if stopping else self.calendar.active(now)
        orders: list[OrderResult] = []
        trades: list[Trade] = []
        candles: list[DailyCandle] = []
        daily = None
        state.strategy_version = STRATEGY_VERSION
        state.stopped = stopping
        state.operator_stop = self.store.operator_stopped()
        if state.operator_stop:  # Also outside market hours, and before any price can fill an order.
            self._cancel_on_halt(state, now, orders)
        state.session_open = session is not None
        if session != self._open_session:
            self._fresh_symbols.clear()
            self._history.clear()
            self._ready_at = None
            state.history_ready = False
            state.last_error = None
            state.feed_status = "CONNECTING" if session else "UNAVAILABLE"
            self._open_session = session
        if session is not None:
            self._new_session(state, session.day, now, orders)
            self._apply_actions(state, session.day, now, orders)
            for event in events:
                if isinstance(event, TickReceived):
                    self._tick(state, event, session, now, orders, trades)
                elif isinstance(event, HistoryReady):
                    self._history = event.history
                    state.history_ready = bool(event.history)
                    for symbol in event.history.keys() - state.evaluated:
                        state.skipped.pop(symbol, None)
                    state.skipped.update(event.failed)
                    if state.last_error and state.last_error.startswith("history:"):
                        state.last_error = None
                    if event.history:
                        state.history_as_of = event.as_of
                        state.history_received_at = event.received_at
                    candles.extend(event.candles)
                    for symbol, position in state.positions.items():
                        # On the ex-date the prior close may still be on the old basis.
                        if symbol not in self._history or symbol in state.paused or self._ex_date(symbol, session.day):
                            continue
                        risk = position.entry_price - position.order.setup.stop_loss
                        close = self._history[symbol].bars[-1].close
                        if event.as_of >= position.entry_at.astimezone(IST).date() and close >= position.entry_price + 1.5 * risk:
                            position.stop = max(position.stop, round(position.entry_price + 0.10 * risk, 2))
                else:
                    # Only new history clears a history error. A stream error also shows in feed_status.
                    if event.channel == "history" or not (state.last_error or "").startswith("history:"):
                        state.last_error = f"{event.channel}: {event.reason}"
                    if event.channel == "stream":
                        self._fresh_symbols.clear()
                        self._ready_at = None
                        state.feed_status = {
                            "MarketDataAccessError": "ACCESS_ERROR", "MarketDataRateLimited": "RATE_LIMITED",
                            "WORKER_ERROR": "ERROR",
                        }.get(event.reason, "RECONNECTING")
            if any(self._fresh(state, symbol, now) for symbol in self._fresh_symbols):
                self._stage(state, now)
                if self._marks_fresh(state, now):
                    equity, exposure = self.ledger.valuation(state)
                    daily = DailyEquity(
                        session=session.day, recorded_at=now, equity=equity, cash=state.cash, exposure=exposure,
                        open_positions=len(state.positions), estimated=bool(state.paused),
                        strategy_version=STRATEGY_VERSION,
                    )
            elif state.feed_status == "FRESH":
                state.feed_status = "STALE"
        else:
            state.feed_status = "UNAVAILABLE"
            state.history_ready = False
            if not self.calendar.covers(now.astimezone(IST).date()):
                state.last_error = "NSE_CALENDAR_OUT_OF_COVERAGE"
        state.heartbeat_at = now
        state.runtime_instance_id = self.instance_id
        self.store.commit(state, orders, trades, candles, daily)
        self.state = state

    def run(self, provider: MarketDataProvider, stop: Event) -> None:
        if self.state.recording is not None:
            raise RecordedAccountError("This account replays recorded prices. Use another database for live paper trading")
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
