"""Walk-forward windows and a conservative daily execution model for the live strategy."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from math import inf, nextafter, prod, sqrt
from statistics import fmean, stdev

from alphacouncil.data.provider import DailyCandle, InvalidMarketData
from alphacouncil.live.calendar import IST, MarketSession, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import LiveState, PaperLedger, Quote, Trade
from alphacouncil.live.strategy import StrategyHistory, prepare_history, scan_entry
from alphacouncil.validation.data import Panel


@dataclass(frozen=True)
class Window:
    name: str
    start: int
    stop: int


def walk_forward(sessions: int, warmup: int, step: int, holdout: int) -> tuple[Window, ...]:
    if warmup < 31 or step < 1 or holdout < 1 or sessions <= warmup + holdout:
        raise ValueError("Need at least 31 warmup sessions, a walk-forward evaluation, and a final holdout")
    boundary = sessions - holdout
    development = tuple(Window(f"walk_forward_{n:02}", start, min(start + step, boundary))
                        for n, start in enumerate(range(warmup, boundary, step), start=1))
    return (*development, Window("final_holdout", boundary, sessions))


@dataclass(frozen=True)
class Costs:
    name: str
    slippage_bps: float
    fee_multiplier: float


COSTS = (
    Costs("baseline", 5, 1), Costs("low", 2, 0.75), Costs("elevated", 10, 1.25), Costs("stress", 20, 1.50),
)


class ReplayLedger(PaperLedger):
    def __init__(self, symbols: tuple[str, ...], capital: float, costs: Costs):
        config = LivePaperConfig(security_ids={symbol: i for i, symbol in enumerate(symbols, 1)},
                                 initial_capital=capital, slippage_bps=costs.slippage_bps)
        super().__init__(config)
        self.fee_multiplier = costs.fee_multiplier

    def fee(self, shares: int, price: float, *, buy: bool) -> float:
        return round(super().fee(shares, price, buy=buy) * self.fee_multiplier, 2)

    def cash_required(self, shares: int, price: float) -> float:
        if not shares:
            return 0.0
        return round(super().cash_required(shares, price)
                     + self.friction.dp_charge_per_debit * (self.fee_multiplier - 1), 2)

    def reserved(self, state: LiveState, *, exclude: str | None = None) -> float:
        return round(super().reserved(state, exclude=exclude) + self.friction.dp_charge_per_debit
                     * len(state.positions) * (self.fee_multiplier - 1), 2)


@dataclass(frozen=True)
class EquityDay:
    session: date
    equity: float
    cash: float
    exposure: float
    buy_and_hold: float
    cash_benchmark: float
    regime: str
    missing_symbols: tuple[str, ...]
    entry_halted: bool


@dataclass(frozen=True)
class ReplayTrade:
    trade: Trade
    entry_equity: float
    exit_event: str
    simultaneous_barriers: bool
    stop_shortfall: float


@dataclass
class Replay:
    days: list[EquityDay]
    trades: list[ReplayTrade]
    decisions: list[tuple[date, str, date]]
    state: LiveState


class Study:
    def __init__(self, panel: Panel, calendar: NseCalendar, capital: float):
        self.panel = panel
        self.calendar = calendar
        self.capital = round(capital, 2)
        self._history: dict[date, dict[str, StrategyHistory]] = {}
        self._regime: dict[date, str] = {}

    def history(self, index: int) -> dict[str, StrategyHistory]:
        day = self.panel.sessions[index]
        if day not in self._history:
            warmup = day - timedelta(days=180)
            prior = self.panel.sessions[index - 1]
            lookback = [self.panel.bars.get(session, {}) for session in self.panel.sessions[:index] if session >= warmup]
            features = {}
            for symbol in self.panel.symbols:
                candles = [rows[symbol].candle for rows in lookback if symbol in rows]
                try:
                    features[symbol] = prepare_history(candles, symbol, prior)
                except InvalidMarketData:
                    continue
            self._history[day] = features
        return self._history[day]

    def regime(self, index: int) -> str:
        day = self.panel.sessions[index]
        if day not in self._regime:
            historical = self.panel.sessions[max(0, index - 21):index]
            values = []
            for left, right in zip(historical, historical[1:]):
                before, after = self.panel.bars[left], self.panel.bars[right]
                if len(before) != len(self.panel.symbols) or len(after) != len(self.panel.symbols):
                    break
                values.append(fmean(after[s].candle.close / before[s].candle.close - 1 for s in self.panel.symbols))
            label = "UNCLASSIFIED"
            if len(values) == 20:
                change = prod(1 + value for value in values) - 1
                trend = "UP" if change >= 0.02 else ("DOWN" if change <= -0.02 else "SIDEWAYS")
                label = f"{trend}_{'HIGH_VOL' if stdev(values) * sqrt(252) >= 0.20 else 'LOW_VOL'}"
            self._regime[day] = label
        return self._regime[day]

    def run(self, window: Window, costs: Costs) -> Replay:
        if not 1 <= window.start < window.stop <= len(self.panel.sessions):
            raise ValueError("Replay window requires prior history and at least one evaluation session")
        ledger = ReplayLedger(self.panel.symbols, self.capital, costs)
        capital = ledger.config.initial_capital
        state = LiveState(cash=capital, peak_equity=capital, intraday_hwm=capital, monthly_hwm=capital)
        replay = Replay([], [], [], state)
        entry_equities: dict[int, float] = {}
        benchmark = BuyAndHold(ledger, capital, self.panel.symbols)
        for index in range(window.start, window.stop):
            day = self.panel.sessions[index]
            session = self.calendar.session(day)
            if session is None:
                raise ValueError(f"Replay session {day} is absent from the calendar")
            bars = {symbol: bar.candle for symbol, bar in self.panel.bars[day].items()}
            missing = tuple(symbol for symbol in self.panel.symbols if symbol not in bars)
            history = self.history(index)
            self._reset_day(state, ledger, day)
            if not missing:
                _match_session(ledger, replay, session, bars, history, self.panel.sessions[index - 1], entry_equities)
            for symbol, bar in bars.items():
                state.quotes[symbol] = _quote(bar.close, session.closes)
            if not missing:
                _check_risk(ledger, state)
            equity, exposure = ledger.valuation(state)
            buy_and_hold = benchmark.update(bars, history)
            replay.days.append(EquityDay(
                day, equity, state.cash, exposure, buy_and_hold, capital, self.regime(index), missing,
                state.session_halted,
            ))
        return replay

    def _reset_day(self, state: LiveState, ledger: PaperLedger, day: date) -> None:
        equity, _ = ledger.valuation(state)
        state.intraday_hwm = equity
        if state.session is None or (state.session.year, state.session.month) != (day.year, day.month):
            state.monthly_hwm = equity
            state.monthly_frozen = False
        state.session = day
        state.session_halted = state.monthly_frozen
        for symbol, order in tuple(state.orders.items()):
            age = self.calendar.elapsed_sessions(order.placed_at.astimezone(IST).date(), day)
            if age is None or age > order.setup.expiry_bars:
                del state.orders[symbol]


def _quote(price: float, when: datetime) -> Quote:
    # Modeled event time for deterministic ledger sequencing. No tick is manufactured.
    epoch = when.astimezone(timezone.utc)
    return Quote(price=price, trade_at=epoch, received_at=epoch)


def _check_risk(ledger: PaperLedger, state: LiveState) -> None:
    ledger.update_risk(state)
    if state.session_halted:
        state.orders.clear()


def _record_exit(ledger: PaperLedger, replay: Replay, entry_equities: dict[int, float], symbol: str,
                 quote: Quote, event: str, both: bool = False) -> None:
    state = replay.state
    position = state.positions[symbol]
    trade = ledger.exit(state, symbol, quote)
    if trade is not None:
        state.quotes[symbol] = quote
        shortfall = max(0.0, position.stop - trade.exit_price) * position.shares if "STOP" in trade.exit_reason else 0.0
        replay.trades.append(ReplayTrade(trade, entry_equities.pop(position.order.order_id), event, both, shortfall))


def _try_entry(ledger: PaperLedger, state: LiveState, entry_equities: dict[int, float], symbol: str, quote: Quote) -> bool:
    equity, _ = ledger.valuation(state)
    result = ledger.fill(state, symbol, quote)
    if result is None or result.status != "FILLED":
        return False
    state.quotes[symbol] = quote
    entry_equities[result.order.order_id] = equity
    return True


def _match_session(
    ledger: ReplayLedger, replay: Replay, session: MarketSession, bars: dict[str, DailyCandle],
    history: dict[str, StrategyHistory], prior: date, entry_equities: dict[int, float],
) -> None:
    state = replay.state
    opens, intraday, targets = session.opens, session.opens + timedelta(seconds=1), session.closes - timedelta(seconds=1)
    for symbol, bar in bars.items():
        state.quotes[symbol] = _quote(bar.open, opens)
    existing = tuple(sorted(state.positions))
    history_ready = len(history) == len(bars)
    for symbol in existing:
        position = state.positions[symbol]
        if history_ready and prior >= position.entry_at.astimezone(IST).date():
            close = history[symbol].bars[-1].close
            risk = position.entry_price - position.order.setup.stop_loss
            if close >= position.entry_price + 1.5 * risk:
                position.stop = max(position.stop, round(position.entry_price + 0.10 * risk, 2))
        _record_exit(ledger, replay, entry_equities, symbol, state.quotes[symbol], "OPEN")
    _check_risk(ledger, state)

    if history_ready:
        for symbol in sorted(state.orders):
            if state.session_halted:
                break
            if _try_entry(ledger, state, entry_equities, symbol, state.quotes[symbol]):
                _check_risk(ledger, state)
        for symbol in sorted(bars):
            if state.session_halted or symbol in state.positions or symbol in state.orders:
                continue
            equity, _ = ledger.valuation(state)
            replay.decisions.append((session.day, symbol, prior))
            setup = scan_entry(symbol, history[symbol], equity, session.day)
            if setup is not None and bars[symbol].open > setup.stop_loss:
                ledger.stage(state, setup, history[symbol], opens)

    # Daily OHLC cannot order wick events. Stops take priority and favorable exits
    # cannot release buying power for intraday entries in this model.
    for symbol, position in tuple(sorted(state.positions.items())):
        if bars[symbol].low <= position.stop:
            both = bars[symbol].high >= position.order.setup.target_price
            _record_exit(ledger, replay, entry_equities, symbol, _quote(position.stop, intraday), "INTRADAY_STOP", both)
    _check_risk(ledger, state)

    if history_ready:
        for symbol in sorted(state.orders):
            if state.session_halted:
                break
            order = state.orders[symbol]
            # Require penetration through the modeled adverse fill adjustment.
            limit_reference = nextafter(order.setup.limit_price / (1 + ledger._slip(order, 1.0)), 0.0)
            reference = min(limit_reference, bars[symbol].high)
            if bars[symbol].low > reference:
                continue
            if _try_entry(ledger, state, entry_equities, symbol, _quote(reference, intraday)):
                position = state.positions[symbol]
                if bars[symbol].low <= position.stop:
                    stop_time = intraday + timedelta(microseconds=1)
                    both = bars[symbol].high >= position.order.setup.target_price
                    _record_exit(ledger, replay, entry_equities, symbol, _quote(position.stop, stop_time), "ENTRY_BAR_STOP", both)
                _check_risk(ledger, state)

    for symbol in existing:
        position = state.positions.get(symbol)
        if position is None or position.entry_at.astimezone(IST).date() == session.day:
            continue
        target_reference = nextafter(position.order.setup.target_price / (1 - ledger._slip(position.order, 1.0)), inf)
        if bars[symbol].high >= target_reference:
            _record_exit(ledger, replay, entry_equities, symbol, _quote(target_reference, targets), "INTRADAY_TARGET")


class BuyAndHold:
    """Allocate equal sleeves at the first evaluation open and never rebalance."""

    def __init__(self, ledger: ReplayLedger, capital: float, symbols: tuple[str, ...]):
        self.ledger = ledger
        self.cash = capital
        self.allocation = capital / len(symbols)
        self.purchased = False
        self.holdings: dict[str, int] = {}
        self.marks: dict[str, float] = {}

    def update(self, bars: dict[str, DailyCandle], history: dict[str, StrategyHistory]) -> float:
        if not self.purchased:
            self.purchased = True
            for symbol, bar in sorted(bars.items()):
                features = history.get(symbol)

                def price(shares: int) -> float:
                    impact = 0.0 if features is None else (
                        self.ledger.friction.gamma_impact * features.daily_volatility * sqrt(shares / features.adv20)
                    )
                    return bar.open * (1 + min(0.05, self.ledger.config.slippage_bps / 10_000 + impact))

                quantity = bisect_right(range(int(self.allocation / bar.open) + 1), self.allocation,
                                        key=lambda n: self.ledger.cash_required(n, price(n))) - 1
                if quantity:
                    fill = price(quantity)
                    self.cash = round(self.cash - round(quantity * fill, 2) - self.ledger.fee(quantity, fill, buy=True), 2)
                    self.holdings[symbol] = quantity
        for symbol in self.holdings.keys() & bars.keys():
            self.marks[symbol] = bars[symbol].close
        return round(self.cash + sum(
            quantity * self.marks[symbol] - self.ledger.fee(quantity, self.marks[symbol], buy=False)
            for symbol, quantity in self.holdings.items()
        ), 2)
