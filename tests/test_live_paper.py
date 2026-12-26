"""Offline Phase 2 tests using explicitly artificial provider fixtures."""

from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
import json
import sqlite3

import pytest

from alphacouncil.data.feed import MarketDataFeed
from alphacouncil.data.provider import DailyCandle, InvalidMarketData, MarketDataUnavailable, TradeTick
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live import runtime
from alphacouncil.live.__main__ import diagnose
from alphacouncil.live.calendar import IST, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import LiveState, PaperLedger, Quote
from alphacouncil.live.runtime import FeedFailure, HistoryReady, LivePaperRuntime, SessionFeed, TickReceived
from alphacouncil.live.store import LiveStore
from alphacouncil.live.strategy import StrategyBar, StrategyHistory, prepare_history, scan_entry
from alphacouncil.live.telemetry import read_candles, read_telemetry
from alphacouncil.paper_runtime import PaperReplayRuntime

DAY = date(2026, 12, 9)
PRIOR = date(2026, 12, 8)
NOW = datetime(2026, 12, 9, 4, 30, tzinfo=timezone.utc)
HISTORY = StrategyHistory((StrategyBar(110, 112, 108, 110, 4),) * 31, 100_000, 0.02)


def setup(symbol, *, sector="IT", shares=100, stop=94):
    return PendingLimitOrder(symbol, sector, DAY.isoformat(), 100, stop, 115, shares,
                             7, 3, 2, 2, True, shares * (100 - stop), 30)


def tick(symbol, price, elapsed, *, venue_delay=0):
    received = NOW + timedelta(seconds=elapsed)
    return TickReceived(TradeTick(symbol, received - timedelta(seconds=venue_delay), price), received)


def history(*symbols):
    candles = [DailyCandle(symbol, PRIOR, 110, 112, 108, 110, 100_000) for symbol in symbols]
    return HistoryReady(PRIOR, NOW, candles, dict.fromkeys(symbols, HISTORY))


def cycle(bot, elapsed, *events):
    bot.cycle(NOW + timedelta(seconds=elapsed), events)


@pytest.fixture
def config():
    return LivePaperConfig(security_ids={"INFY": 1594})


def test_nse_calendar_weekends_holidays_utc_boundaries_and_overrides():
    calendar = NseCalendar(overrides={date(2026, 12, 12): (time(10), time(11))})
    assert calendar.active(datetime.combine(DAY, time(3, 44), timezone.utc)) is None
    assert calendar.active(datetime.combine(DAY, time(3, 45), timezone.utc)).day == DAY
    assert calendar.active(datetime.combine(DAY, time(10), timezone.utc)) is None
    assert calendar.session(date(2026, 1, 15)) is None
    assert calendar.session(date(2026, 12, 25)) is None
    assert calendar.session(date(2026, 12, 13)) is None
    assert calendar.session(date(2026, 12, 12)).opens.hour == 10
    assert calendar.session(date(2027, 1, 4)).opens.hour == 9
    assert calendar.previous_session(date(2027, 1, 1)) == date(2026, 12, 31)
    assert calendar.elapsed_sessions(date(2026, 12, 31), date(2027, 1, 4)) == 2
    assert calendar.session(date(2027, 1, 26)) is None
    assert calendar.session(date(2027, 10, 29)) is None
    weekdays = sum(date.fromordinal(n).weekday() < 5 for n in range(date(2027, 1, 1).toordinal(), date(2028, 1, 1).toordinal()))
    assert calendar.elapsed_sessions(date(2026, 12, 31), date(2027, 12, 31)) == weekdays - 10
    assert calendar.session(date(2028, 1, 3)) is None
    assert calendar.previous_session(date(2026, 12, 28)) == date(2026, 12, 24)
    assert calendar.elapsed_sessions(DAY, date(2026, 12, 14)) == 4


def test_existing_strategy_consumes_only_completed_candles():
    generated = MarketDataFeed(seed=42).get_multi_symbol_universe(["RELIANCE"], n_bars=150)["RELIANCE"]
    candles = [DailyCandle("RELIANCE", PRIOR - timedelta(days=149 - i), bar.open,
                           bar.high, bar.low, bar.close, bar.volume) for i, bar in enumerate(generated)]
    prepared = prepare_history(candles, "RELIANCE", PRIOR)
    assert prepared.bars[-1].close == candles[-1].close
    assert prepared.adv20 == pytest.approx(sum(candle.volume for candle in candles[-20:]) / 20)
    assert prepared.daily_volatility > 0
    # Pick a prefix with a signal from the unchanged daily strategy scan.
    orders = [scan_entry("RELIANCE", prepare_history(candles[:i], "RELIANCE", candles[i - 1].session),
                         100_000, DAY) for i in range(31, 80)]
    assert any(order is not None and order.stop_loss < order.limit_price < order.target_price for order in orders)
    with pytest.raises(InvalidMarketData, match="latest"):
        prepare_history(candles[:-1], "RELIANCE", PRIOR)


def test_stocks_that_were_skipped_now_trade_with_their_own_sector():
    generated = MarketDataFeed(seed=42).get_multi_symbol_universe(["RELIANCE"], n_bars=150)["RELIANCE"]

    def first_order(symbol):
        candles = [DailyCandle(symbol, PRIOR - timedelta(days=149 - i), bar.open, bar.high, bar.low, bar.close,
                               bar.volume) for i, bar in enumerate(generated)]
        orders = (scan_entry(symbol, prepare_history(candles[:i], symbol, candles[i - 1].session), 100_000, DAY)
                  for i in range(31, 80))
        return next(order for order in orders if order is not None)

    sectors = {symbol: first_order(symbol).sector for symbol in (
        "BHARTIARTL", "LT", "BSE", "CDSL", "DIXON", "POLYCAB", "TRENT", "RELIANCE", "NEWLISTING")}
    assert sectors == {
        "BHARTIARTL": "TELECOMMUNICATION", "LT": "NIFTY_INFRA", "BSE": "NIFTY_FIN_SERVICES",
        "CDSL": "NIFTY_FIN_SERVICES", "DIXON": "CONSUMER_DURABLES", "POLYCAB": "CAPITAL_GOODS",
        "TRENT": "CONSUMER_SERVICES", "RELIANCE": "NIFTY_ENERGY", "NEWLISTING": "UNCLASSIFIED",
    }


def test_runtime_passes_sector_direction_from_other_stocks(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *args: seen.update({symbol: args[-1]}))
    symbols = ("INFY", "TCS", "WIPRO", "RELIANCE")
    config = LivePaperConfig(security_ids={symbol: i for i, symbol in enumerate(symbols, 1)})
    rising = StrategyHistory((StrategyBar(110, 125, 108, 120, 4),) * 31, 100_000, 0.02)
    falling = StrategyHistory((StrategyBar(110, 112, 90, 95, 4),) * 31, 100_000, 0.02)
    event = history(*symbols)
    event.history.update(INFY=falling, TCS=rising, WIPRO=rising)
    with closing(LiveStore(tmp_path / "paper.sqlite3", config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        cycle(bot, 0, event, *(tick(symbol, event.history[symbol].bars[-1].close, 0) for symbol in symbols))
    assert seen == {"INFY": True, "TCS": False, "WIPRO": False, "RELIANCE": None}


def test_runtime_fill_costs_heartbeat_and_restart(tmp_path, monkeypatch, config):
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: setup(symbol))
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        cycle(bot, 0, history("INFY"), tick("INFY", 110, 0))
        order = bot.state.orders["INFY"]
        assert order.reserved_cash > order.shares * 100
        assert bot.state.cash == 100_000
        assert read_candles(path, "INFY")[0]["session"] == PRIOR.isoformat()
        first_heartbeat = read_telemetry(path, now=NOW)
        assert first_heartbeat["runtime_instance_id"] == bot.instance_id
        assert first_heartbeat["feed_status"] == "LIVE_FEED_FRESH"
        cycle(bot, 1, tick("INFY", 100, 1))  # The modeled buy price exceeds the limit.
        assert not bot.state.positions
        cycle(bot, 2, tick("INFY", 99, 2))
        position = bot.state.positions["INFY"]
        assert 99 < position.entry_price <= 100
        assert position.entry_fee > 0
        entry_cash = bot.state.cash
        assert entry_cash < 100_000 - 99 * position.shares
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        assert bot.state.positions["INFY"] == position
        cycle(bot, 3, tick("INFY", 118, 2))  # A reconnect cannot replay a consumed venue second.
        status = read_telemetry(path, now=NOW + timedelta(seconds=3))
        assert status["market_data_freshness"] == "FEED_UNAVAILABLE"
        assert status["process_heartbeat_status"] == "ALIVE"
        assert status["runtime_instance_id"] != first_heartbeat["runtime_instance_id"]
        assert status["last_market_tick_utc"] == (NOW + timedelta(seconds=2)).isoformat()
        assert not status["entry_enabled"]
        cycle(bot, 4, tick("INFY", 118, 4))  # Protective exit needs fresh data even before history reload.
        snapshot = read_telemetry(path, now=NOW + timedelta(seconds=4), candle_limit=1)
        assert snapshot["contract_version"] == 1
        assert snapshot["execution_mode"] == "REAL_MARKET_PAPER"
        assert snapshot["feed_status"] == "LIVE_FEED_FRESH"
        assert snapshot["latest_ticks"]["INFY"]["timestamp_utc"] == snapshot["last_market_tick_utc"]
        assert snapshot["candles_by_symbol"]["INFY"][0]["session"] == PRIOR.isoformat()
        assert snapshot["safety"]["read_only"] is True
        assert snapshot["safety"]["real_money_trading_enabled"] is False
        assert snapshot["safety"]["is_synthetic_replay"] is False
        assert snapshot["portfolio"]["reserved_cash_inr"] == 0
        assert snapshot["portfolio"]["closed_trades_count"] == 1
        assert snapshot["recent_orders"][0]["status"] == "FILLED"
        trade = snapshot["recent_trades"][0]
        assert 115 <= trade["exit_price"] < 118
        assert trade["exit_fee"] > 0
        assert snapshot["portfolio"]["cash_inr"] == pytest.approx(100_000 + trade["net_pnl"])
    assert read_telemetry(path, now=NOW + timedelta(seconds=30))["process_heartbeat_status"] == "STALE"


def test_quiet_symbol_does_not_block_others_and_a_disconnect_blocks_all(tmp_path, monkeypatch):
    config = LivePaperConfig(security_ids={"INFY": 1594, "TCS": 11536}, stale_after_seconds=5)
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: setup(symbol) if symbol == "INFY" else None)
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        cycle(bot, 0, history("INFY", "TCS"), tick("INFY", 110, 0))
        assert not bot.state.orders  # TCS still has its chance to trade first.
        cycle(bot, 6, tick("INFY", 110, 6))
        assert bot.state.orders
        assert read_telemetry(path, now=NOW + timedelta(seconds=6))["stale_symbols"] == ["TCS"]
        cycle(bot, 7, FeedFailure("stream", "StaleMarketData"))
        assert bot.state.feed_status == "RECONNECTING"
        assert read_telemetry(path, now=NOW + timedelta(seconds=7))["feed_status"] == "LIVE_FEED_STALE"
        cycle(bot, 8, tick("INFY", 99, 8, venue_delay=8))
        assert not bot.state.positions
        cycle(bot, 9, tick("INFY", 99, 9))
        assert bot.state.feed_status == "FRESH"
        assert bot.state.positions
        cycle(bot, 16)
        assert bot.state.feed_status == "STALE"


def test_quiet_holding_blocks_new_entries_but_not_other_exits(tmp_path, monkeypatch):
    config = LivePaperConfig(security_ids={"INFY": 1594, "TCS": 11536}, stale_after_seconds=5)
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: setup(symbol))
    with closing(LiveStore(tmp_path / "paper.sqlite3", config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        cycle(bot, 0, history("INFY", "TCS"), tick("INFY", 110, 0), tick("TCS", 110, 0))
        cycle(bot, 1, tick("INFY", 99, 1))
        assert set(bot.state.positions) == {"INFY"}
        cycle(bot, 8, tick("TCS", 99, 8))  # INFY has no current price, so total risk is unknown.
        assert set(bot.state.positions) == {"INFY"}
        cycle(bot, 9, tick("INFY", 99.5, 9))
        cycle(bot, 10, tick("TCS", 99, 10))
        assert set(bot.state.positions) == {"INFY", "TCS"}
        cycle(bot, 20, tick("INFY", 93, 20))
        assert set(bot.state.positions) == {"TCS"}


def test_reservations_and_exposure_are_shared_and_released():
    config = LivePaperConfig(security_ids={"INFY": 1594, "TCS": 11536, "ITC": 1660}, max_exposure_pct=0.25)
    ledger = PaperLedger(config)
    state = LiveState(cash=100_000, peak_equity=100_000, intraday_hwm=100_000, monthly_hwm=100_000)
    ledger.stage(state, setup("INFY", shares=1000, stop=98), HISTORY, NOW)
    assert state.orders["INFY"].shares == 200  # 20% per symbol.
    ledger.stage(state, setup("TCS", shares=1000, stop=98), HISTORY, NOW)
    assert state.orders["TCS"].shares == 50  # 25% combined exposure.
    ledger.stage(state, setup("ITC", sector="FMCG"), HISTORY, NOW)
    assert "ITC" not in state.orders
    reserved = ledger.reserved(state)
    ledger.finish(state, "TCS", "EXPIRED", NOW)
    assert ledger.reserved(state) < reserved
    ledger.stage(state, setup("ITC", sector="FMCG"), HISTORY, NOW)
    assert state.orders["ITC"].shares == 50


def test_mark_to_market_halt_cancels_working_entry_and_allows_stop_exit(tmp_path, monkeypatch):
    config = LivePaperConfig(security_ids={"INFY": 1594, "TCS": 11536})
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: setup(symbol, shares=150, stop=98))
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        cycle(bot, 0, history("INFY", "TCS"), tick("INFY", 110, 0), tick("TCS", 110, 0))
        assert len(bot.state.orders) == 2
        cycle(bot, 1, tick("INFY", 99, 1))
        assert "INFY" in bot.state.positions
        cycle(bot, 2, tick("INFY", 114, 2))
        cycle(bot, 3, tick("INFY", 99.5, 3))
        assert bot.state.session_halted and not bot.state.monthly_frozen
        assert "INFY" in bot.state.positions and not bot.state.orders
        cycle(bot, 4, tick("INFY", 80, 4))
        assert not bot.state.orders and not bot.state.positions
        status = read_telemetry(path, now=NOW + timedelta(seconds=4))
        assert status["recent_trades"][0]["exit_reason"] == "STOP_LOSS_HIT"
        assert status["recent_trades"][0]["exit_price"] < 80
        assert status["recent_orders"][0]["status"] == "RISK_HALT"


def test_pending_orders_and_session_boundary_recover(tmp_path, monkeypatch, config):
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: setup(symbol))
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        cycle(bot, 0, history("INFY"), tick("INFY", 110, 0))
        pending = bot.state.orders["INFY"]
        close = datetime.combine(DAY, time(15, 30), IST)
        close_utc = close.astimezone(timezone.utc)
        final_trade = TradeTick("INFY", close_utc - timedelta(seconds=1), 99)
        received_at_close = TickReceived(final_trade, close_utc)
        bot.cycle(close_utc - timedelta(milliseconds=1), [received_at_close])
        bot.cycle(close, [received_at_close])
        assert bot.state.orders["INFY"] == pending
        idle = read_telemetry(path, now=close)
        assert idle["process_heartbeat_status"] == "ALIVE"
        assert idle["process_heartbeat_utc"] == close_utc.isoformat()
        assert idle["session_open"] is False
        bot.cycle(close, stopping=True)
        assert read_telemetry(path, now=close)["process_heartbeat_status"] == "OFFLINE"
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        assert bot.state.orders["INFY"] == pending
        assert bot.state.evaluated == {"INFY"}


def test_entry_expiry_releases_reservation_after_missed_sessions(tmp_path, monkeypatch, config):
    def expiring_setup(symbol, *_):
        intent = setup(symbol)
        intent.expiry_bars = 1
        return intent

    monkeypatch.setattr(runtime, "scan_entry", expiring_setup)
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        cycle(bot, 0, history("INFY"), tick("INFY", 110, 0))
        assert bot.ledger.reserved(bot.state) > 0
    with closing(LiveStore(path, config)) as store:
        bot = LivePaperRuntime(store, config, NseCalendar())
        reopening = NOW + timedelta(days=2)
        bot.cycle(reopening)
        assert bot.ledger.reserved(bot.state) == 0
        assert read_telemetry(path, now=reopening)["recent_orders"][0]["status"] == "EXPIRED"


def test_sqlite_writer_lock_and_atomic_failure(tmp_path, config):
    path = tmp_path / "paper.sqlite3"
    with closing(LiveStore(path, config)) as store:
        with pytest.raises(ValueError, match="writer lock"):
            LiveStore(path, config)
        state = store.load()
        ledger = PaperLedger(config)
        ledger.stage(state, setup("INFY"), HISTORY, NOW)
        state.quotes["INFY"] = Quote(price=99, trade_at=NOW + timedelta(seconds=1), received_at=NOW)
        result = ledger.fill(state, "INFY", state.quotes["INFY"])
        with pytest.raises(sqlite3.IntegrityError):
            store.commit(state, [result, result], [], [])
        assert store.load().cash == 100_000
        assert store.db.execute("SELECT count(*) FROM live_orders").fetchone()[0] == 0
        with pytest.raises(ValueError, match="has not recorded"):
            read_telemetry(path)
    with pytest.raises(ValueError, match="configuration mismatch"):
        LiveStore(path, config.model_copy(update={"initial_capital": 200_000}))
    with pytest.raises(ValueError, match="separate database"):
        PaperReplayRuntime(path)
    replay_path = tmp_path / "replay.sqlite3"
    with closing(PaperReplayRuntime(replay_path, bars=31)):
        with pytest.raises(ValueError, match="separate database"):
            LiveStore(replay_path, config)


def test_stream_worker_resubscribes_and_diagnostic_is_data_only(monkeypatch, config):
    monkeypatch.setattr(runtime, "utc_now", lambda: NOW)
    monkeypatch.setattr("alphacouncil.live.__main__.utc_now", lambda: NOW)

    class Provider:
        attempts = 0

        def history(self, symbol, start, end):
            return [DailyCandle(symbol, PRIOR - timedelta(days=30 - i), 110, 112, 108, 110, 100_000)
                    for i in range(31)]

        def stream(self, symbols):
            self.attempts += 1
            if self.attempts == 1:
                raise MarketDataUnavailable("fixture disconnect")
            yield TradeTick(symbols[0], NOW, 110)

    provider = Provider()
    feed = SessionFeed(provider, config, DAY, PRIOR)
    seen = []
    try:
        for _ in range(3):
            seen.append(feed.events.get(timeout=5))
    finally:
        feed.stop.set()
        for thread in feed.threads:
            thread.join(timeout=5)
    assert any(isinstance(event, HistoryReady) for event in seen)
    assert any(isinstance(event, FeedFailure) for event in seen)
    assert any(isinstance(event, TickReceived) for event in seen)
    assert provider.attempts >= 2
    result = diagnose(provider, NseCalendar(), "INFY", check_stream=True)
    assert result["history"] == result["stream"] == "OK"
    assert result["market_data_exchange_utc"] == NOW.isoformat()


def test_config_rejects_embedded_secrets_and_invalid_symbols(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"security_ids": {"INFY": 1594}, "access_token": "test-placeholder"}))
    with pytest.raises(ValueError):
        LivePaperConfig.load(path)
    with pytest.raises(ValueError):
        LivePaperConfig(security_ids={"infy": 1594})
