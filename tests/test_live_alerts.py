import io
import json
import sqlite3
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import Mock, mock_open

import pytest

from alphacouncil.live import __main__ as cli
from alphacouncil.live import alerts
from alphacouncil.live.calendar import IST, NseCalendar

OPEN = datetime(2026, 1, 27, 9, 15, tzinfo=IST)
NOW = OPEN + timedelta(minutes=10)
CALENDAR = NseCalendar()
HEALTHY = {
    "process_heartbeat_status": "ALIVE",
    "feed_status": "LIVE_FEED_FRESH",
    "history_as_of_session": "2026-01-23",
}


def keys(snapshot, now=NOW, calendar=CALENDAR):
    return {item.key for item in alerts.conditions(snapshot, now, calendar)}


def test_heartbeat_uses_calendar_even_when_bot_reports_closed():
    offline = dict(HEALTHY, process_heartbeat_status="OFFLINE", session_open=False)
    assert keys(offline) == {"heartbeat"}
    holiday = NOW - timedelta(days=1)
    assert not keys(offline, holiday)
    assert keys(dict(offline, process_heartbeat_status="STALE"), holiday) == {"heartbeat"}
    special = NseCalendar(overrides={holiday.date(): (time(9, 24), time(10))})
    assert keys(offline, holiday, special) == {"heartbeat"}
    assert not keys(offline, NOW.replace(hour=15, minute=30))


def test_calendar_conditions():
    calendar = NseCalendar(end=date(2026, 2, 26), holidays=frozenset())
    assert keys(None, NOW - timedelta(days=1), calendar) == {"telemetry"}
    assert keys(None, NOW, calendar) == {"telemetry", "calendar_end"}
    expired = dict(HEALTHY, feed_error="NSE_CALENDAR_OUT_OF_COVERAGE")
    assert keys(expired, NOW + timedelta(days=31), calendar) == {"calendar"}


def test_history_checks_previous_trading_day_and_reload_errors():
    assert not keys(HEALTHY)
    for snapshot in (
        dict(HEALTHY, history_as_of_session=None),
        dict(HEALTHY, history_as_of_session="2026-01-22"),
        dict(HEALTHY, feed_error="history: WORKER_ERROR"),
    ):
        assert not keys(snapshot, OPEN + timedelta(seconds=299))
        assert keys(snapshot, OPEN + timedelta(minutes=5)) == {"history"}
        assert not keys(snapshot, OPEN - timedelta(seconds=1))
    assert not keys(dict(HEALTHY, feed_error="stream: WORKER_ERROR"))


def test_feed_threshold_and_risk():
    stale = dict(HEALTHY, feed_status="LIVE_FEED_STALE", last_market_tick_utc=None)
    assert not keys(stale, OPEN + timedelta(minutes=2))
    assert keys(stale, OPEN + timedelta(seconds=121)) == {"feed"}
    assert not keys(stale, OPEN - timedelta(minutes=1))
    assert not keys(dict(stale, last_market_tick_utc=NOW.isoformat()))
    snapshot = dict(stale, feed_status="ACCESS_ERROR",
                    risk={"is_session_halted": True, "is_strategy_frozen": True},
                    paused_symbols={"INFY": "missing quote", "ITC": "missing bars"})
    assert keys(snapshot) == {"access", "feed", "halt", "freeze", "paused:INFY", "paused:ITC"}
    assert keys(dict(stale, feed_status="RATE_LIMITED")) == {"feed", "rate_limit"}


def test_partial_feed_outage_with_continued_ticks():
    lines = []
    watcher = alerts.AlertWatcher(CALENDAR, [lines.append])
    for minute in (0, 1, 2, 3):
        now = NOW + timedelta(minutes=minute)
        watcher.poll(dict(HEALTHY, feed_status="LIVE_FEED_STALE",
                          last_market_tick_utc=now.isoformat()), now)
    assert [json.loads(line)["key"] for line in lines] == ["feed"]
    watcher.poll(HEALTHY, now)
    watcher.poll(dict(HEALTHY, feed_status="LIVE_FEED_STALE",
                      last_market_tick_utc=now.isoformat()), now)
    assert len(lines) == 2


def test_transitions_reminders_and_unknown_state():
    events = []
    watcher = alerts.AlertWatcher(CALENDAR, [lambda line: events.append(json.loads(line))])
    problem = dict(HEALTHY, process_heartbeat_status="STALE", paused_symbols={"ITC": "no bars"})
    for seconds in (0, 3599, 3600, 3601):
        watcher.poll(problem, NOW + timedelta(seconds=seconds))
    assert [(e["key"], e["event"]) for e in events] == [
        ("heartbeat", "alert"), ("paused:ITC", "alert"), ("heartbeat", "reminder"),
    ]
    watcher.poll(None, NOW + timedelta(minutes=61))
    assert len(events) == 4
    assert events[-1]["key"] == "telemetry"
    for minute in (62, 63):
        watcher.poll(HEALTHY, NOW + timedelta(minutes=minute))
    assert sorted(e["key"] for e in events if e["event"] == "recovery") == [
        "heartbeat", "paused:ITC", "telemetry",
    ]


def test_trade_journal_rollover_and_initial_failed_read():
    def journal(count):
        trades = [
            {"position": {"order": {"order_id": n, "setup": {"symbol": "INFY"}}},
             "exit_reason": "STOP", "net_pnl": -10.5}
            for n in range(count, count - 100, -1)
        ]
        return dict(HEALTHY, recent_trades=trades, portfolio={"closed_trades_count": count})

    events = []
    watcher = alerts.AlertWatcher(CALENDAR, [lambda line: events.append(json.loads(line))])
    for snapshot in (None, journal(105), None, journal(107), journal(107)):
        watcher.poll(snapshot, NOW)
    assert [e["key"] for e in events if e["event"] == "trade"] == ["trade:106", "trade:107"]
    watcher = alerts.AlertWatcher(CALENDAR, [lambda line: events.append(json.loads(line))])
    earlier = journal(107)
    earlier["recent_trades"].pop(42)
    earlier["portfolio"]["closed_trades_count"] -= 1
    watcher.poll(earlier, NOW)
    watcher.poll(journal(107), NOW)
    assert events[-1]["key"] == "trade:65"


def test_close_outside_telemetry_window(monkeypatch):
    ids = [5, 9]

    def trade(n):
        return {"position": {"order": {"order_id": n, "setup": {"symbol": "ITC"}}},
                "exit_reason": "TARGET", "net_pnl": 20}

    def read(path, *, now):
        return dict(HEALTHY, portfolio={"closed_trades_count": len(ids)}, recent_trades=[trade(9)])

    def journal(path):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE live_trades (id INTEGER PRIMARY KEY, payload TEXT)")
        db.executemany("INSERT INTO live_trades VALUES (?, ?)", [(n, json.dumps(trade(n))) for n in ids])
        db.commit()
        return db

    monkeypatch.setattr(alerts, "read_telemetry", read)
    monkeypatch.setattr(alerts, "open_read_only", journal)
    lines = []
    watcher = alerts.AlertWatcher(CALENDAR, [lines.append])
    watcher.poll(watcher.read(Path("db"), NOW), NOW)
    ids.append(2)
    for _ in range(2):
        watcher.poll(watcher.read(Path("db"), NOW), NOW)
    assert [json.loads(line)["key"] for line in lines] == ["trade:2"]


def test_failed_sinks_retry_only_telegram():
    local, attempts = [], []

    def broken(line):
        raise OSError

    def telegram(line):
        attempts.append(line)
        if len(attempts) == 1:
            raise OSError
        return len(attempts) > 2

    watcher = alerts.AlertWatcher(CALENDAR, [broken, local.append], telegram)
    for _ in range(4):
        watcher.poll(None, NOW)
    assert len(local) == 1
    assert attempts == local * 3


@pytest.mark.parametrize("token,chat", [("secret", ""), ("", "123"), ("secret", "123")])
def test_watch_local_output_and_telegram(monkeypatch, capsys, token, chat):
    stop = threading.Event()
    calls = []

    def read(path, *, now):
        stop.set()
        raise ValueError("secret")

    def send(*args):
        calls.append(args)
        raise OSError("secret")

    monkeypatch.setenv("ALPHACOUNCIL_TELEGRAM_BOT_TOKEN", token)
    monkeypatch.setenv("ALPHACOUNCIL_TELEGRAM_CHAT_ID", chat)
    monkeypatch.setattr(alerts, "read_telemetry", read)
    monkeypatch.setattr(alerts, "_telegram", send)
    clock = Mock()
    clock.now.return_value = NOW
    monkeypatch.setattr(alerts, "datetime", clock)
    log = mock_open()
    monkeypatch.setattr(Path, "open", log)
    for _ in range(2):
        stop.clear()
        alerts.watch(Path("db"), CALENDAR, Path("alerts.jsonl"), stop)
    output = capsys.readouterr()
    assert "secret" not in output.out + output.err
    log.assert_called_with("a", encoding="utf-8")
    assert "".join(call.args[0] for call in log().write.call_args_list) == output.out
    assert [json.loads(line)["key"] for line in output.out.splitlines()] == ["telemetry"] * 2
    assert len(calls) == (2 if token and chat else 0)


def test_telegram_rejects_redirects_and_checks_response(monkeypatch, capsys):
    replies = iter([b'{"ok":false}', b'{"ok":true}'])
    checks = []

    class Opener:
        def open(self, request, timeout):
            checks.append((request.get_method(), timeout))
            return io.BytesIO(next(replies))

    def opener(handler):
        checks.append(handler.redirect_request(None, None, 302, "", {}, "https://example.org"))
        return Opener()

    monkeypatch.setattr(alerts, "build_opener", opener)
    assert not alerts._telegram("secret", "123", "hello")
    assert alerts._telegram("secret", "123", "hello")
    assert not alerts._telegram("secret", "123", "hello")
    assert checks == [None, ("POST", 5)] * 3
    assert capsys.readouterr() == ("", "")


def test_held_stock_without_a_price_or_paused_is_critical():
    snapshot = dict(
        HEALTHY, positions={"INFY": {}, "ITC": {}, "TCS": {}}, paused_symbols={"ITC": "CHECK_PRICE_GAP"},
        stale_symbols=["INFY", "ITC", "TCS", "SBIN"],
        latest_ticks={"INFY": {"timestamp_utc": (NOW - timedelta(minutes=3)).isoformat()},
                      "TCS": {"timestamp_utc": (NOW - timedelta(minutes=1)).isoformat()}},
    )
    found = {item.key: item.severity for item in alerts.conditions(snapshot, NOW, CALENDAR)}
    assert found == {"paused:ITC": "critical", "quiet:INFY": "critical"}


def test_telegram_outage_is_bounded_and_does_not_retry_every_line():
    calls = []
    watcher = alerts.AlertWatcher(CALENDAR, [], lambda line: bool(calls.append(line)))
    watcher.pending = [str(number) for number in range(500)]
    watcher.poll(HEALTHY, NOW)
    assert len(watcher.pending) == alerts.MAX_UNSENT
    assert calls == ["300"]


def test_alert_command_runs_without_credentials(monkeypatch, tmp_path):
    config = tmp_path / "account.json"
    config.write_text('{"security_ids": {"INFY": 1594}}', encoding="utf-8")
    seen = []
    monkeypatch.setattr(cli, "watch", lambda *args: seen.append(args))
    monkeypatch.setattr(cli.signal, "signal", lambda *_: None)
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr("sys.argv", ["live", "alerts", "--config", str(config), "--db", "a.db", "--log", "a.jsonl"])
    assert cli.main() == 0
    assert (seen[0][0], seen[0][2]) == (Path("a.db"), Path("a.jsonl"))


def test_stopped_bot_does_not_clear_a_quiet_holding():
    events = []
    watcher = alerts.AlertWatcher(CALENDAR, [lambda line: events.append(json.loads(line))])
    watcher.poll(dict(HEALTHY, positions={"INFY": {}}, stale_symbols=["INFY"]), NOW)
    watcher.poll(dict(HEALTHY, positions={"INFY": {}}, process_heartbeat_status="STALE"), NOW)
    assert [(e["event"], e["key"]) for e in events] == [("alert", "quiet:INFY"), ("alert", "heartbeat")]
    watcher.poll(HEALTHY, NOW)
    assert sorted(e["key"] for e in events if e["event"] == "recovery") == ["heartbeat", "quiet:INFY"]


def test_history_load_after_a_midday_start_gets_its_grace_period():
    events = []
    watcher = alerts.AlertWatcher(CALENDAR, [lambda line: events.append(json.loads(line)["key"])])
    noon = OPEN + timedelta(hours=3)
    loading = dict(HEALTHY, history_as_of_session=None)
    watcher.poll(loading, noon)
    watcher.poll(loading, noon + timedelta(minutes=4))
    assert not events
    watcher.poll(loading, noon + timedelta(minutes=5))
    assert events == ["history"]
