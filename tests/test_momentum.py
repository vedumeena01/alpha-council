"""The separate momentum account: its ranking, fills, schedule, records and isolation from the main bot."""

from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
import json
import re

import pytest
from fastapi.testclient import TestClient

from alphacouncil.api.app import create_app
from alphacouncil.data.provider import (
    DailyCandle, MarketDataAccessError, MarketDataRateLimited, MarketDataUnavailable,
)
from alphacouncil.live import __main__ as cli
from alphacouncil.live.calendar import IST, NseCalendar
from alphacouncil.live.store import stop_file
from alphacouncil.momentum import runner as runner_module
from alphacouncil.momentum.account import CAPITAL, Account, Decision, Pick, State, Store, charges
from alphacouncil.momentum.rule import SESSIONS_NEEDED, comparable, rank, split_multiplier
from alphacouncil.momentum.runner import BENCHMARK, Runner, Share, make_plan, read_shares
from alphacouncil.momentum.view import read_momentum

CALENDAR = NseCalendar(date(2025, 1, 1), date(2027, 12, 31), frozenset({date(2027, 1, 26)}))
DAY = date(2027, 1, 4)


def sessions_between(first, last):
    return [first + timedelta(n) for n in range((last - first).days + 1) if CALENDAR.session(first + timedelta(n))]


def candle(day, price, *, opened=None, volume=1e6, key="1", flat=False):
    opened = opened or price
    return DailyCandle(key, day, opened, max(opened, price) * (1 if flat else 1.01), min(opened, price) * (1 if flat else 0.99), price, volume)


def ist(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), IST).astimezone(timezone.utc)


# The rule


def steady(sessions, growth, wobble=0.01, start=100.0, volume=1e6):
    price, out = start, []
    for n, day in enumerate(sessions):
        price *= 1 + growth + (wobble if n % 2 else -wobble)
        out.append(candle(day, price, volume=volume))
    return out


@pytest.fixture(scope="module")
def window():
    return sessions_between(date(2025, 6, 2), date(2026, 12, 31))[-SESSIONS_NEEDED:]


def test_rank_prefers_a_strong_and_steady_rise(window):
    history = {1: steady(window, 0.001), 2: steady(window, 0.002), 3: steady(window, 0.002, wobble=0.03)}
    assert [item.security_id for item in rank(history, window, raw=True)] == [2, 1, 3]


def test_rank_ignores_the_latest_month_and_later_days(window):
    base = steady(window, 0.001)
    crashed = base[:-15] + [candle(c.session, c.close * 0.8) for c in base[-15:]]
    first, second = (rank({1: h}, window, raw=False)[0] for h in (base, crashed))
    assert first.gain == second.gain
    later = [candle(window[-1] + timedelta(1), 9999.0)]
    assert rank({1: base + later}, window, raw=False)[0] == first


def test_rank_needs_a_full_year_of_history(window):
    history = {1: steady(window, 0.001), 2: steady(window[60:], 0.01)}
    assert [item.security_id for item in rank(history, window, raw=True)] == [1]


def test_only_the_most_traded_shares_compete(window, monkeypatch):
    monkeypatch.setattr("alphacouncil.momentum.rule.UNIVERSE", 2)
    history = {1: steady(window, 0.001), 2: steady(window, 0.001), 3: steady(window, 0.01, volume=10)}
    assert {item.security_id for item in rank(history, window, raw=True)} == {1, 2}


def test_a_split_does_not_look_like_a_crash(window):
    whole = steady(window, 0.001)
    split = [candle(c.session, c.close * 5, volume=c.volume / 5) for c in whole[:100]] + whole[100:]
    assert rank({1: split}, window, raw=True)[0].gain == pytest.approx(rank({1: whole}, window, raw=True)[0].gain, rel=1e-6)
    assert rank({1: split}, window, raw=False)[0].gain < 0


@pytest.mark.parametrize("before, opened, expected", [
    (100, 50, 2), (100, 51.5, 2), (1000, 101, 10), (150, 100, 1.5), (100, 95, None), (100, 78, None),
])
def test_split_multiplier(before, opened, expected):
    found = split_multiplier(before, opened)
    assert found == (expected if expected is None else pytest.approx(expected))


# The account


def decision(symbols, sells=(), month="2027-01"):
    return Decision(
        month=month, as_of=date(2026, 12, 31), decided_at=ist(date(2027, 1, 1), 8), late=False, ranked=100,
        picks=[Pick(symbol=s, security_id=int(s[1:]), score=1, gain=0.5) for s in symbols], sells=list(sells), rule_version="x",
    )


def before_days(price, count=30, end=DAY):
    return [candle(day, price) for day in sessions_between(end - timedelta(60), end - timedelta(1))[-count:]]


def bought(symbols=("S1",), price=100.0):
    account = Account(State(decision=decision(symbols), waiting=True))
    history = {int(s[1:]): [*before_days(price), candle(DAY, price)] for s in symbols}
    value = account.play(DAY, history, raw=True, fill=True, benchmark=candle(DAY, 250))
    return account, value


def test_buys_whole_shares_at_the_open_with_costs():
    account, value = bought([f"S{n}" for n in range(1, 21)])
    held = account.state.holdings
    assert list(held) == list(range(1, 11))  # Ten places, best first.
    assert all(h.paid / h.shares == pytest.approx(100.1) for h in held.values())  # A calm share costs 0.1% more.
    spent = sum(h.paid + h.fee for h in held.values())
    assert account.state.cash == pytest.approx(CAPITAL - spent, abs=0.01)
    assert account.state.cash >= 0
    assert 0.99 * CAPITAL < value.equity < CAPITAL
    assert not account.state.waiting


def test_charges_match_the_main_account():
    from alphacouncil.live.config import LivePaperConfig
    from alphacouncil.live.ledger import PaperLedger
    ledger = PaperLedger(LivePaperConfig(security_ids={"INFY": 1}))
    assert charges(90, 111.0, buy=True) == ledger.fee(90, 111.0, buy=True)
    assert charges(90, 111.0, buy=False) == ledger.fee(90, 111.0, buy=False)


def test_a_locked_or_missing_share_is_replaced_by_the_next_one():
    account = Account(State(decision=decision(["S1", "S2", "S3"]), waiting=True))
    history = {1: [*before_days(100), candle(DAY, 100, flat=True)], 2: before_days(100), 3: [*before_days(100), candle(DAY, 100)]}
    account.play(DAY, history, raw=True, fill=True, benchmark=candle(DAY, 250))
    assert list(account.state.holdings) == [3]


def test_nothing_fills_before_the_order_existed():
    account = Account(State(decision=decision(["S1"]), waiting=True))
    account.play(DAY, {1: [*before_days(100), candle(DAY, 100)]}, raw=True, fill=False, benchmark=candle(DAY, 250))
    assert not account.state.holdings and account.state.waiting and account.state.benchmark_units is None


def test_a_blocked_sale_is_tried_again():
    account, _ = bought()
    account.state.sells = {1}
    second, third = date(2027, 1, 5), date(2027, 1, 6)
    history = [*before_days(100), candle(DAY, 100), candle(second, 80, flat=True), candle(third, 75, opened=76)]
    account.play(second, {1: history}, raw=True, fill=True, benchmark=candle(second, 250))
    assert 1 in account.state.holdings
    account.play(third, {1: history}, raw=True, fill=True, benchmark=candle(third, 250))
    assert not account.state.holdings and not account.state.sells
    [trade] = account.trades
    assert trade.received / trade.shares == pytest.approx(76 * 0.9985, rel=0.002)
    assert account.state.cash == pytest.approx(CAPITAL + trade.net_pnl, abs=0.02)


@pytest.mark.parametrize("restated", [False, True])
def test_a_split_keeps_the_value(restated):
    """Dhan may or may not divide the older prices. Both must lead to the same account."""
    account, before = bought()
    shares, day = account.state.holdings[1].shares, date(2027, 1, 5)
    old = [candle(c.session, c.close / (5 if restated else 1)) for c in [*before_days(100), candle(DAY, 100)]]
    value = account.play(day, {1: [*old, candle(day, 20)]}, raw=not restated, fill=True, benchmark=candle(day, 250))
    assert account.state.holdings[1].shares == shares * 5
    assert value.equity == pytest.approx(before.equity, abs=0.02)
    assert any(event.check for event in account.events)
    # Dhan restates the older prices a day later. The split must not count twice.
    after = date(2027, 1, 6)
    history = [*(candle(c.session, 20) for c in old), candle(day, 20), candle(after, 20)]
    account.play(after, {1: history}, raw=not restated, fill=True, benchmark=candle(after, 250))
    assert account.state.holdings[1].shares == shares * 5


def test_an_ordinary_fall_is_a_loss():
    account, before = bought()
    day = date(2027, 1, 5)
    value = account.play(day, {1: [*before_days(100), candle(DAY, 100), candle(day, 79)]}, raw=True, fill=True, benchmark=candle(day, 250))
    assert value.equity == pytest.approx(before.equity - 21 * account.state.holdings[1].shares, abs=0.02)


def test_a_share_that_stops_trading_is_written_off():
    account, _ = bought()
    history = {1: [*before_days(100), candle(DAY, 100)]}
    days = sessions_between(date(2027, 1, 5), date(2027, 1, 18))
    for day in days[:9]:
        account.play(day, history, raw=True, fill=True, benchmark=candle(day, 250))
    assert account.state.holdings
    account.play(days[9], history, raw=True, fill=True, benchmark=candle(days[9], 250))
    assert not account.state.holdings
    assert account.trades[0].reason == "STOPPED_TRADING"


# The schedule


def state_after(month):
    return State(decision=decision(["S1"], month=month)) if month else State()


@pytest.mark.parametrize("now, last_month, month, due, survey", [
    (ist(date(2026, 12, 28), 10), None, "2027-01", False, True),  # A new account waits for the near month.
    (ist(date(2026, 12, 10), 10), None, "2026-12", True, True),  # Early in a month it starts at once.
    (ist(date(2026, 12, 10), 10), "2026-12", "2027-01", False, False),
    (ist(date(2026, 12, 31), 11), "2026-12", "2027-01", True, True),
    (ist(date(2027, 1, 1), 8), "2026-12", "2027-01", True, True),
    (ist(date(2027, 1, 1), 8), None, "2027-01", True, True),
    (ist(date(2027, 1, 12), 8), "2026-12", "2027-01", True, True),  # The computer was off.
    (ist(date(2027, 1, 1), 8), "2027-01", "2027-02", False, False),
])
def test_plan(now, last_month, month, due, survey):
    plan = make_plan(CALENDAR, state_after(last_month), now)
    assert (plan.month, plan.due, plan.survey) == (month, due, survey)


def test_plan_needs_the_last_close_of_the_month_before():
    plan = make_plan(CALENDAR, state_after("2026-12"), ist(date(2026, 12, 31), 11))
    assert plan.after == date(2026, 12, 31) and plan.fills == date(2027, 1, 1)


# The runner


class Market:
    """Thirty shares on real session dates. Share n rises faster than share n-1."""

    def __init__(self):
        self.days = sessions_between(date(2025, 1, 1), date(2027, 3, 31))
        self.candles = {n: steady(self.days, 0.0001 * n) for n in range(1, 31)}
        self.candles[99] = [candle(day, 250 + n / 10) for n, day in enumerate(self.days)]
        self.now, self.requests, self.fail, self.published = None, [], None, date.max

    def __call__(self, ids):
        self.ids = ids
        return self

    def history(self, name, start, end):
        assert name in self.ids and end <= self.now.astimezone(IST).date(), "Future data was requested"
        self.requests.append(name)
        if self.fail:
            raise self.fail
        return [c for c in self.candles.get(int(name), []) if start <= c.session < end and c.session <= self.published]

    def shares(self):
        return [Share(n, f"S{n}", "EQ") for n in range(1, 31)] + [Share(99, BENCHMARK, "EQ")]


@pytest.fixture
def market():
    return Market()


@pytest.fixture
def make(tmp_path, market):
    stores = []

    def build():
        while stores:
            stores.pop().close()
        store = Store(tmp_path / "momentum.sqlite3")
        stores.append(store)
        return Runner(store, CALENDAR, market, shares=market.shares, clock=lambda: market.now,
                      main_stop=tmp_path / "main.sqlite3", records=tmp_path / "paper_records")
    yield build
    for store in stores:
        store.close()


def work(runner, market, now, steps=60):
    market.now = now
    for _ in range(steps):
        if not runner.step(now):
            return
    raise AssertionError("The runner never became idle")


def test_a_month_from_survey_to_purchase(make, market, tmp_path):
    runner = make()
    work(runner, market, ist(date(2026, 12, 29), 10))
    assert runner.state.survey_month == "2027-01" and runner.state.decision is None
    work(runner, market, ist(date(2027, 1, 1), 8))
    picks = [p.security_id for p in runner.state.decision.picks]
    assert picks[:10] == list(range(30, 20, -1))
    assert runner.state.decision.as_of == date(2026, 12, 31) and not runner.state.decision.late
    assert runner.state.waiting and not runner.state.holdings
    work(runner, market, ist(date(2027, 1, 1), 16))
    assert not runner.state.holdings  # Dhan's completed day is not available yet.
    work(runner, market, ist(date(2027, 1, 4), 8))
    assert set(runner.state.holdings) == set(range(21, 31))
    assert all(h.bought == date(2027, 1, 1) for h in runner.state.holdings.values())
    assert (tmp_path / "paper_records" / "momentum-20270101.sqlite3").exists()
    count = len(market.requests)
    work(runner, market, ist(date(2027, 1, 4), 9))
    assert len(market.requests) == count  # Nothing is asked again on the same day.


def test_an_order_made_after_the_open_waits_for_the_next_session(make, market):
    runner = make()
    work(runner, market, ist(date(2027, 1, 1), 9, 20))
    assert runner.state.decision.late
    work(runner, market, ist(date(2027, 1, 4), 8))
    assert runner.state.waiting and not runner.state.holdings
    work(runner, market, ist(date(2027, 1, 5), 8))
    assert all(h.bought == date(2027, 1, 4) for h in runner.state.holdings.values())


def test_a_restart_continues_the_same_account(make, market):
    whole = make()
    for day in market.days[market.days.index(date(2026, 12, 31)):][:30]:
        work(whole, market, ist(day, 8))
    expected = whole.state.model_dump(exclude={"heartbeat_at"})
    whole.store.db.executescript("DELETE FROM momentum_state; DELETE FROM decisions; DELETE FROM trades; DELETE FROM events; DELETE FROM equity; DELETE FROM survey;")
    for day in market.days[market.days.index(date(2026, 12, 31)):][:30]:
        runner = make()
        market.now = ist(day, 8)
        for _ in range(2):  # Stopped in the middle of its work, then started again.
            runner.step(market.now)
        work(make(), market, ist(day, 8))
    final = make().state.model_dump(exclude={"heartbeat_at"})
    assert {k: v for k, v in final.items() if k != "decision"} == {k: v for k, v in expected.items() if k != "decision"}
    assert final["decision"]["picks"] == expected["decision"]["picks"]


def test_days_while_the_computer_was_off_are_added_later(make, market):
    runner = make()
    work(runner, market, ist(date(2027, 1, 1), 8))
    work(make(), market, ist(date(2027, 1, 20), 8))
    view = read_momentum(runner.store.path, market.now)
    assert [row["session"] for row in view["curve"]] == [d.isoformat() for d in sessions_between(date(2027, 1, 1), date(2027, 1, 19))]


def test_monthly_rebalance_sells_what_left_the_best_twenty(make, market):
    runner = make()
    work(runner, market, ist(date(2027, 1, 1), 8))
    work(runner, market, ist(date(2027, 1, 4), 8))
    k = market.days.index(date(2026, 1, 5))  # Share 30 now has a poor year behind it.
    market.candles[30] = market.candles[30][:k] + [candle(c.session, c.close * 0.8 ** (n / 50)) for n, c in enumerate(market.candles[30][k:])]
    work(runner, market, ist(date(2027, 1, 29), 8))
    work(runner, market, ist(date(2027, 2, 1), 8))
    assert runner.state.decision.month == "2027-02" and runner.state.sells == {30}
    work(runner, market, ist(date(2027, 2, 2), 8))
    assert 30 not in runner.state.holdings and len(runner.state.holdings) == 10
    assert read_momentum(runner.store.path, market.now)["closed_trades"] == 1


@pytest.mark.parametrize("error, status", [
    (MarketDataAccessError("no"), "NO_ACCESS"), (MarketDataUnavailable("down"), "WAITING"), (MarketDataRateLimited(30), "WAITING"),
])
def test_dhan_problems_are_waited_out(make, market, error, status):
    runner = make()
    work(runner, market, ist(date(2027, 1, 1), 8))
    market.fail = error
    work(runner, market, ist(date(2027, 1, 4), 8))
    assert runner.state.status == status and runner.state.waiting and runner.state.session == date(2026, 12, 31)
    market.fail = None
    work(runner, market, ist(date(2027, 1, 4), 8, 6))
    assert len(runner.state.holdings) == 10


def test_an_unpublished_day_is_not_skipped(make, market):
    runner = make()
    work(runner, market, ist(date(2027, 1, 1), 8))
    market.published = date(2026, 12, 31)
    work(runner, market, ist(date(2027, 1, 4), 8))
    assert runner.state.status == "WAITING" and runner.state.waiting
    work(runner, market, ist(date(2027, 1, 4), 10))  # Dhan never published it before the next open.
    market.published = date.max
    work(runner, market, ist(date(2027, 1, 5), 8))
    assert {h.bought for h in runner.state.holdings.values()} == {date(2027, 1, 1)}
    assert runner.state.session == date(2027, 1, 4)


@pytest.mark.parametrize("name", ["momentum.sqlite3", "main.sqlite3"])
def test_the_stop_sign_cancels_purchases(make, market, tmp_path, name):
    runner = make()
    work(runner, market, ist(date(2027, 1, 1), 8))
    stop_file(tmp_path / name).touch()
    work(runner, market, ist(date(2027, 1, 4), 8))
    assert not runner.state.holdings and not runner.state.waiting


def test_a_new_security_id_is_followed(make, market):
    runner = make()
    work(runner, market, ist(date(2027, 1, 1), 8))
    work(runner, market, ist(date(2027, 1, 4), 8))
    k = market.days.index(date(2027, 1, 4))
    market.candles[330] = market.candles[30][k:]
    market.candles[30] = market.candles[30][:k]
    market.shares = lambda: [Share(330, "S30", "BE"), Share(99, BENCHMARK, "EQ")]
    runner._shares = market.shares
    work(runner, market, ist(date(2027, 1, 5), 8))
    assert runner.state.holdings[330].last.session == date(2027, 1, 4) and 30 not in runner.state.holdings


# Records, commands and isolation


def test_read_shares_keeps_companies_and_the_benchmark():
    head = "SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_SMST_SECURITY_ID,SEM_TRADING_SYMBOL,SEM_EXCH_INSTRUMENT_TYPE,SEM_SERIES"
    rows = ["NSE,E,1,INFY,ES,EQ", "NSE,E,2,KAYA,ES,BE", "NSE,E,3,NIFTYBEES,ETF,EQ", "NSE,E,4,GOLDBEES,ETF,EQ",
            "BSE,E,5,TCS,ES,EQ", "NSE,E,6,11NSETEST,Other,EQ", "NSE,E,7,SMALL,ES,SM"]
    assert {s.symbol: s.security_id for s in read_shares([head, *rows])} == {"INFY": 1, "KAYA": 2, "NIFTYBEES": 3}


def test_only_one_writer_and_no_foreign_database(tmp_path):
    with closing(Store(tmp_path / "a.sqlite3")):
        with pytest.raises(ValueError, match="in use"):
            Store(tmp_path / "a.sqlite3")
    import sqlite3
    with closing(sqlite3.connect(tmp_path / "live.sqlite3")) as db:
        db.execute("CREATE TABLE live_checkpoint (id INTEGER)")
    with pytest.raises(ValueError, match="separate"):
        Store(tmp_path / "live.sqlite3")


def test_owner_correction(tmp_path, capsys, monkeypatch):
    path = tmp_path / "m.sqlite3"
    account, value = bought()
    with closing(Store(path)) as store:
        store.commit(account, value)
    shares, cash = account.state.holdings[1].shares, account.state.cash
    monkeypatch.setattr("sys.argv", ["x", "momentum-correct", "--db", str(path), "--symbol", "S1", "--shares", str(shares + 9), "--cash", "120", "--note", "Bonus 1 for 10"])
    assert cli.main() == 0
    with closing(Store(path)) as store:
        state = store.load()
    assert state.holdings[1].shares == shares + 9 and state.cash == pytest.approx(cash + 120)
    assert "Bonus" in read_momentum(path)["events"][0]["text"]


def test_api_is_read_only_and_says_the_rule_is_unproven(tmp_path):
    path = tmp_path / "m.sqlite3"
    client = TestClient(create_app(momentum_db_path=str(path), live_db_path=str(tmp_path / "l"), db_path=str(tmp_path / "r")))
    empty = client.get("/api/momentum").json()
    assert empty["started"] is False and empty["study"]["passed"] is False and not path.exists()
    account, value = bought()
    with closing(Store(path)) as store:
        store.commit(account, value)
    body = client.get("/api/momentum").json()
    assert body["started"] and body["real_money_trading_enabled"] is False
    assert body["status"] == "OFFLINE"  # No process has written a heartbeat.
    assert body["holdings"][0]["symbol"] == "S1" and body["equity_inr"] == value.equity
    json.dumps(body, allow_nan=False)
    assert client.post("/api/momentum").status_code == 405


def test_the_package_cannot_reach_a_broker_or_the_main_rules():
    for name in ("rule", "account", "runner", "view"):
        source = (runner_module.Path(runner_module.__file__).parent / f"{name}.py").read_text(encoding="utf-8")
        assert not re.search(r"dhan_orders|broker_book|live\.(runtime|ledger|strategy)|zone_engine", source)


def test_comparable_leaves_ordinary_prices_alone():
    days = before_days(100)
    assert comparable(days, raw=True) == days
