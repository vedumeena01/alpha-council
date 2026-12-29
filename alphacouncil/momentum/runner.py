"""Run the momentum account on Dhan's daily candles.

Everything uses completed days, so no live price is needed. Orders are saved before an open and fill at that
open, once Dhan has published the day. Work is cut into short pieces, so a stop or restart loses little.
"""

from collections.abc import Callable, Iterable, Mapping
import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from http.client import HTTPException
from io import TextIOWrapper
from pathlib import Path
import sqlite3
from threading import Event as Signal
from urllib.error import URLError
from urllib.request import Request, urlopen

from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import (
    DailyCandle, InvalidMarketData, MarketDataAccessError, MarketDataError, MarketDataRateLimited, MarketDataUnavailable,
)
from alphacouncil.live.calendar import IST, ONE_DAY, NseCalendar
from alphacouncil.live.daybook import backup
from alphacouncil.live.instruments import URL, InstrumentListError
from alphacouncil.live.store import stop_file
from alphacouncil.momentum.account import Account, Decision, Pick, State, Store
from alphacouncil.momentum.rule import KEEP, RULE_VERSION, SESSIONS_NEEDED, TURNOVER_DAYS, rank, split_multiplier, turnover

BENCHMARK = "NIFTYBEES"
SHORTLIST = 300  # On 2011 to 2026 data, an early list of 300 held every share the rule wanted.
SURVEY_LEAD = 5  # Sessions before a new month when the slow survey of all shares starts.
SLICE = 20  # Shares per step.
REQUESTS_PER_SECOND = 1  # Dhan allows 5 a second in all, and the main bot may use 4.
RETRY = timedelta(minutes=5)
HISTORY_DAYS = 440  # Calendar days that always hold the sessions the rule needs.
# HDFC Bank issued one bonus share for each share on this day. It shows whether Dhan restates old prices.
KNOWN_BONUS = "HDFCBANK", date(2025, 8, 26), 2.0


@dataclass(frozen=True)
class Share:
    security_id: int
    symbol: str
    series: str


def read_shares(lines: Iterable[str]) -> list[Share]:
    """Ordinary NSE company shares in Dhan's list, plus the benchmark fund."""
    shares: dict[str, Share] = {}
    try:
        for row in csv.DictReader(lines):
            if row["SEM_EXM_EXCH_ID"] != "NSE" or row["SEM_SEGMENT"] != "E" or row["SEM_SERIES"] not in ("EQ", "BE"):
                continue
            symbol = row["SEM_TRADING_SYMBOL"]
            if row["SEM_EXCH_INSTRUMENT_TYPE"] != "ES" and symbol != BENCHMARK:
                continue
            if symbol not in shares or row["SEM_SERIES"] == "EQ":
                shares[symbol] = Share(int(row["SEM_SMST_SECURITY_ID"]), symbol, row["SEM_SERIES"])
    except (KeyError, ValueError, TypeError):
        raise InstrumentListError("Dhan's instrument list has an unknown layout") from None
    if BENCHMARK not in shares:
        raise InstrumentListError(f"Dhan's instrument list has no {BENCHMARK}")
    return list(shares.values())


def download_shares() -> list[Share]:
    try:
        with urlopen(Request(URL, headers={"Accept": "text/csv"}), timeout=30) as response:  # nosec B310
            return read_shares(TextIOWrapper(response, encoding="utf-8", newline=""))
    except (URLError, OSError, HTTPException, UnicodeError, csv.Error):
        raise InstrumentListError("Dhan's instrument list could not be downloaded") from None


def next_session(calendar: NseCalendar, day: date) -> date | None:
    """The first session after `day`."""
    candidate = day + ONE_DAY
    while calendar.covers(candidate):
        if calendar.session(candidate) is not None:
            return candidate
        candidate += ONE_DAY
    return None


def opening(calendar: NseCalendar, day: date) -> datetime:
    session = calendar.session(day)
    return session.opens if session else datetime.combine(day, time(9, 15), IST)


@dataclass(frozen=True)
class Plan:
    """The rebalance that comes next."""

    month: str
    fills: date  # The next open that an order saved now can meet.
    after: date  # The rule needs prices up to this session.
    first: date  # The first session of the month.
    due: bool
    survey: bool


def make_plan(calendar: NseCalendar, state: State, now: datetime) -> Plan | None:
    """Rebalance once a month, on prices up to the last session of the month before."""
    today = now.astimezone(IST).date()
    session = calendar.session(today)
    fills = today if session is not None and now < session.opens else next_session(calendar, today)
    if fills is None:
        return None

    def build(first: date, due: bool, survey: bool) -> Plan | None:
        after = calendar.previous_session(first)
        return None if after is None else Plan(f"{first:%Y-%m}", fills, after, first, due, survey)

    first_of = next_session(calendar, fills.replace(day=1) - ONE_DAY)
    done = state.decision.month if state.decision else ""
    ahead, count = fills, 0
    while ahead is not None and (ahead.year, ahead.month) == (fills.year, fills.month):
        ahead, count = next_session(calendar, ahead), count + 1
    close = count <= SURVEY_LEAD
    # An account that starts just before a new month waits for it, instead of trading twice in a week.
    if done < f"{fills:%Y-%m}" and not (state.decision is None and close and first_of != fills):
        return build(first_of, True, True)
    return build(ahead, False, close) if ahead is not None else None


class Runner:
    def __init__(
        self, store: Store, calendar: NseCalendar, provider: Callable[[Mapping[str, int]], DhanMarketDataProvider],
        *, shares: Callable[[], list[Share]] = download_shares, clock: Callable[[], datetime] | None = None,
        main_stop: Path | None = None, records: Path | None = None,
    ):
        self.store, self.calendar = store, calendar
        self._make_provider, self._shares = provider, shares
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._stops = [stop_file(store.path), *([stop_file(main_stop)] if main_stop else [])]
        self._records = records
        self.state = store.load()
        self.retry_at: datetime | None = None
        self.raw: bool | None = None  # Whether Dhan serves prices without split adjustments.
        self._cache: dict[int, list[DailyCandle]] = {}
        self._cache_day: date | None = None
        self._provider: DhanMarketDataProvider | None = None
        self._known: frozenset[int] = frozenset()

    # Prices

    def _know(self, security_ids: Iterable[int]) -> None:
        """Name shares before asking for them. A new provider forgets its pace, so this is done in groups."""
        security_ids = set(security_ids)
        if not self._known.issuperset(security_ids):
            self._known, self._provider = self._known.union(security_ids), None

    def _ask(self, security_id: int, start: date, end: date) -> list[DailyCandle]:
        self._know([security_id])
        if self._provider is None:
            self._provider = self._make_provider({str(key): key for key in self._known})
        return self._provider.history(str(security_id), start, end)

    def _candles(self, security_id: int, start: date, end: date) -> list[DailyCandle]:
        """Candles of one share. An empty list means that Dhan answers for others, but not for this share."""
        for _ in range(2):
            try:
                return self._ask(security_id, start, end)
            except InvalidMarketData:
                return []
            except MarketDataUnavailable:
                continue
        self._ask(self.state.benchmark_id, end - timedelta(days=14), end)  # Raises if Dhan itself is down.
        return []

    # Steps

    def step(self, now: datetime, signal: Signal | None = None) -> bool:
        """Do one short piece of work. Returns whether more work is ready."""
        self.state.heartbeat_at = now
        self._obey_stop()
        more = False
        if self.retry_at is None or now >= self.retry_at:
            self.retry_at = None
            try:
                more = self._work(now, signal or Signal())
            except MarketDataRateLimited as exc:
                self._wait(now, timedelta(seconds=exc.retry_after + 5), "WAITING", "Dhan asked for a pause.")
            except MarketDataAccessError as exc:
                self._wait(now, RETRY, "NO_ACCESS", f"{exc}. A new token is needed.")
            except (MarketDataError, InstrumentListError) as exc:
                self._wait(now, RETRY, "WAITING", f"{exc}. It is tried again every 5 minutes.")
        self.store.save(self.state)
        return more

    def _wait(self, now: datetime, delay: timedelta, status: str, detail: str) -> None:
        self.retry_at, self.state.status, self.state.detail = now + delay, status, detail

    def _obey_stop(self) -> None:
        if self.state.waiting and self._stopped():
            self.state.waiting = False
            account = Account(self.state)
            account.say("The owner stopped new entries, so this month's purchases were cancelled.", self.state.session)
            self.store.commit(account)

    def _stopped(self) -> bool:
        for path in self._stops:
            try:
                path.stat()
            except FileNotFoundError:
                continue
            except OSError:
                pass  # A stop sign that cannot be checked counts as set.
            return True
        return False

    def _work(self, now: datetime, signal: Signal) -> bool:
        state, today = self.state, now.astimezone(IST).date()
        if state.benchmark_id is None:
            state.benchmark_id = next(share.security_id for share in self._shares() if share.symbol == BENCHMARK)
        expected = self.calendar.previous_session(today)
        if expected is not None and (state.checked is None or state.checked < expected):
            return self._catch_up(now, expected)
        plan = make_plan(self.calendar, state, now)
        if expected is None or plan is None:
            self._wait(now, RETRY, "NO_CALENDAR", "The NSE calendar ends here. Update Alpha Council.")
            return False
        if plan.survey and state.survey_month != plan.month:
            return self._survey(plan, today, signal)
        if plan.due and state.checked >= plan.after:
            return self._decide(now, plan, signal)
        state.status = "ORDERS_WAITING" if state.waiting or state.sells else "IDLE"
        state.detail = f"The next rebalance is at the open of {plan.first:%d %B %Y}."
        return False

    def _catch_up(self, now: datetime, expected: date) -> bool:
        """Apply each completed session, in order."""
        state, today = self.state, now.astimezone(IST).date()
        start = min(state.session or today, today - timedelta(days=14)) - timedelta(days=5)
        benchmark = self._ask(state.benchmark_id, start, today)
        if not benchmark:
            raise MarketDataUnavailable("Dhan returned no recent prices")
        if benchmark[-1].session < expected and now < opening(self.calendar, next_session(self.calendar, expected) or today):
            self._wait(now, RETRY, "WAITING", f"Dhan has not published {expected:%d %B} yet.")
            return False
        if state.session is None:
            state.session = state.checked = expected  # A new account starts here, with cash only.
            return True
        sessions = [candle for candle in benchmark if candle.session > state.session]
        if not sessions:  # NSE held no session, or Dhan is a day late. A late day is applied tomorrow.
            state.checked = expected
            return True
        candle = sessions[0]
        account = Account(state.model_copy(deep=True))
        fill = state.decision is not None and state.decision.decided_at < opening(self.calendar, candle.session)
        wanted = set(state.holdings)
        if fill and state.waiting:
            wanted |= {pick.security_id for pick in state.decision.picks}
        first = min([candle.session, *(h.last.session for h in state.holdings.values())]) - timedelta(days=45)
        self._know(wanted)
        history = {key: self._candles(key, first, candle.session + ONE_DAY) for key in sorted(wanted)}
        self._follow_moved_ids(account, history, first, candle.session)
        value = account.play(candle.session, history, raw=self._vendor_is_raw(), fill=fill, benchmark=candle)
        self.store.commit(account, value)
        self.state = account.state
        self._back_up(candle.session)
        return True

    def _follow_moved_ids(self, account: Account, history: dict[int, list[DailyCandle]], first: date, session: date) -> None:
        """A share that moves between trading series can get a new security ID."""
        missing = [key for key in account.state.holdings if not any(c.session == session for c in history[key])]
        if not missing:
            return
        current = {share.symbol: share.security_id for share in self._shares()}
        for key in missing:
            holding = account.state.holdings[key]
            new = current.get(holding.symbol)
            if new is None or new == key or new in account.state.holdings:
                continue
            candles = self._candles(new, first, session + ONE_DAY)
            if not any(c.session == session for c in candles):
                continue
            holding.security_id = new
            account.state.holdings = {h.security_id: h for h in account.state.holdings.values()}
            account.state.sells = {new if value == key else value for value in account.state.sells}
            history[new] = candles
            account.say(f"{holding.symbol} has a new security ID at Dhan, {new}.", session, check=True)

    def _vendor_is_raw(self) -> bool:
        """Ask once per start. If the answer is unclear, treat prices as raw, so a split is not read as a crash."""
        if self.raw is None:
            symbol, day, multiplier = KNOWN_BONUS
            security_id = next((s.security_id for s in self._shares() if s.symbol == symbol), None)
            candles = self._candles(security_id, day - timedelta(days=7), day + ONE_DAY) if security_id else []
            gap = candles[-1].open / candles[-2].close if len(candles) > 1 and candles[-1].session == day else None
            self.raw = gap is None or split_multiplier(1, gap) == multiplier
        return self.raw

    def _survey(self, plan: Plan, today: date, signal: Signal) -> bool:
        """Measure how much every share trades, once a month."""
        db = self.store.db
        if self.state.surveying != plan.month:
            shares = [share for share in self._shares() if share.symbol != BENCHMARK]
            with db:
                db.execute("DELETE FROM survey")
                db.executemany("INSERT INTO survey VALUES (?, ?, NULL)", ((s.security_id, s.symbol) for s in shares))
            self.state.surveying = plan.month
        start = today - timedelta(days=110)
        sessions = [candle.session for candle in self._ask(self.state.benchmark_id, start, today)]
        if len(sessions) < TURNOVER_DAYS:
            raise MarketDataUnavailable("Dhan returned too little market history")
        rows = db.execute("SELECT security_id FROM survey WHERE turnover IS NULL ORDER BY security_id LIMIT ?", (SLICE,)).fetchall()
        self._know(key for (key,) in db.execute("SELECT security_id FROM survey").fetchall())
        measured = []
        for (security_id,) in rows:
            if signal.is_set():
                break
            measured.append((turnover(self._candles(security_id, start, today), sessions), security_id))
        with db:
            db.executemany("UPDATE survey SET turnover=? WHERE security_id=?", measured)
        done, total = db.execute("SELECT count(turnover), count(*) FROM survey").fetchone()
        self.state.status, self.state.detail = "SURVEY", f"Measured {done:,} of {total:,} shares for {plan.month}."
        if done == total:
            self.state.survey_month = plan.month
        return True

    def _decide(self, now: datetime, plan: Plan, signal: Signal) -> bool:
        state, today = self.state, now.astimezone(IST).date()
        if self._cache_day != today:
            self._cache, self._cache_day = {}, today
        start = today - timedelta(days=HISTORY_DAYS)
        names = dict(self.store.db.execute(
            "SELECT security_id, symbol FROM survey WHERE turnover > 0 ORDER BY turnover DESC LIMIT ?", (SHORTLIST,),
        ))
        self._know(names)
        for key in [key for key in names if key not in self._cache][:SLICE]:
            if signal.is_set():
                return True
            self._cache[key] = self._candles(key, start, today)
        state.status, state.detail = "RANKING", f"Loaded {len(self._cache)} of {len(names)} shares for {plan.month}."
        if len(self._cache) < len(names):
            return True
        sessions = [c.session for c in self._ask(state.benchmark_id, start, today)]
        if len(sessions) < SESSIONS_NEEDED:
            raise MarketDataUnavailable("Dhan returned too little market history")
        fresh = sum(bool(candles) and candles[-1].session == sessions[-1] for candles in self._cache.values())
        if not names or fresh < 0.9 * len(names):
            self._cache = {}
            raise MarketDataUnavailable(f"Dhan has {sessions[-1]:%d %B} for only {fresh} of {len(names)} shares")
        ranked = rank(self._cache, sessions, self._vendor_is_raw())
        moment = self._clock()  # Loading took time, so the open may have passed meanwhile.
        plan = make_plan(self.calendar, state, moment)
        if plan is None or not plan.due or moment.astimezone(IST).date() != today:
            return True
        keep = [item.security_id for item in ranked[:KEEP]]
        if len(keep) < KEEP:
            raise MarketDataUnavailable("Too few shares have enough history")
        decision = Decision(
            month=plan.month, as_of=sessions[-1], decided_at=moment, late=plan.fills != plan.first,
            picks=[Pick(symbol=names[i.security_id], security_id=i.security_id, score=i.score, gain=i.gain) for i in ranked[:KEEP]],
            sells=sorted(key for key in state.holdings if key not in keep), ranked=len(ranked), rule_version=RULE_VERSION,
        )
        account = Account(state)
        state.decision, state.waiting, state.sells = decision, True, set(decision.sells)
        account.say(
            f"Ranked {len(ranked)} shares for {plan.month}. The orders fill at the open of {plan.fills:%d %B %Y}"
            f"{', later than the first session of the month' if decision.late else ''}.", sessions[-1],
        )
        self.store.commit(account, decision=decision)
        self._cache = {}
        return True

    def _back_up(self, day: date) -> None:
        if self._records is None:
            return
        try:
            backup(self.store.path, self._records, day, lambda copy: State.model_validate_json(
                copy.execute("SELECT state FROM momentum_state").fetchone()[0]))
        except (OSError, sqlite3.Error, ValueError) as exc:
            account = Account(self.state)
            account.say(f"The backup failed ({type(exc).__name__}).", day, check=True)
            self.store.commit(account)

    def run(self, signal: Signal) -> None:
        while not signal.is_set():
            if not self.step(self._clock(), signal):
                signal.wait(15)
        self.state.status, self.state.detail = "STOPPED", "The account continues at the next start."
        self.store.save(self.state)
