"""The virtual account: fills at the next open with whole shares, charges, slippage and market impact."""

from collections.abc import Mapping, Sequence
from contextlib import closing
from datetime import date, datetime
from math import floor, sqrt
from pathlib import Path
import sqlite3

import numpy as np
from pydantic import BaseModel, Field

from alphacouncil.data.provider import DailyCandle
from alphacouncil.execution.friction import IndianMarketFrictionModel
from alphacouncil.momentum.rule import PLACES, comparable, split_multiplier

CAPITAL = 100_000.0
SLIPPAGE = 0.0010
IMPACT = 0.314
MAX_COST = 0.05
UNTRADED_LIMIT = 10  # Sessions without a trade before a holding is written off at 20% under its last price.
SCHEMA_VERSION = 1
_FRICTION = IndianMarketFrictionModel()


class Holding(BaseModel):
    symbol: str
    security_id: int
    shares: int = Field(gt=0)
    paid: float  # Shares times price, with slippage, before charges.
    fee: float
    bought: date
    last: DailyCandle  # The latest candle, on the share basis that `shares` uses.
    untraded: int = 0


class Pick(BaseModel):
    symbol: str
    security_id: int
    score: float
    gain: float


class Decision(BaseModel):
    """What the rule wants for one month. It is saved before the open that fills it."""

    month: str
    as_of: date
    decided_at: datetime
    late: bool  # It missed the first open of the month.
    picks: list[Pick]  # The best 20, best first.
    sells: list[int]
    ranked: int
    rule_version: str


class Trade(BaseModel):
    symbol: str
    bought: date
    sold: date
    shares: int
    paid: float
    received: float
    charges: float
    net_pnl: float
    reason: str


class Event(BaseModel):
    session: date | None = None
    text: str
    check: bool = False  # The owner should look at this.


class State(BaseModel):
    cash: float = CAPITAL
    holdings: dict[int, Holding] = Field(default_factory=dict)
    decision: Decision | None = None  # The latest decision.
    waiting: bool = False  # Its buys have not met an open yet.
    sells: set[int] = Field(default_factory=set)  # Kept until the market lets them through.
    session: date | None = None  # The last session applied to the account.
    checked: date | None = None  # Dhan was asked for sessions up to this day.
    benchmark_id: int | None = None
    benchmark_units: float | None = None
    surveying: str | None = None
    survey_month: str | None = None
    status: str = "STARTING"
    detail: str = ""
    heartbeat_at: datetime | None = None


class DayValue(BaseModel):
    session: date
    equity: float
    cash: float
    benchmark: float | None


def charges(shares: int, price: float, *, buy: bool) -> float:
    cost = _FRICTION.compute_roundtrip_friction(
        shares, price if buy else 0, 0 if buy else price, annualized_vol=0, adv20=100,
    )
    return round(cost.total_friction_inr - (cost.dp_charges if buy else 0), 2)


def cost_rate(before: Sequence[DailyCandle], shares: int, raw: bool) -> float:
    """Slippage plus market impact, from the 20 sessions before the order fills."""
    recent = comparable(before[-21:], raw)
    closes = np.array([c.close for c in recent])
    volatility = float(np.std(closes[1:] / closes[:-1] - 1)) if len(closes) > 15 else 0.03
    volume = sum(c.volume for c in recent[-20:]) / 20
    return min(MAX_COST, SLIPPAGE + IMPACT * volatility * sqrt(shares / max(volume, 100.0)))


def _rebased(old: DailyCandle, new: DailyCandle) -> float:
    """The share multiplier if the vendor has restated an old candle after a corporate action, else 1."""
    ratios = [getattr(old, name) / getattr(new, name) for name in ("open", "high", "low", "close")]
    steady = max(ratios) - min(ratios) < 0.003 * ratios[3]
    return ratios[3] if steady and abs(ratios[3] - 1) > 0.005 else 1.0


class Account:
    """Applies sessions to a state. It reads no clock, file or network."""

    def __init__(self, state: State):
        self.state = state
        self.trades: list[Trade] = []
        self.events: list[Event] = []

    def say(self, text: str, session: date | None = None, check: bool = False) -> None:
        self.events.append(Event(session=session, text=text, check=check))

    def equity(self) -> float:
        return self.state.cash + sum(h.shares * h.last.close for h in self.state.holdings.values())

    def _multiply(self, holding: Holding, factor: float, session: date, why: str) -> None:
        price = holding.last.close  # Already on the new share basis.
        exact = holding.shares * factor
        shares = max(1, floor(exact + 1e-6))
        self.state.cash += max(0.0, exact - shares) * price  # Part shares are paid out in cash.
        if shares != holding.shares:
            self.say(f"{holding.symbol}: {holding.shares} shares became {shares}. {why}", session, check=True)
        holding.shares = shares

    def _follow_corporate_action(self, holding: Holding, candles: Sequence[DailyCandle], today: DailyCandle) -> None:
        previous = holding.last
        same_day = next((c for c in candles if c.session == previous.session), None)
        if same_day is not None:
            factor = _rebased(previous, same_day)
            if factor != 1:
                holding.last = same_day
                self._multiply(holding, factor, today.session, "Dhan restated the older prices.")
        # Dhan may restate prices a day late, so the gap is checked in both cases.
        factor = split_multiplier(holding.last.close, today.open)
        if factor is not None:
            holding.last = comparable([holding.last, today], raw=True)[0]
            self._multiply(holding, factor, today.session, "The opening gap looks like a split or bonus.")

    def _sell(self, holding: Holding, session: date, price: float, reason: str) -> None:
        gross = holding.shares * price
        fee = charges(holding.shares, price, buy=False)
        self.state.cash += gross - fee
        self.trades.append(Trade(
            symbol=holding.symbol, bought=holding.bought, sold=session, shares=holding.shares,
            paid=round(holding.paid, 2), received=round(gross, 2), charges=round(fee + holding.fee, 2),
            net_pnl=round(gross - fee - holding.paid - holding.fee, 2), reason=reason,
        ))
        del self.state.holdings[holding.security_id]
        self.state.sells.discard(holding.security_id)

    def play(
        self, session: date, history: Mapping[int, Sequence[DailyCandle]], *, raw: bool, fill: bool, benchmark: DailyCandle,
    ) -> DayValue:
        """Apply one completed session. `history` holds candles up to it for each held or picked share.

        `fill` is true when the latest decision was saved before this session opened.
        """
        state = self.state
        before = {key: [c for c in candles if c.session < session] for key, candles in history.items()}
        today = {key: next((c for c in candles if c.session == session), None) for key, candles in history.items()}

        for key, holding in list(state.holdings.items()):
            candle = today.get(key)
            if candle is not None:
                self._follow_corporate_action(holding, before[key], candle)

        if fill:
            for key in [key for key in state.sells if key in state.holdings]:
                candle, holding = today.get(key), state.holdings[key]
                if candle is None or candle.high == candle.low:
                    self.say(f"{holding.symbol} could not be sold. It is tried again in the next session.", session)
                    continue
                self._sell(holding, session, candle.open * (1 - cost_rate(before[key], holding.shares, raw)), "LEFT_THE_BEST_20")

        for key, holding in list(state.holdings.items()):
            holding.untraded = 0 if today.get(key) is not None else holding.untraded + 1
            if holding.untraded >= UNTRADED_LIMIT:
                self.say(f"{holding.symbol} did not trade for {UNTRADED_LIMIT} sessions and was written off at 20% under its last price.", session, check=True)
                self._sell(holding, session, holding.last.close * 0.80, "STOPPED_TRADING")

        if fill and state.waiting and state.decision is not None:
            if state.benchmark_units is None:  # The comparison starts with the first purchase.
                price = benchmark.open * (1 + SLIPPAGE)
                state.benchmark_units = (CAPITAL - charges(1, CAPITAL, buy=True)) / price
            equity = self.equity()
            for pick in state.decision.picks:
                if len(state.holdings) >= PLACES:
                    break
                candle = today.get(pick.security_id)
                if pick.security_id in state.holdings:
                    continue
                if candle is None or candle.high == candle.low:
                    self.say(f"{pick.symbol} could not be bought at the open.", session)
                    continue
                target = min(equity / PLACES, state.cash)
                shares = floor(target / (candle.open * (1 + SLIPPAGE) * 1.0025))
                if shares < 1:
                    self.say(f"{pick.symbol} was left out. One share costs more than one place in the account.", session)
                    continue
                price = candle.open * (1 + cost_rate(before[pick.security_id], shares, raw))
                fee = charges(shares, price, buy=True)
                if shares * price + fee > state.cash:
                    continue
                state.cash -= shares * price + fee
                state.holdings[pick.security_id] = Holding(
                    symbol=pick.symbol, security_id=pick.security_id, shares=shares, paid=shares * price, fee=fee,
                    bought=session, last=candle,
                )
                self.say(f"Bought {shares} {pick.symbol} at ₹{price:,.2f}.", session)
            state.waiting = False

        for key, holding in state.holdings.items():
            if today.get(key) is not None:
                holding.last = today[key]
        state.cash = round(state.cash, 2)
        state.session = session
        return DayValue(
            session=session, equity=round(self.equity(), 2), cash=state.cash,
            benchmark=round(state.benchmark_units * benchmark.close, 2) if state.benchmark_units else None,
        )

    def correct(self, symbol: str, shares: int, cash: float, note: str) -> None:
        """An owner's correction for something the prices cannot show, such as a small bonus or a dividend."""
        holding = next((h for h in self.state.holdings.values() if h.symbol == symbol), None)
        if holding is None:
            raise ValueError(f"The momentum account does not hold {symbol}")
        if self.state.cash + cash < 0:
            raise ValueError("The correction would take more cash than the account has")
        before, holding.shares = holding.shares, shares
        self.state.cash = round(self.state.cash + cash, 2)
        self.say(f"Correction by the owner: {symbol} {before} to {shares} shares, cash {cash:+,.2f}. {note}", self.state.session)


class Store:
    """One writer. State and journals change together or not at all."""

    def __init__(self, path: Path):
        path = path.resolve()
        self.path = path
        self._lock = sqlite3.connect(path.with_name(path.name + ".writer.sqlite3"), timeout=0)
        try:
            self._lock.execute("BEGIN EXCLUSIVE")
            self.db = sqlite3.connect(path, timeout=5)
        except sqlite3.Error as exc:
            self._lock.close()
            raise ValueError("The momentum account is in use. Close the paper bot window first") from exc
        try:
            self._initialize()
        except BaseException:
            self.close()
            raise

    def _initialize(self) -> None:
        names = {name for (name,) in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if names and "momentum_state" not in names:
            raise ValueError("Use a separate database for the momentum account")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS momentum_state (
                id INTEGER PRIMARY KEY CHECK (id=1), schema_version INTEGER NOT NULL, state TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY, month TEXT NOT NULL UNIQUE, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS equity (session TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS survey (security_id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, turnover REAL);
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO momentum_state VALUES (1, ?, ?)", (SCHEMA_VERSION, State().model_dump_json()))
        if self.db.execute("SELECT schema_version FROM momentum_state").fetchone() != (SCHEMA_VERSION,):
            raise ValueError("This momentum account needs a different version of Alpha Council")

    def load(self) -> State:
        return State.model_validate_json(self.db.execute("SELECT state FROM momentum_state").fetchone()[0])

    def commit(self, account: Account, value: DayValue | None = None, decision: Decision | None = None) -> None:
        with self.db:
            for table, rows in (("trades", account.trades), ("events", account.events)):
                self.db.executemany(f"INSERT INTO {table} (payload) VALUES (?)", ((row.model_dump_json(),) for row in rows))  # nosec B608
            if value is not None:
                self.db.execute("INSERT INTO equity VALUES (?, ?)", (value.session.isoformat(), value.model_dump_json()))
            if decision is not None:
                self.db.execute("INSERT INTO decisions (month, payload) VALUES (?, ?)", (decision.month, decision.model_dump_json()))
            self._write(account.state)
        account.trades, account.events = [], []

    def save(self, state: State) -> None:
        with self.db:
            self._write(state)

    def _write(self, state: State) -> None:
        self.db.execute("UPDATE momentum_state SET state=?", (state.model_dump_json(),))

    def close(self) -> None:
        with closing(self._lock):
            if hasattr(self, "db"):
                self.db.close()
