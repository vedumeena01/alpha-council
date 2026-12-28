"""Recorded-market replay: real engine, simulated clock, honest labels."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from threading import Event

import pytest

from alphacouncil.api.live_adapter import LiveTelemetryAdapter
from alphacouncil.data.provider import DailyCandle, InvalidMarketData
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live import runtime
from alphacouncil.live.calendar import IST
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.replay import PriceBar, RecordedMarket, Replay, ReplayError, load_market, record
from alphacouncil.live.runtime import LivePaperRuntime, RecordedAccountError
from alphacouncil.live.store import LiveStore
from alphacouncil.live.telemetry import read_telemetry

ROOT = Path(__file__).parents[1]
CONFIG = LivePaperConfig(security_ids={"INFY": 1594})


def weekdays(count, end=date(2026, 11, 20)):
    days = []
    while len(days) < count:
        if end.weekday() < 5:
            days.append(end)
        end -= timedelta(days=1)
    return days[::-1]


def market(*last, intraday=None):
    """Flat history around 105, then the given (open, high, low, close) sessions."""
    prices = [(105, 107, 103, 105)] * 40 + list(last)
    candles = [DailyCandle("INFY", day, *p, 1_000_000) for day, p in zip(weekdays(len(prices)), prices)]
    return RecordedMarket("test prices", {"INFY": 1594}, {"INFY": candles}, intraday or {}, 5 if intraday else None)


@pytest.fixture
def setup(monkeypatch):
    """Buy at 100, stop 94, target 115, on every scan."""
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, *_: PendingLimitOrder(
        symbol, "NIFTY_IT", "2026-11-19", 100, 94, 115, 50, 7, 3, 2, 2, True, 300, 30))


def play(tmp_path, recorded, sessions):
    path = tmp_path / "replay.sqlite3"
    with closing(LiveStore(path, CONFIG)) as store:
        Replay(recorded, store, CONFIG, sessions).run(0, Event())
    return read_telemetry(path)


def test_stop_comes_before_target_when_one_candle_reaches_both(tmp_path, setup):
    snapshot = play(tmp_path, market((105, 106, 99, 101), (101, 120, 90, 110)), 2)
    [trade] = snapshot["recent_trades"]
    assert trade["exit_reason"] == "STOP_LOSS_HIT"
    # The stop trades at its own level less slippage, not at the day's low of 90.
    assert 93.5 < trade["exit_price"] < 94
    assert 99.9 < trade["position"]["entry_price"] <= 100


def test_a_gap_below_the_stop_exits_at_the_open(tmp_path, setup):
    snapshot = play(tmp_path, market((105, 106, 99, 101), (91, 120, 90, 110)), 2)
    [trade] = snapshot["recent_trades"]
    assert trade["exit_price"] < 91


def test_target_exit_and_day_long_entry(tmp_path, setup):
    snapshot = play(tmp_path, market((105, 106, 99, 101), (101, 120, 100, 118)), 2)
    [trade] = snapshot["recent_trades"]
    assert trade["exit_reason"] == "TARGET_HIT" and 115 <= trade["exit_price"] < 115.5


def test_the_scan_never_sees_the_replayed_day(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(runtime, "scan_entry", lambda symbol, history, equity, day, support: seen.append(
        (day, history.bars[-1].close)))
    recorded = market((105, 107, 103, 106), (106, 108, 104, 107), (107, 109, 105, 108))
    snapshot = play(tmp_path, recorded, 3)
    assert [close for _, close in seen] == [105, 106, 107]
    assert max(snapshot["latest_ticks"]["INFY"]["price"], 0) == 108
    assert snapshot["history_as_of_session"] < snapshot["current_session"]


def test_minute_candles_drive_the_same_engine(tmp_path, setup):
    recorded = market((105, 106, 99, 101), (101, 120, 90, 110))
    day = recorded.sessions[-1]
    at = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    step = timedelta(minutes=5)
    # The minute path reaches the target first, which daily candles cannot show.
    bars = [PriceBar(at, step, 101, 120, 101, 116), PriceBar(at + step, step, 116, 116, 90, 92)]
    recorded = market((105, 106, 99, 101), (101, 120, 90, 110), intraday={"INFY": {day: bars}})
    [trade] = play(tmp_path, recorded, 2)["recent_trades"]
    assert trade["exit_reason"] == "TARGET_HIT"


def test_replay_is_never_labelled_live(tmp_path, setup):
    snapshot = play(tmp_path, market((105, 106, 99, 101)), 1)
    assert snapshot["execution_mode"] == "RECORDED_MARKET_REPLAY"
    assert snapshot["feed_status"] == snapshot["market_data_freshness"] == "REPLAY_COMPLETED"
    assert "LIVE_FEED" not in json.dumps(snapshot) and "Dhan" not in json.dumps(snapshot)

    view = LiveTelemetryAdapter(tmp_path / "replay.sqlite3").get_dashboard("live")
    assert view.safety.mode_label.startswith("RECORDED") and "NOT LIVE" in view.safety.safety_notice
    assert view.connection.is_replay_mode and view.connection.replay_completed
    assert view.engine.recording.source == "test prices"
    assert [stage.key for stage in view.engine.stages] == [
        "prices", "history", "scan", "signals", "risk", "orders", "exits"]
    assert view.engine.decisions[0].decision == "ORDER_PLACED"
    assert "stop ₹94.00, target ₹115.00, score 7.0/7" in view.engine.decisions[0].reason
    assert {log.source for log in view.logs} == {"RECORDED_MARKET_RUNTIME"}


def test_running_replay_reports_recorded_prices_and_notices_a_dead_process(tmp_path, setup):
    path = tmp_path / "replay.sqlite3"
    recorded = market((105, 106, 99, 101), (101, 105, 99, 104))
    with closing(LiveStore(path, CONFIG)) as store:
        replay = Replay(recorded, store, CONFIG, 2)
        replay._play_session(replay.days[0], 0, Event())
        now = datetime.now(timezone.utc)
        live = read_telemetry(path, now=now)
        assert live["feed_status"] == "RECORDED_PRICES" and live["process_heartbeat_status"] == "ALIVE"
        assert live["session_open"] and live["portfolio"]["marks_fresh"]
        dead = read_telemetry(path, now=now + timedelta(minutes=1))
        assert dead["feed_status"] == "FEED_UNAVAILABLE" and dead["process_heartbeat_status"] == "STALE"


def test_replay_and_live_accounts_cannot_be_mixed(tmp_path, setup):
    recorded = market((105, 106, 99, 101))
    path = tmp_path / "replay.sqlite3"
    play(tmp_path, recorded, 1)
    with closing(LiveStore(path, CONFIG)) as store:
        with pytest.raises(ReplayError):
            Replay(recorded, store, CONFIG, 1)
        with pytest.raises(RecordedAccountError):
            LivePaperRuntime(store, CONFIG, recorded.calendar()).run(None, Event())


class Provider:
    def __init__(self, candles):
        self.candles = candles

    def history(self, symbol, start, end):
        if symbol == "TCS":
            raise InvalidMarketData("Candle OHLC values are inconsistent")
        return [c for c in self.candles if start <= c.session < end]

    def intraday(self, symbol, day, last, minutes):
        at = datetime(last.year, last.month, last.day, 9, 15, tzinfo=IST)
        auction = at.replace(hour=15, minute=30)
        return [(int(t.timestamp()), DailyCandle(symbol, last, 105, 106, 99, 101, 10)) for t in (at, auction)]


def test_record_and_load_round_trip(tmp_path):
    config = LivePaperConfig(security_ids={"INFY": 1594, "TCS": 11536})
    candles = market((105, 106, 99, 101)).daily["INFY"]
    path = tmp_path / "days.recording.json"
    result = record(Provider(candles), config, path, sessions=1, minutes=5, today=date(2026, 11, 21))
    assert result["symbols"] == 1 and list(result["failed"]) == ["TCS"]
    loaded = load_market(path, config.security_ids)
    assert loaded.daily["INFY"] == candles and loaded.security_ids == {"INFY": 1594}
    # The closing auction is outside the session that the engine trades.
    assert len(loaded.bars("INFY", candles[-1].session)) == 1
    assert loaded.source == "DhanHQ 5-minute candles"


@pytest.mark.parametrize("content", ["not json", "{}", "[]", '{"format": "alpha-council.recording.v1"}'])
def test_bad_recordings_are_refused_with_a_clear_message(tmp_path, content):
    path = tmp_path / "bad.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ReplayError, match="bad.json"):
        load_market(path, CONFIG.security_ids)


def test_repository_prices_cover_the_demo_configuration():
    config = LivePaperConfig.load(ROOT / "config" / "recorded-demo.json")
    recorded = load_market(ROOT / "alphacouncil" / "data" / "real_cache", config.security_ids)
    assert recorded.security_ids == config.security_ids and len(recorded.sessions) > 400

