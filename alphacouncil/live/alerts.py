"""Independent operator alerts for the read-only live paper account."""

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import threading
from typing import Literal
from urllib.request import HTTPRedirectHandler, Request, build_opener

from alphacouncil.live.calendar import IST, MarketSession, NseCalendar
from alphacouncil.live.telemetry import read_telemetry

FEED_GRACE = timedelta(minutes=2)
HISTORY_GRACE = timedelta(minutes=5)
REMINDER = timedelta(hours=1)
MAX_UNSENT = 200


@dataclass(frozen=True)
class Condition:
    key: str
    severity: Literal["critical", "warning"]
    message: str


def _stale_since(
    snapshot: dict, session: MarketSession | None, since: datetime | None, started: datetime | None = None,
) -> datetime | None:
    freshness = snapshot.get("market_data_freshness", snapshot.get("feed_status"))
    if not session or freshness == "LIVE_FEED_FRESH":
        return None
    tick = snapshot.get("last_market_tick_utc")
    if since is None:
        since = max(datetime.fromisoformat(tick) if tick else session.opens, started or session.opens)
    return max(session.opens, since)


def _history_missing(snapshot: dict, session: MarketSession, calendar: NseCalendar) -> bool:
    previous = calendar.previous_session(session.day)
    return (
        previous is None or snapshot.get("history_as_of_session") != previous.isoformat()
        or (snapshot.get("feed_error") or "").startswith("history:")
    )


def conditions(
    snapshot: dict | None, now: datetime, calendar: NseCalendar, *,
    stale_since: datetime | None = None, history_since: datetime | None = None,
    started: datetime | None = None,
) -> list[Condition]:
    active = []
    days = (calendar.end - now.astimezone(IST).date()).days
    if 0 <= days <= 30:
        active.append(Condition("calendar_end", "warning", f"NSE calendar ends on {calendar.end}."))
    if snapshot is None:
        active.append(Condition("telemetry", "critical", "Cannot read paper account telemetry."))
        return active

    session = calendar.active(now)
    heartbeat = snapshot.get("process_heartbeat_status")
    if heartbeat == "STALE" or (heartbeat == "OFFLINE" and session):
        active.append(Condition("heartbeat", "critical", f"Bot heartbeat is {heartbeat.lower()}."))
    error = snapshot.get("feed_error") or ""
    if error == "NSE_CALENDAR_OUT_OF_COVERAGE":
        active.append(Condition("calendar", "critical", "NSE calendar does not cover today."))
    status = snapshot.get("feed_status")
    if status == "ACCESS_ERROR" or error.endswith(": MarketDataAccessError"):
        active.append(Condition("access", "critical", "Feed credentials expired or rejected. Refresh them and restart the bot."))
    if status == "RATE_LIMITED" or error.endswith(": MarketDataRateLimited"):
        active.append(Condition("rate_limit", "warning", "Market data requests are rate limited."))
    if session:
        since = _stale_since(snapshot, session, stale_since, started)
        if since and now - since > FEED_GRACE:
            active.append(Condition("feed", "critical", "Market data is stale. Paper fills are paused."))
        if now - max(session.opens, history_since or session.opens) >= HISTORY_GRACE:
            if _history_missing(snapshot, session, calendar):
                active.append(Condition("history", "critical", "Completed session history is unavailable for entries."))

    risk = snapshot.get("risk", {})
    if risk.get("is_session_halted"):
        active.append(Condition("halt", "critical", "New entries are halted for this session."))
    if risk.get("is_strategy_frozen"):
        active.append(Condition("freeze", "critical", "Strategy is frozen for the month."))
    if risk.get("is_operator_stopped"):
        active.append(Condition("operator_stop", "warning", "The operator stopped new entries. Exits still run."))
    held = snapshot.get("positions", {})
    paused = snapshot.get("paused_symbols", {})
    for symbol, reason in paused.items():
        severity = "critical" if symbol in held else "warning"
        active.append(Condition(f"paused:{symbol}", severity, f"{symbol} paused: {reason}"))
    if session:
        for symbol in held.keys() & set(snapshot.get("stale_symbols", [])) - paused.keys():
            tick = snapshot.get("latest_ticks", {}).get(symbol)
            last = datetime.fromisoformat(tick["timestamp_utc"]) if tick else session.opens
            if now - max(session.opens, last, started or session.opens) > FEED_GRACE:
                message = f"No recent price for held {symbol}. Its stop cannot run and new entries are paused."
                active.append(Condition(f"quiet:{symbol}", "critical", message))
    return active


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _telegram(token: str, chat: str, line: str) -> bool:
    try:
        request = Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=json.dumps({"chat_id": chat, "text": line}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with build_opener(_NoRedirect()).open(request, timeout=5) as response:
            return json.load(response).get("ok") is True
    except Exception:
        return False


def _append(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8") as output:
        print(line, file=output)


def _line(now: datetime, event: str, condition: Condition) -> str:
    line = json.dumps({
        "timestamp": now.isoformat(), "event": event, "key": condition.key,
        "severity": condition.severity, "message": condition.message,
    })
    token = os.getenv("ALPHACOUNCIL_TELEGRAM_BOT_TOKEN")
    return line.replace(token, "[redacted]") if token else line


def announce(log_path: Path, now: datetime, condition: Condition) -> None:
    """Report one event at once, for a process that does not watch the account."""
    line = _line(now, "alert", condition)
    print(line, flush=True)
    with suppress(OSError):
        _append(log_path, line)
    token, chat = os.getenv("ALPHACOUNCIL_TELEGRAM_BOT_TOKEN"), os.getenv("ALPHACOUNCIL_TELEGRAM_CHAT_ID")
    if token and chat:
        _telegram(token, chat, line)


class AlertWatcher:
    def __init__(
        self, calendar: NseCalendar, sinks: list[Callable[[str], None]],
        telegram: Callable[[str], bool] | None = None,
    ):
        self.calendar = calendar
        self.sinks = sinks
        self.telegram = telegram
        self.pending: list[str] = []
        self.active: dict[str, tuple[Condition, datetime]] = {}
        self.trade_ids: set[int] | None = None
        self.stale_since: datetime | None = None
        self.history_since: datetime | None = None
        self.instance: str | None = None
        self.started: datetime | None = None  # When this run of the bot was first seen.

    def _send(self, now: datetime, event: str, condition: Condition) -> None:
        line = _line(now, event, condition)
        for sink in self.sinks:
            with suppress(Exception):
                sink(line)
        if self.telegram:
            self.pending.append(line)

    def poll(self, snapshot: dict | None, now: datetime) -> None:
        if snapshot is not None:
            session = self.calendar.active(now)
            instance = snapshot.get("runtime_instance_id")
            if self.started is None or instance != self.instance:
                self.instance, self.started = instance, now
            # A bot started during market hours needs time to connect and to load history.
            self.stale_since = _stale_since(snapshot, session, self.stale_since, self.started)
            missing = session is not None and _history_missing(snapshot, session, self.calendar)
            self.history_since = (self.history_since or now) if missing else None
            self._trades(snapshot, now)

        current = conditions(
            snapshot, now, self.calendar, stale_since=self.stale_since, history_since=self.history_since,
            started=self.started,
        )
        for condition in current:
            prior = self.active.get(condition.key)
            if prior is None:
                self._send(now, "alert", condition)
            elif condition.severity == "critical" and now - prior[1] >= REMINDER:
                self._send(now, "reminder", condition)
            else:
                continue
            self.active[condition.key] = condition, now
        for key in self.active.keys() - {item.key for item in current}:
            if snapshot is None and key != "calendar_end":
                continue  # A failed read cannot confirm recovery.
            symbol = key.removeprefix("quiet:")
            if symbol != key and snapshot and (
                snapshot.get("process_heartbeat_status") != "ALIVE"
                or symbol in snapshot.get("positions", {}).keys() & set(snapshot.get("stale_symbols", []))
                - snapshot.get("paused_symbols", {}).keys()
            ):
                continue  # Neither can a stopped bot, nor one that restarted without a new price.
            old, _ = self.active.pop(key)
            self._send(now, "recovery", Condition(key, old.severity, f"Cleared: {old.message}"))

        if self.telegram:
            # Stop at the first failure so an outage cannot hold up the checks.
            self.pending = self.pending[-MAX_UNSENT:]
            with suppress(Exception):
                while self.pending and self.telegram(self.pending[0]):
                    self.pending.pop(0)

    def _trades(self, snapshot: dict, now: datetime) -> None:
        ids = set()
        for trade in reversed(snapshot.get("recent_trades", [])):
            order = trade["position"]["order"]
            order_id = order["order_id"]
            ids.add(order_id)
            if self.trade_ids is None or order_id in self.trade_ids:
                continue
            symbol = order["setup"]["symbol"]
            message = f"{symbol} closed ({trade['exit_reason']}). Net P&L INR {trade['net_pnl']:.2f}."
            self._send(now, "trade", Condition(f"trade:{order_id}", "warning", message))
        if self.trade_ids is None:
            self.trade_ids = ids
        else:
            self.trade_ids.update(ids)


def watch(
    db: Path, calendar: NseCalendar, log_path: Path, stop: threading.Event, interval: float = 15.0,
) -> None:
    token = os.getenv("ALPHACOUNCIL_TELEGRAM_BOT_TOKEN")
    chat = os.getenv("ALPHACOUNCIL_TELEGRAM_CHAT_ID")
    watcher = AlertWatcher(
        calendar, [lambda line: _append(log_path, line), lambda line: print(line, flush=True)],
        (lambda line: _telegram(token, chat, line)) if token and chat else None,
    )
    while not stop.is_set():
        now = datetime.now(timezone.utc)
        try:
            snapshot = read_telemetry(db, now=now)
        except Exception:
            snapshot = None
        watcher.poll(snapshot, now)
        stop.wait(interval)
