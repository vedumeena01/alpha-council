"""Unattended running: restarts, token renewal, the operator stop, backups, reports and the readiness gates."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from email.message import Message
import io
import json
import sqlite3
from subprocess import TimeoutExpired
import time
from urllib.error import HTTPError, URLError

import pytest

from alphacouncil.data import dhan
from alphacouncil.data.provider import DailyCandle, MarketDataAccessError, MarketDataUnavailable, TradeTick
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live import __main__ as cli
from alphacouncil.live import daybook, readiness, runtime
from alphacouncil.live.calendar import IST, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.instruments import InstrumentListError, check_instruments
from alphacouncil.live.runtime import HistoryReady, LivePaperRuntime, TickReceived
from alphacouncil.live.store import LiveStore, stop_file
from alphacouncil.live.strategy import StrategyBar, StrategyHistory
from alphacouncil.live.supervisor import Supervisor, SupervisorStopped
from alphacouncil.live.telemetry import read_telemetry

DAY = date(2026, 12, 9)
OPEN = datetime(2026, 12, 9, 10, tzinfo=IST).astimezone(timezone.utc)
EVENING = datetime(2026, 12, 9, 21, tzinfo=IST).astimezone(timezone.utc)
CONFIG = LivePaperConfig(security_ids={"INFY": 1594})
HISTORY = StrategyHistory((StrategyBar(110, 112, 108, 110, 4),) * 31, 100_000, 0.02)


class FakeProcess:
    def __init__(self, environment):
        self.environment, self.code, self.killed, self.hangs = environment, None, False, False
        self.stdin = self

    def close(self):
        if not self.hangs:
            self.code = 0

    def poll(self):
        return self.code

    def wait(self, timeout):
        if self.code is None:
            raise TimeoutExpired("bot", timeout)
        return self.code

    def kill(self):
        self.killed, self.code = True, 1


class Rig:
    def __init__(self, tmp_path):
        self.bots, self.alerts, self.said, self.renewals = [], [], [], []
        self.answer = lambda token: token + "+"
        self.supervisor = Supervisor(
            tmp_path / "c.json", tmp_path / "paper.sqlite3", tmp_path / "log", NseCalendar(), "1", "token",
            spawn=self.spawn, renew=self.renew, report=lambda now, condition: self.said.append(condition),
        )

    def spawn(self, arguments, environment):
        process = FakeProcess(environment)
        (self.bots if arguments[0] == "run" else self.alerts).append(process)
        return process

    def renew(self, client_id, token):
        self.renewals.append(token)
        return self.answer(token)


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_token_is_renewed_at_start_and_outside_market_hours_and_only_the_bot_gets_it(rig):
    step = rig.supervisor.step
    step(OPEN)
    assert rig.bots[0].environment["DHAN_ACCESS_TOKEN"] == "token+" and not rig.alerts
    step(OPEN + timedelta(seconds=31))  # Alerts start without a heartbeat too, to report exactly that.
    assert not any("DHAN" in name for name in rig.alerts[0].environment)
    step(OPEN + timedelta(hours=5))
    assert len(rig.renewals) == 1
    rig.supervisor.heartbeat = OPEN + timedelta(hours=12)
    step(OPEN + timedelta(hours=12))
    step(OPEN + timedelta(hours=12, seconds=2))
    assert rig.renewals == ["token", "token+"]
    assert rig.bots[0].code == 0 and rig.bots[1].environment["DHAN_ACCESS_TOKEN"] == "token++"


def test_a_failed_renewal_keeps_the_bot_running(rig):
    def busy(token):
        raise MarketDataUnavailable("busy")

    def refuse(token):
        raise MarketDataAccessError("refused")

    rig.answer = busy
    for minutes in (0, 1, 5):
        rig.supervisor.heartbeat = OPEN + timedelta(minutes=minutes)
        rig.supervisor.step(OPEN + timedelta(minutes=minutes))
    assert len(rig.renewals) == 2 and [c.key for c in rig.said] == ["token"]
    rig.answer = refuse
    for minutes in (10, 20):
        rig.supervisor.heartbeat = OPEN + timedelta(minutes=minutes)
        rig.supervisor.step(OPEN + timedelta(minutes=minutes))
    assert len(rig.renewals) == 3 and rig.said[-1].severity == "critical"
    assert len(rig.bots) == 1 and rig.bots[0].code is None


def test_a_crashed_bot_restarts_with_growing_waits_and_then_gives_up(rig):
    now = OPEN
    rig.supervisor.step(now)
    waits = []
    with pytest.raises(SupervisorStopped, match="6 times"):
        while True:
            rig.bots[-1].code = 1
            count = len(rig.bots)
            rig.supervisor.step(now)
            crashed = now
            while len(rig.bots) == count:
                now += timedelta(seconds=1)
                rig.supervisor.step(now)
            waits.append((now - crashed).seconds)
    assert waits == [5, 10, 20, 40, 80]


def test_a_long_healthy_run_resets_the_crash_count(rig):
    now = OPEN
    for _ in range(8):
        rig.supervisor.heartbeat = now
        rig.supervisor.step(now)
        rig.bots[-1].code = 1
        now += timedelta(minutes=11)
        rig.supervisor.step(now)
        now += timedelta(seconds=6)
    assert rig.supervisor.bot.failures == 1


def test_a_settings_error_is_not_retried(rig):
    rig.supervisor.step(OPEN)
    rig.bots[0].code = 2
    with pytest.raises(SupervisorStopped, match="settings"):
        rig.supervisor.step(OPEN)


def test_a_bot_without_a_heartbeat_is_killed_and_restarted(rig):
    rig.supervisor.step(OPEN)
    rig.bots[0].hangs = True
    rig.supervisor.step(OPEN + timedelta(seconds=89))
    assert not rig.bots[0].killed
    rig.supervisor.step(OPEN + timedelta(seconds=91))
    assert rig.bots[0].killed and "stopped responding" in rig.said[-1].message
    rig.supervisor.step(OPEN + timedelta(seconds=97))
    assert len(rig.bots) == 2


def test_alerts_failures_never_stop_the_bot(rig):
    now = OPEN
    for _ in range(16):
        rig.supervisor.heartbeat = now
        rig.supervisor.step(now)
        rig.alerts[-1].code = 1
        now += timedelta(minutes=6)
    assert len(rig.bots) == 1 and len(rig.alerts) > 6


def test_real_processes_start_recover_and_stop_together(tmp_path):
    today = datetime.now(IST).date()
    closed = {str(today + timedelta(days=n)): None for n in (0, 1)}  # A closed market, so nothing connects to Dhan.
    config, db = tmp_path / "c.json", tmp_path / "paper.sqlite3"
    config.write_text(json.dumps({"security_ids": {"INFY": 1594}, "calendar": {
        "start": str(today - timedelta(days=5)), "end": str(today + timedelta(days=90)), "holidays": [], "overrides": closed,
    }}))
    calendar = LivePaperConfig.load(config).calendar.build()
    supervisor = Supervisor(config, db, tmp_path / "log", calendar, "1", "token",
                            renew=lambda client, token: token, report=lambda *_: None)

    def alive(process, other_than=None):
        for _ in range(150):
            supervisor.step(datetime.now(timezone.utc))
            try:
                snapshot = read_telemetry(db)
                if snapshot["process_heartbeat_status"] == "ALIVE" and snapshot["runtime_instance_id"] != other_than:
                    return snapshot["runtime_instance_id"]
            except Exception:
                pass
            time.sleep(0.2)
        raise AssertionError("no heartbeat")

    try:
        first = alive(supervisor.bot)
        supervisor.bot.process.kill()
        second = alive(supervisor.bot, first)
        assert second != first
        children = supervisor.bot.process, supervisor.alerts.process
    finally:
        supervisor.close()
    assert [child.returncode for child in children] == [0, 0]
    assert read_telemetry(db)["process_heartbeat_status"] == "OFFLINE"


def reply(monkeypatch, answer):
    seen = []

    class Opener:
        def open(self, request, timeout):
            seen.append(request)
            if isinstance(answer, Exception):
                raise answer
            return closing(io.BytesIO(answer))
    monkeypatch.setattr(dhan, "build_opener", lambda *_: Opener())
    return seen


def test_renewal_request_and_refusals(monkeypatch):
    seen = reply(monkeypatch, b'{"accessToken": "new", "expiryTime": "2026-12-10T09:00:00"}')
    assert dhan.renew_token("1", "old") == "new"
    assert seen[0].full_url == "https://api.dhan.co/v2/RenewToken" and seen[0].get_method() == "GET"
    assert dict(seen[0].header_items())["Access-token"] == "old"
    for answer, error in (
        (HTTPError("u", 401, "", Message(), io.BytesIO()), MarketDataAccessError),
        (HTTPError("u", 503, "", Message(), io.BytesIO()), MarketDataUnavailable),
        (URLError("old token"), MarketDataUnavailable), (b"<html>", MarketDataUnavailable),
        (b'{"status": "failed"}', MarketDataAccessError), (b'{"accessToken": "a b"}', MarketDataAccessError),
    ):
        reply(monkeypatch, answer)
        with pytest.raises(error) as caught:
            dhan.renew_token("1", "old")
        assert "old" not in str(caught.value)


def setup(symbol, *_):
    return PendingLimitOrder(symbol, "IT", DAY.isoformat(), 100, 94, 115, 100, 7, 3, 2, 2, True, 600, 30)


def tick(price, when):
    return TickReceived(TradeTick("INFY", when, price), when)


def loaded(when):
    candles = [DailyCandle("INFY", date(2026, 12, 8), 110, 112, 108, 110, 100_000)]
    return HistoryReady(date(2026, 12, 8), when, candles, {"INFY": HISTORY})


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "scan_entry", setup)
    with closing(LiveStore(tmp_path / "paper.sqlite3", CONFIG)) as store:
        bot = LivePaperRuntime(store, CONFIG, NseCalendar())
        bot.cycle(OPEN, [loaded(OPEN), tick(110, OPEN)])
        assert bot.state.orders
        yield bot


def test_operator_stop_cancels_orders_blocks_entries_and_keeps_exits(tmp_path, bot, capsys, monkeypatch):
    db = tmp_path / "paper.sqlite3"
    at = [OPEN + timedelta(seconds=n) for n in range(1, 9)]

    def command(name):
        monkeypatch.setattr("sys.argv", ["live", name, "--db", str(db)])
        assert cli.main() == 0

    command("halt")
    bot.cycle(at[0], [tick(99, at[0])])  # This price would have filled the order.
    assert not bot.state.orders and not bot.state.positions
    snapshot = read_telemetry(db, now=at[0])
    assert snapshot["recent_orders"][0]["status"] == "OPERATOR_STOP"
    assert snapshot["risk"]["is_operator_stopped"] and not snapshot["entry_enabled"]
    bot.state.evaluated.clear()
    bot.cycle(at[1], [tick(110, at[1])])
    assert not bot.state.orders
    command("resume")
    bot.cycle(at[2], [tick(110, at[2])])
    bot.cycle(at[3], [tick(99, at[3])])
    assert bot.state.positions
    command("halt")
    bot.cycle(at[4], [tick(93, at[4])])
    assert not bot.state.positions  # The stop loss still works.


def test_an_unreadable_stop_sign_counts_as_set(tmp_path, bot, monkeypatch):
    class Locked:
        def stat(self):
            raise PermissionError
    monkeypatch.setattr(bot.store, "_stop_file", Locked())
    assert bot.store.operator_stopped()
    assert stop_file(tmp_path / "paper.sqlite3").name == "paper.sqlite3.stop"


def test_backup_and_report_are_saved_once_after_the_close(tmp_path, bot, rig):
    at = [OPEN + timedelta(seconds=n) for n in (1, 2)]
    bot.cycle(at[0], [tick(99, at[0])])
    bot.cycle(at[1], [tick(93, at[1])])
    keep, folder = rig.supervisor._keep_record, tmp_path / "paper_records"
    keep(datetime(2026, 12, 9, 15, 34, tzinfo=IST))
    assert not folder.exists()  # Neither during the session, nor for the day before the first run.
    keep(EVENING)
    keep(EVENING)
    assert sorted(path.name for path in folder.iterdir()) == ["paper-20261209.md", "paper-20261209.sqlite3"]
    assert len(rig.said) == 1
    text = (folder / "paper-20261209.md").read_text(encoding="utf-8")
    assert "Trades closed: 1" in text and "INFY: ₹-" in text and "STOP_LOSS_HIT" in text
    # The copy opens as a normal account, with the same money.
    restored = tmp_path / "restored.sqlite3"
    restored.write_bytes((folder / "paper-20261209.sqlite3").read_bytes())
    with closing(LiveStore(restored, CONFIG)) as store:
        assert store.load().cash == bot.state.cash


def test_a_damaged_account_is_not_saved_over_a_good_backup(tmp_path, bot, rig, monkeypatch):
    folder = tmp_path / "paper_records"
    good = daybook.backup(tmp_path / "paper.sqlite3", folder, DAY).read_bytes()
    monkeypatch.setattr(daybook.LiveState, "model_validate_json", lambda _: (_ for _ in ()).throw(ValueError("damaged")))
    monkeypatch.setattr("alphacouncil.live.supervisor.read_telemetry",
                        lambda *_, **__: {"current_session": "2026-12-09", "daily_equity": []})
    rig.supervisor._keep_record(EVENING)
    rig.supervisor._keep_record(EVENING + timedelta(minutes=5))
    assert [condition.key for condition in rig.said] == ["backup"]
    assert (folder / "paper-20261209.sqlite3").read_bytes() == good


def test_old_backups_are_removed_but_other_files_stay(tmp_path, bot, monkeypatch):
    monkeypatch.setattr(daybook, "KEEP_BACKUPS", 2)
    folder = tmp_path / "paper_records"
    folder.mkdir()
    for name in ("paper-notes.sqlite3", "other-20261201.sqlite3", "paper-20261201.md"):
        (folder / name).touch()
    for day in (1, 2, 3):
        daybook.backup(tmp_path / "paper.sqlite3", folder, date(2026, 12, day))
    assert sorted(path.name for path in folder.iterdir()) == [
        "other-20261201.sqlite3", "paper-20261201.md", "paper-20261202.sqlite3", "paper-20261203.sqlite3", "paper-notes.sqlite3",
    ]


HEADER = "SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_SMST_SECURITY_ID,SEM_TRADING_SYMBOL,SEM_TICK_SIZE,SEM_SERIES"


def test_instrument_check_finds_wrong_renamed_and_restricted_stocks():
    rows = [HEADER, "BSE,E,1594,OTHER,5.0,A", "NSE,E,1594,INFY,10.0000,EQ", "NSE,E,7,NEWNAME,5.0,EQ", "NSE,E,8,SLOW,5.0,BE"]
    result = check_instruments(rows, {"INFY": 1594, "OLDNAME": 7, "SLOW": 8, "GONE": 9})
    assert result["price_steps_inr"] == {"INFY": 0.1}
    assert [line.split(":")[0] for line in result["problems"]] == ["GONE", "OLDNAME", "SLOW"]
    for broken in (["<html>"], [], [HEADER, "NSE,E,1594,INFY,,EQ"]):
        with pytest.raises(InstrumentListError):
            check_instruments(broken, {"INFY": 1594})


def account(sessions, profits, version="v", recording=None):
    days = [
        {"session": str(date(2026, 1, 1) + timedelta(days=n)), "equity": 100_000 + n, "low": 99_000 + n, "strategy_version": version}
        for n in range(sessions)
    ]
    return {
        "recording": recording, "strategy_version": "v", "daily_equity": days, "portfolio": {"starting_capital_inr": 100_000.0},
        "recent_trades": [{"net_pnl": pnl, "position": {"order": {"strategy_version": version}}} for pnl in profits],
    }


def gates(tmp_path, snapshot, drill=None):
    found = readiness.assess(snapshot, tmp_path, drill, NseCalendar(), EVENING)
    return {gate.name: gate.status for gate in found}


def test_readiness_needs_live_evidence_from_the_current_rules(tmp_path):
    good = account(60, [200] * 15 + [-100] * 15)
    (tmp_path / "paper-20260301.sqlite3").touch()
    drill = {"passed": True, "at": EVENING.isoformat()}
    passed = gates(tmp_path, good, drill)
    assert {name for name, status in passed.items() if status != "PASS"} == set(readiness.BY_HAND)
    assert readiness.describe(readiness.assess(good, tmp_path, drill, NseCalendar(), EVENING))["ready_for_real_money"] is False
    evidence = ("Live Dhan prices", "Length of the paper record", "Profit after charges", "Largest fall", "Backup of the last session")
    for weak in (None, account(60, [200] * 30, version="old"), account(60, [200] * 30, recording={"source": "x"})):
        status = gates(tmp_path, weak, drill)
        assert all(status[name] == "FAIL" for name in evidence)
    losing = gates(tmp_path, account(60, [100] * 15 + [-100] * 15), dict(drill, at=(EVENING - timedelta(days=31)).isoformat()))
    assert losing["Profit after charges"] == losing["Orders in Dhan's sandbox"] == "FAIL"
    assert gates(tmp_path, account(60, [500] * 29), drill)["Profit after charges"] == "FAIL"


def test_a_broken_drill_file_is_not_evidence(tmp_path):
    path = tmp_path / "drill.json"
    for text in ("", "[]", '{"passed": "yes"}', '{"passed": true, "at": "yesterday"}'):
        path.write_text(text)
        assert readiness.load_drill(path) is None
    path.write_text(json.dumps({"passed": "yes", "at": EVENING.isoformat()}))
    assert readiness.load_drill(path)["passed"] is False


def test_an_unusable_database_is_reported_as_worth_a_retry(tmp_path, monkeypatch):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"security_ids": {"INFY": 1594}}))
    monkeypatch.setenv("DHAN_CLIENT_ID", "1")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "t")
    monkeypatch.setattr(cli, "LiveStore", lambda *_: (_ for _ in ()).throw(sqlite3.OperationalError("disk")))
    monkeypatch.setattr("sys.argv", ["live", "run", "--config", str(config), "--db", str(tmp_path / "x")])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code == 1


def test_the_momentum_account_runs_beside_the_bot_and_cannot_stop_it(tmp_path):
    rig = Rig(tmp_path)
    momentum = []

    def spawn(arguments, environment):
        if arguments[0] != "momentum":
            return rig.spawn(arguments, environment)
        momentum.append((arguments, FakeProcess(environment)))
        return momentum[-1][1]

    supervisor = Supervisor(
        tmp_path / "c.json", tmp_path / "paper.sqlite3", tmp_path / "log", NseCalendar(), "1", "token",
        spawn=spawn, renew=rig.renew, report=lambda now, condition: rig.said.append(condition),
        momentum_db=tmp_path / "momentum.sqlite3",
    )
    supervisor.step(EVENING)
    supervisor.step(EVENING + timedelta(seconds=40))
    [(arguments, process)] = momentum
    assert arguments[arguments.index("--db") + 1].endswith("momentum.sqlite3")
    assert arguments[arguments.index("--main-db") + 1].endswith("paper.sqlite3")
    assert process.environment["DHAN_ACCESS_TOKEN"] == "token+"
    now = EVENING + timedelta(seconds=41)
    for _ in range(8):  # It fails far more often than the bot may.
        momentum[-1][1].code = 2
        supervisor.step(now)
        supervisor.momentum.next_start = None
        supervisor.bot.started = now  # The bot itself stays healthy.
        supervisor.step(now)
    assert len(momentum) == 9 and rig.bots[-1].code is None
    supervisor.step(now + timedelta(hours=13))  # A renewed token reaches both processes.
    supervisor.close()
    assert all(child.code is not None for _, child in momentum) and rig.bots[-1].code is not None
    assert not [c for c in rig.said if c.severity == "critical" and "momentum" in c.message]
