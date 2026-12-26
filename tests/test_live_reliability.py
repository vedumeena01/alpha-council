"""Bonus issues, unusable symbols, daily valuations and strategy versions in the live bot."""

from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
from threading import Event

from pydantic import ValidationError
import pytest

from alphacouncil.api.live_adapter import LiveTelemetryAdapter
from alphacouncil.data.provider import DailyCandle, InvalidMarketData, MarketDataRateLimited, TradeTick
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live import runtime
from alphacouncil.live.calendar import NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.corporate_actions import adjust_candles, unchecked_gap
from alphacouncil.live.runtime import FeedFailure, HistoryReady, LivePaperRuntime, SessionFeed, TickReceived
from alphacouncil.live.store import LiveStore
from alphacouncil.live.strategy import StrategyBar, StrategyHistory
from alphacouncil.live.telemetry import read_telemetry
from alphacouncil.live.version import STRATEGY_VERSION

DAY = date(2026, 12, 9)
EX_DATE = date(2026, 12, 10)
OPEN = datetime(2026, 12, 9, 4, 30, tzinfo=timezone.utc)
NEXT = OPEN + timedelta(days=1)


def setup(symbol, *_):
    return PendingLimitOrder(symbol, "IT", DAY.isoformat(), 100, 94, 115, 101, 7, 3, 2, 2, True, 606, 30)


def tick(symbol, price, when):
    return TickReceived(TradeTick(symbol, when, price), when)


def history(when, *symbols, close=110.0):
    bars = StrategyHistory((StrategyBar(close, close + 2, close - 2, close, 4),) * 31, 100_000, 0.02)
    return HistoryReady(when.date() - timedelta(days=1), when, [], dict.fromkeys(symbols, bars))


def account(actions=None, symbols=("INFY", "TCS")):
    return LivePaperConfig(security_ids={s: i for i, s in enumerate(symbols, 1)}, corporate_actions=actions or {})


def step(bot, when, *events):
    bot.cycle(when, events)


@pytest.fixture
def held(tmp_path, monkeypatch):
    """An account holding INFY from the session before the ex-date."""
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: setup(symbol) if symbol == "INFY" else None)
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, account())) as store:
        bot = LivePaperRuntime(store, account(), NseCalendar())
        step(bot, OPEN, history(OPEN, "INFY", "TCS"), tick("INFY", 110, OPEN), tick("TCS", 110, OPEN))
        later = OPEN + timedelta(seconds=2)
        step(bot, later, tick("INFY", 99, later), tick("TCS", 110, later))
        assert bot.state.positions["INFY"].shares == 101
    return path


def reopen(path, actions=None):
    config = account(actions)
    store = LiveStore(path, config)
    return store, LivePaperRuntime(store, config, NseCalendar())


def test_unrecorded_bonus_pauses_the_holding_instead_of_selling_it(held):
    store, bot = reopen(held)
    with closing(store):
        equity = bot.ledger.valuation(bot.state)[0]
        step(bot, NEXT, history(NEXT, "INFY", "TCS", close=99), tick("INFY", 49.5, NEXT), tick("TCS", 110, NEXT))
        assert bot.state.positions["INFY"].shares == 101
        assert bot.ledger.valuation(bot.state)[0] == equity
        assert not bot.state.session_halted
        view = read_telemetry(held, now=NEXT)
        assert view["paused_symbols"] == {"INFY": "CHECK_PRICE_GAP_2026-12-10"}
        assert view["daily_equity"][-1]["estimated"] is True
        assert view["portfolio"]["marks_fresh"] is False
        snapshot = LiveTelemetryAdapter(held, clock=lambda: NEXT).get_dashboard()
        assert any("INFY is not trading" in warning for warning in snapshot.connection.warnings)

    # The operator records the bonus and restarts during the same session.
    store, bot = reopen(held, {"INFY": {EX_DATE: 2}})
    with closing(store):
        later = NEXT + timedelta(minutes=5)
        step(bot, later, tick("INFY", 49.5, later))
        position = bot.state.positions["INFY"]
        assert position.shares == 202
        assert (position.stop, position.order.setup.target_price) == (47, 57.5)
        assert not bot.state.paused
        assert bot.ledger.valuation(bot.state)[0] == pytest.approx(equity, abs=1)
        after = later + timedelta(seconds=1)
        step(bot, after, tick("INFY", 46, after))
        trade = read_telemetry(held, now=after)["recent_trades"][0]
        assert trade["exit_reason"] == "STOP_LOSS_HIT"
        assert -1000 < trade["net_pnl"] < -500
        assert bot.state.cash == pytest.approx(100_000 + trade["net_pnl"], abs=0.02)


def test_prerecorded_bonus_applies_once_and_an_old_history_basis_cannot_move_the_stop(held):
    store, bot = reopen(held, {"INFY": {EX_DATE: 2}})
    with closing(store):
        step(bot, NEXT, history(NEXT, "INFY", "TCS", close=99), tick("INFY", 49.5, NEXT), tick("TCS", 110, NEXT))
        assert bot.state.positions["INFY"].stop == 47
        assert "INFY" not in bot.state.paused
    store, bot = reopen(held, {"INFY": {EX_DATE: 2}})
    with closing(store):
        later = NEXT + timedelta(minutes=1)
        step(bot, later, tick("INFY", 49.6, later))
        assert bot.state.positions["INFY"].shares == 202


def test_reviewed_real_crash_uses_the_stop(held):
    store, bot = reopen(held)
    with closing(store):
        step(bot, NEXT, tick("INFY", 60, NEXT))
        assert bot.state.paused
    store, bot = reopen(held, {"INFY": {EX_DATE: 1}})
    with closing(store):
        later = NEXT + timedelta(minutes=1)
        step(bot, later, tick("INFY", 60, later))
        assert "INFY" not in bot.state.positions
        assert not bot.state.paused


def test_reviewed_move_does_not_hide_the_next_jump(held):
    store, bot = reopen(held)
    with closing(store):
        step(bot, NEXT, tick("INFY", 80, NEXT))
        assert bot.state.paused
    # Reviewed as real, but the stock has no further trade that day.
    store, bot = reopen(held, {"INFY": {EX_DATE: 1}})
    with closing(store):
        step(bot, NEXT + timedelta(hours=1))
        assert bot.state.quotes["INFY"].price == 80
        friday = NEXT + timedelta(days=1)
        step(bot, friday, tick("INFY", 40, friday))
        assert bot.state.paused == {"INFY": "CHECK_PRICE_GAP_2026-12-11"}
        assert "INFY" in bot.state.positions


def test_exit_impact_uses_the_shares_that_were_filled(held):
    store, bot = reopen(held)
    with closing(store):
        position = bot.state.positions["INFY"]
        position.order.shares = position.shares * 100
        quote = runtime.Quote(price=90, trade_at=NEXT, received_at=NEXT)
        slip = bot.ledger._slip(position.order, position.shares, 90)
        assert bot.ledger.exit(bot.state, "INFY", quote).exit_price == pytest.approx(90 - slip)


def test_dashboard_totals_cover_every_trade_and_profit_factor_is_after_fees(held):
    store, bot = reopen(held)
    with closing(store):
        step(bot, NEXT, tick("INFY", 90, NEXT))
        payload = json.loads(store.db.execute("SELECT payload FROM live_trades").fetchone()[0])
        rows = []
        for n in range(2, 152):
            # Every third trade gains before fees and loses after them.
            payload["gross_pnl"], payload["net_pnl"] = (10, -5) if n % 3 == 0 else (30, 20)
            payload["position"]["order"]["order_id"] = n
            rows.append((n, json.dumps(payload)))
        with store.db:
            store.db.execute("DELETE FROM live_trades")
            store.db.executemany("INSERT INTO live_trades VALUES (?, ?)", rows)
        portfolio = LiveTelemetryAdapter(held, clock=lambda: NEXT).get_dashboard().portfolio
        assert portfolio.closed_trades_count == 150
        assert (portfolio.winning_trades_count, portfolio.losing_trades_count) == (100, 50)
        assert portfolio.net_realized_pnl_inr == 1750
        assert portfolio.profit_factor == 8


def test_ex_date_on_a_holiday_does_not_raise_the_stop_from_old_candles(held):
    saturday, monday = date(2026, 12, 12), OPEN + timedelta(days=5)
    store, bot = reopen(held, {"INFY": {saturday: 2}})
    with closing(store):
        # Friday's close of 110 predates the bonus and no later candle exists to rebase it.
        step(bot, monday, history(monday, "INFY", "TCS"), tick("INFY", 49.5, monday), tick("TCS", 110, monday))
        assert bot.state.positions["INFY"].stop == 47


def test_holding_without_history_keeps_its_exit_and_is_not_reported_as_paused(held):
    store, bot = reopen(held)
    with closing(store):
        failed = {"INFY": "HISTORY_InvalidMarketData"}
        ready = HistoryReady(DAY, NEXT, [], history(NEXT, "TCS").history, failed)
        step(bot, NEXT, ready, tick("INFY", 99, NEXT))
        assert read_telemetry(held, now=NEXT)["paused_symbols"] == {}
        later = NEXT + timedelta(seconds=1)
        step(bot, later, tick("INFY", 93, later))
        assert "INFY" not in bot.state.positions


def test_rejected_history_credentials_stay_visible_after_stream_errors(held):
    store, bot = reopen(held)
    with closing(store):
        step(bot, NEXT, FeedFailure("history", "MarketDataAccessError"), FeedFailure("stream", "STREAM_ENDED"))
        step(bot, NEXT + timedelta(seconds=1), tick("INFY", 99, NEXT + timedelta(seconds=1)))
        assert bot.state.last_error == "history: MarketDataAccessError"


def test_fractional_bonus_keeps_account_value(held):
    store, bot = reopen(held, {"INFY": {EX_DATE: 1.5}})
    with closing(store):
        before = bot.state.cash + 101 * bot.state.positions["INFY"].entry_price
        step(bot, NEXT, tick("INFY", 66, NEXT))
        position = bot.state.positions["INFY"]
        assert position.shares == 151  # 151.5, with the half share paid in cash.
        assert bot.state.cash + 151 * position.entry_price == pytest.approx(before, abs=0.02)


def test_flat_stock_with_a_gap_is_skipped_for_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "scan_entry", setup)
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, account())) as store:
        bot = LivePaperRuntime(store, account(), NseCalendar())
        step(bot, OPEN, history(OPEN, "INFY", "TCS"), tick("INFY", 55, OPEN), tick("TCS", 110, OPEN))
        assert set(bot.state.orders) == {"TCS"}
        assert read_telemetry(path, now=OPEN)["paused_symbols"] == {"INFY": "CHECK_PRICE_GAP_2026-12-09"}

    # The operator confirms a real move and restarts, so the stock is scanned again.
    store, bot = reopen(path, {"INFY": {DAY: 1}})
    with closing(store):
        monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: replace(
            setup(symbol), limit_price=50, stop_loss=47, target_price=57.5))
        later = OPEN + timedelta(minutes=1)
        step(bot, later, history(later, "INFY", "TCS"), tick("INFY", 55, later), tick("TCS", 110, later))
        assert set(bot.state.orders) == {"INFY", "TCS"}
        assert read_telemetry(path, now=later)["paused_symbols"] == {}


def sessions(count):
    days, day, calendar = [], DAY - timedelta(days=1), NseCalendar()
    while len(days) < count:
        if calendar.session(day):
            days.append(day)
        day -= timedelta(days=1)
    return days[::-1]


def series(symbol, count=60, split_at=None):
    return [
        DailyCandle(symbol, day, price, price + 1, price - 1, price, 1000)
        for i, day in enumerate(sessions(count))
        for price in (50.0 if split_at is not None and i >= split_at else 100.0,)
    ]


def test_bonus_history_is_adjusted_only_when_the_vendor_has_not():
    raw = series("INFY", split_at=40)
    ex_date = raw[40].session
    assert unchecked_gap(raw, {}) == ex_date
    adjusted = adjust_candles(raw, {ex_date: 2})
    assert {candle.close for candle in adjusted} == {50}
    assert (adjusted[0].volume, adjusted[-1].volume) == (2000, 1000)
    assert unchecked_gap(adjusted, {ex_date: 2}) is None
    assert adjust_candles(adjusted, {ex_date: 2}) == adjusted
    assert adjust_candles(raw, {ex_date: 1}) == raw
    assert unchecked_gap(raw, {ex_date: 1}) is None


def test_one_unusable_stock_does_not_stop_history_for_the_rest(monkeypatch):
    class Provider:
        limited = False

        def history(self, symbol, start, end):
            if symbol == "NEWIPO":
                return series(symbol, 20)
            if symbol == "BROKEN":
                raise InvalidMarketData("fixture")
            if symbol == "TCS" and not self.limited:
                self.limited = True
                raise MarketDataRateLimited(1)
            return series(symbol, split_at=40 if symbol == "SPLIT" else None)

        def stream(self, symbols):
            yield from ()

    class QuickEvent(Event):
        def wait(self, timeout=None):
            return super().wait(0.01)

    monkeypatch.setattr(runtime, "Event", QuickEvent)
    feed = SessionFeed(Provider(), account(symbols=("NEWIPO", "INFY", "BROKEN", "SPLIT", "TCS")), DAY, DAY - timedelta(days=1))
    limited = complete = None
    try:
        while complete is None:
            event = feed.events.get(timeout=5)
            if isinstance(event, FeedFailure) and event.channel == "history":
                limited = event.reason
            if isinstance(event, HistoryReady):  # The first one already covers every stock.
                complete = event
    finally:
        feed.stop.set()
    assert limited == "MarketDataRateLimited"
    assert set(complete.history) == {"INFY", "TCS"}
    assert complete.failed == {
        "NEWIPO": "HISTORY_InvalidMarketData", "BROKEN": "HISTORY_InvalidMarketData",
        "SPLIT": f"CHECK_PRICE_GAP_{sessions(60)[40].isoformat()}",
    }


def test_history_updates_in_one_cycle_keep_all_candles(tmp_path):
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, account())) as store:
        bot = LivePaperRuntime(store, account(), NseCalendar())
        first, second = (
            HistoryReady(DAY - timedelta(days=1), OPEN, series(symbol), {}) for symbol in ("INFY", "TCS"))
        step(bot, OPEN, first, second)
        assert {symbol: len(rows) for symbol, rows in read_telemetry(path, now=OPEN, candle_limit=100)[
            "candles_by_symbol"].items()} == {"INFY": 60, "TCS": 60}


def test_daily_value_low_and_strategy_version_are_recorded(held):
    store, bot = reopen(held)
    with closing(store):
        for seconds, price in ((0, 105), (1, 96), (2, 110)):
            when = NEXT + timedelta(seconds=seconds)
            step(bot, when, tick("INFY", price, when))
        view = read_telemetry(held, now=when)
        assert [row["session"] for row in view["daily_equity"]] == ["2026-12-09", "2026-12-10"]
        today = view["daily_equity"][-1]
        assert today["low"] < today["equity"] == view["portfolio"]["mark_to_market_equity_inr"]
        assert today["strategy_version"] == view["strategy_version"] == STRATEGY_VERSION
        assert bot.state.positions["INFY"].order.strategy_version == STRATEGY_VERSION
        snapshot = LiveTelemetryAdapter(held, clock=lambda: when).get_dashboard()
        assert [point.trade_id for point in snapshot.portfolio.equity_curve] == [
            "ACCOUNT-START", "DAY-2026-12-09", "DAY-2026-12-10"]
        # The low came before the day's recovery, so only the earlier peak counts.
        assert snapshot.portfolio.max_drawdown_pct == round((1 - today["low"] / 100_000) * 100, 2) > 0


def test_heartbeat_committed_during_a_read_counts_as_alive(held):
    store, bot = reopen(held)
    with closing(store):
        step(bot, NEXT, tick("INFY", 99, NEXT))
        view = read_telemetry(held, now=NEXT - timedelta(milliseconds=50))
        assert view["process_heartbeat_status"] == "ALIVE"
        assert view["feed_status"] == "LIVE_FEED_FRESH"


def test_account_created_before_daily_values_still_opens(held):
    with closing(LiveStore(held, account())) as store:
        with store.db:
            store.db.execute("DROP TABLE live_equity")
        assert read_telemetry(held, now=NEXT)["daily_equity"] == []
    store, bot = reopen(held)
    with closing(store):
        step(bot, NEXT, tick("INFY", 100, NEXT))
        assert len(read_telemetry(held, now=NEXT)["daily_equity"]) == 1


@pytest.mark.parametrize("actions", [{"WIPRO": {EX_DATE: 2}}, {"INFY": {EX_DATE: 0.5}}, {"INFY": {EX_DATE: float("nan")}}])
def test_invalid_corporate_actions_are_rejected(actions):
    with pytest.raises(ValidationError):
        account(actions)
