"""Replay recorded NSE prices through the live paper engine.

The scan, risk checks, virtual fills and account are the live ones. Only the clock and the
price source differ. Prices between two recorded points are not known. The replay assumes the
price moved continuously between them, so an order, stop or target in between is hit at its own
level. Within one candle the unfavourable extreme comes first: the low for a holding, the high
for a stock with no holding.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from threading import Event

from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import DailyCandle, InvalidMarketData, MarketDataError, TradeTick
from alphacouncil.live.calendar import IST, NseCalendar, REGULAR
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import LiveState, RecordingInfo
from alphacouncil.live.runtime import HistoryReady, LivePaperRuntime, TickReceived, load_symbol
from alphacouncil.live.store import LiveStore
from alphacouncil.live.strategy import WARMUP_BARS

FORMAT = "alpha-council.recording.v1"
CACHE_SOURCE = "Yahoo Finance daily candles (repository cache)"
_SECOND = timedelta(seconds=1)
_NUDGE = 1e-9


class ReplayError(Exception):
    """A recording or replay database cannot be used. The message is safe to show."""


@dataclass(frozen=True)
class PriceBar:
    start: datetime
    length: timedelta
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class RecordedMarket:
    source: str
    security_ids: dict[str, int]
    daily: dict[str, list[DailyCandle]]
    intraday: dict[str, dict[date, list[PriceBar]]] = field(default_factory=dict)
    minutes: int | None = None

    @property
    def sessions(self) -> list[date]:
        """Days on which most of the recorded stocks traded, so one stray candle adds no session."""
        counts: dict[date, int] = defaultdict(int)
        for candles in self.daily.values():
            for candle in candles:
                counts[candle.session] += 1
        most = max(counts.values(), default=0)
        return sorted(day for day, count in counts.items() if count * 2 > most)

    def calendar(self) -> NseCalendar:
        """The sessions that really happened, including special ones."""
        days = self.sessions
        traded = set(days)
        span = (days[0] + timedelta(days=n) for n in range((days[-1] - days[0]).days + 1))
        return NseCalendar(days[0], days[-1], frozenset(), {
            day: REGULAR if day in traded else None for day in span
        })

    def bars(self, symbol: str, day: date) -> list[PriceBar]:
        if recorded := self.intraday.get(symbol, {}).get(day):
            return recorded
        candle = next((c for c in self.daily[symbol] if c.session == day), None)
        if candle is None:
            return []
        opens, closes = (datetime.combine(day, t, IST) for t in REGULAR)
        return [PriceBar(opens, closes - opens, candle.open, candle.high, candle.low, candle.close)]


def load_market(path: Path, security_ids: dict[str, int]) -> RecordedMarket:
    """Read a recording made by `record`, or a folder of the repository's cached daily candles."""
    try:
        return _load_cache(path, security_ids) if path.is_dir() else _load_recording(path, security_ids)
    except OSError as exc:
        raise ReplayError(f"Cannot read the recorded prices at {path}") from exc
    except (KeyError, TypeError, ValueError, AttributeError, MarketDataError) as exc:
        raise ReplayError(f"{path} is not a usable market recording") from exc


def _load_cache(folder: Path, security_ids: dict[str, int]) -> RecordedMarket:
    daily = {}
    for file in sorted(folder.glob("*_2y.json")):
        rows = json.loads(file.read_text(encoding="utf-8"))
        symbol = file.name.removesuffix("_2y.json")
        if symbol not in security_ids or not rows:
            continue
        candles = []
        for row in rows:
            try:
                candles.append(DailyCandle(symbol, date.fromisoformat(row["timestamp"]), *(
                    row[name] for name in ("open", "high", "low", "close", "volume"))))
            except InvalidMarketData:
                continue  # A missing quote is a session without a price for this stock.
        daily[symbol] = candles
    if not daily:
        raise ReplayError("No cached candles for the configured symbols")
    return RecordedMarket(CACHE_SOURCE, {symbol: security_ids[symbol] for symbol in daily}, daily)


def _load_recording(path: Path, security_ids: dict[str, int]) -> RecordedMarket:
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("format") != FORMAT:
        raise ReplayError(f"{path} is not an Alpha Council market recording")
    minutes = document["minutes"]
    daily = {
        symbol: [DailyCandle(symbol, date.fromisoformat(day), *prices) for day, *prices in rows]
        for symbol, rows in document["daily"].items() if symbol in security_ids
    }
    if not daily:
        raise ReplayError("The recording has none of the configured symbols")
    intraday: dict[str, dict[date, list[PriceBar]]] = {}
    for symbol in daily:
        rows = document["intraday"].get(symbol, [])
        by_day: dict[date, list[PriceBar]] = defaultdict(list)
        for epoch, *prices in rows:
            start = datetime.fromtimestamp(epoch, IST)
            by_day[start.date()].append(PriceBar(start, timedelta(minutes=minutes), *prices))
        intraday[symbol] = dict(by_day)
    return RecordedMarket(document["source"], {symbol: security_ids[symbol] for symbol in daily}, daily, intraday, minutes)


def record(
    provider: DhanMarketDataProvider, config: LivePaperConfig, path: Path, *, sessions: int, minutes: int,
    today: date, report: Callable[[str], None] = lambda _: None,
) -> dict:
    """Save completed Dhan sessions, with the daily history the scan needs before them."""
    span = config.history_days + sessions * 2
    daily, intraday, failed = {}, {}, {}
    for symbol in config.security_ids:
        try:
            candles = provider.history(symbol, today - timedelta(days=span), today)
            if not candles:
                raise InvalidMarketData("No daily candles")
            first = candles[max(0, len(candles) - sessions)].session
            bars = provider.intraday(symbol, first, candles[-1].session, minutes)
        except InvalidMarketData as exc:
            failed[symbol] = str(exc)
            continue
        opens, closes = REGULAR
        daily[symbol] = candles
        # The closing auction prints outside the continuous session that the engine trades.
        intraday[symbol] = [
            (epoch, bar.open, bar.high, bar.low, bar.close) for epoch, bar in bars
            if opens <= datetime.fromtimestamp(epoch, IST).time() < closes
        ]
        report(symbol)
    if not daily:
        raise ReplayError("Dhan returned no usable candles, so nothing was saved")
    _save(path, f"DhanHQ {minutes}-minute candles", daily, intraday, minutes)
    return {
        "file": str(path), "symbols": len(daily), "failed": failed,
        "last_session": max(candles[-1].session for candles in daily.values()).isoformat(),
    }


def _save(
    path: Path, source: str, daily: dict[str, list[DailyCandle]], intraday: dict[str, list[tuple]], minutes: int,
) -> None:
    document = {
        "format": FORMAT, "source": source, "recorded_utc": datetime.now(timezone.utc).isoformat(),
        "minutes": minutes,
        "daily": {symbol: [[c.session.isoformat(), c.open, c.high, c.low, c.close, c.volume] for c in candles]
                  for symbol, candles in daily.items()},
        "intraday": intraday,
    }
    pending = path.with_name(path.name + ".tmp")
    pending.write_text(json.dumps(document, allow_nan=False), encoding="utf-8")
    pending.replace(path)


def _levels(bot: LivePaperRuntime, symbol: str, before: float, after: float) -> list[float]:
    """Prices between two recorded points at which the virtual broker would have acted."""
    state = bot.state
    if position := state.positions.get(symbol):
        slip = bot.ledger.slip(position.order, position.shares, 1.0)
        target = position.order.setup.target_price / (1 - slip) * (1 + _NUDGE)
        if after <= position.stop < before:
            return [position.stop]
        return [target] if before < target <= after else []
    if order := state.orders.get(symbol):
        limit = order.setup.limit_price / (1 + bot.ledger.slip(order, order.shares, 1.0)) * (1 - _NUDGE)
        return [level for level in (limit, order.setup.stop_loss) if after <= level < before]
    return []


class Replay:
    def __init__(self, market: RecordedMarket, store: LiveStore, config: LivePaperConfig, sessions: int):
        self.market = market
        self.config = config
        self.calendar = market.calendar()
        # The scan needs a full history window before the first replayed day.
        days = market.sessions[WARMUP_BARS + 1:]
        self.days = days[-sessions:]
        if not self.days:
            raise ReplayError("The recording is too short to replay")
        self.bot = LivePaperRuntime(store, config, self.calendar)
        if self.bot.state.heartbeat_at is not None:
            raise ReplayError("Use a new database for each replay")
        self.last_candle: dict[str, date] = {}
        detail = f"{market.minutes}-minute candles" if market.minutes else "daily open, high, low and close"
        self.bot.state.recording = RecordingInfo(
            source=market.source, price_path=detail, first_session=self.days[0], last_session=self.days[-1],
            sessions=len(self.days),
        )

    def _history(self, day: date, now: datetime) -> HistoryReady:
        previous = self.calendar.previous_session(day)
        start = day - timedelta(days=self.config.history_days)
        history, failed, candles = {}, {}, []
        for symbol, recorded in self.market.daily.items():
            try:
                series, gap, ready = load_symbol(
                    [c for c in recorded if start <= c.session < day], self.config, symbol, previous)
            except MarketDataError as exc:
                failed[symbol] = f"HISTORY_{type(exc).__name__}"
                continue
            if ready is None:
                failed[symbol] = f"CHECK_PRICE_GAP_{gap.isoformat()}"
            else:
                history[symbol] = ready
            candles += [c for c in series if c.session > self.last_candle.get(symbol, date.min)]
            self.last_candle[symbol] = series[-1].session
        return HistoryReady(previous, now, candles, history, failed)

    def _cycle(self, now: datetime, events: list, *, stopping: bool = False) -> None:
        self.bot.state.recording.wall_heartbeat_at = datetime.now(timezone.utc)
        self.bot.cycle(now, events, stopping=stopping)

    def _play_session(self, day: date, seconds: float, stop: Event) -> None:
        slots: dict[tuple[datetime, timedelta], dict[str, PriceBar]] = defaultdict(dict)
        for symbol in self.market.daily:
            for bar in self.market.bars(symbol, day):
                slots[bar.start, bar.length][symbol] = bar
        session = self.calendar.session(day)
        prices: dict[str, float] = {}
        steps = len(slots) * 4
        self._cycle(session.opens + _SECOND, [self._history(day, session.opens + _SECOND)])
        for (start, length), bars in sorted(slots.items()):
            holding = set(self.bot.state.positions)
            for step in range(4):
                if stop.is_set():
                    return
                now = min(start + length * step / 3 + 9 * _SECOND, start + length - _SECOND, session.closes - _SECOND)
                self._cycle(now, self._ticks(bars, step, holding, prices, now))
                stop.wait(seconds / steps)

    def _ticks(self, bars: dict[str, PriceBar], step: int, holding: set[str], prices: dict[str, float], now: datetime):
        def tick(symbol: str, price: float, when: datetime) -> TickReceived:
            return TickReceived(TradeTick(symbol, when.astimezone(timezone.utc), price), when)

        # Every holding needs a current price before the engine may add risk, so holdings come first.
        order = sorted(bars, key=lambda symbol: symbol not in self.bot.state.positions)
        carried = [tick(symbol, prices[symbol], now - 3 * _SECOND) for symbol in order if symbol in prices]
        crossed, reached = [], []
        for symbol in order:
            bar = bars[symbol]
            low_first = symbol in holding
            price = (bar.open, bar.low if low_first else bar.high, bar.high if low_first else bar.low, bar.close)[step]
            if symbol in prices:
                levels = _levels(self.bot, symbol, prices[symbol], price)
                crossed += [tick(symbol, level, now - (2 - n) * _SECOND) for n, level in enumerate(levels)]
            reached.append(tick(symbol, price, now))
            prices[symbol] = price
        return carried + crossed + reached

    def run(self, seconds_per_session: float, stop: Event, report: Callable[[LiveState], None] | None = None) -> None:
        for number, day in enumerate(self.days, 1):
            self._play_session(day, seconds_per_session, stop)
            if stop.is_set():
                break
            self.bot.state.recording.sessions_done = number
            if report:
                report(self.bot.state)
        else:
            self.bot.state.recording.finished = True
        last = self.bot.state.session or self.days[0]
        self._cycle(datetime.combine(last, time(15, 31), IST), [], stopping=True)
