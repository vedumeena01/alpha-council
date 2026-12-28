"""Keep the paper bot running unattended.

The supervisor starts the bot, its alerts and the separate momentum account, restarts a crashed or frozen bot, renews the Dhan token
outside market hours, and saves a backup and a report after each session. The token stays in memory.
"""

from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
from threading import Event

from alphacouncil.data.dhan import renew_token
from alphacouncil.data.provider import MarketDataAccessError, MarketDataError
from alphacouncil.live.alerts import Condition, announce
from alphacouncil.live.calendar import IST, MarketSession, NseCalendar
from alphacouncil.live.daybook import backup, day_report
from alphacouncil.live.telemetry import read_telemetry

START_GRACE = timedelta(seconds=90)  # Time for a new process to write its first heartbeat.
ALERTS_WAIT = timedelta(seconds=30)
STABLE = timedelta(minutes=10)
MAX_RAPID_FAILURES = 6
RENEW_AFTER = timedelta(hours=12)
RENEW_NOW = timedelta(hours=20)  # Do not wait for the close when the token is about to expire.
RETRY = timedelta(minutes=5)
CLOSE_DELAY = timedelta(minutes=5)
CONFIG_ERROR = 2


class SupervisorStopped(Exception):
    """The bot cannot run until the operator fixes something."""


@dataclass
class Child:
    name: str
    arguments: list[str]
    process: subprocess.Popen | None = None
    started: datetime | None = None
    failures: int = 0
    next_start: datetime | None = None


def spawn(arguments: list[str], environment: Mapping[str, str]) -> subprocess.Popen:
    # The child stops when this pipe closes, so it cannot outlive the supervisor.
    return subprocess.Popen(
        [sys.executable, "-m", "alphacouncil.live", *arguments, "--stop-on-eof"],
        stdin=subprocess.PIPE, env=dict(environment),
    )


def keep_awake(on: bool) -> None:
    """Ask Windows not to sleep while the bot runs. Closing a laptop lid can still suspend it."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


class Supervisor:
    def __init__(
        self, config: Path, db: Path, log: Path, calendar: NseCalendar, client_id: str, token: str, *,
        spawn: Callable[[list[str], Mapping[str, str]], subprocess.Popen] = spawn,
        renew: Callable[[str, str], str] = renew_token,
        report: Callable[[datetime, Condition], None] | None = None,
        momentum_db: Path | None = None,
    ):
        self.db = db
        self.calendar = calendar
        self.folder = db.resolve().parent / "paper_records"
        self._client_id, self._token = client_id, token
        self._spawn, self._renew = spawn, renew
        self._report = report or (lambda now, condition: announce(log, now, condition))
        account = ["--config", str(config), "--db", str(db)]
        self.bot = Child("bot", ["run", *account])
        self.alerts = Child("alerts", ["alerts", *account, "--log", str(log)])
        self.momentum = Child("momentum", [
            "momentum", "--config", str(config), "--db", str(momentum_db), "--main-db", str(db),
        ]) if momentum_db else None
        self.heartbeat: datetime | None = None
        self.renewed: datetime | None = None
        self.renew_retry: datetime | None = None
        self.can_renew = True
        self.record_retry: datetime | None = None

    def _say(self, now: datetime, key: str, message: str, severity: str = "warning") -> None:
        self._report(now, Condition(key, severity, message))

    def _environment(self, child: Child) -> dict[str, str]:
        environment = {k: v for k, v in os.environ.items() if k not in ("DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN")}
        if child is not self.alerts:  # Alerts never need the credentials.
            environment |= {"DHAN_CLIENT_ID": self._client_id, "DHAN_ACCESS_TOKEN": self._token}
        return environment

    def _stop(self, child: Child) -> None:
        process, child.process = child.process, None
        if process is None:
            return
        if process.poll() is None:
            try:
                process.stdin.close()
                process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait(timeout=10)

    def _failed(self, child: Child, now: datetime, reason: str) -> None:
        child.failures = 1 if now - child.started >= STABLE else child.failures + 1
        if child is self.bot and child.failures >= MAX_RAPID_FAILURES:
            message = f"The bot failed {child.failures} times in a row and was not started again. Last: {reason}"
            self._say(now, "supervisor", message, "critical")
            raise SupervisorStopped(message)
        wait = min(300, 5 * 2 ** (child.failures - 1))
        child.next_start = now + timedelta(seconds=wait)
        severity = "critical" if child is self.bot else "warning"
        self._say(now, f"restart:{child.name}", f"The {child.name} process {reason}. It restarts in {wait} seconds.", severity)

    def _frozen(self, now: datetime) -> bool:
        """A process can hang without exiting. Only its heartbeat shows that."""
        with suppress(Exception):  # One failed read proves nothing. Only a missing heartbeat does.
            self.heartbeat = datetime.fromisoformat(read_telemetry(self.db, now=now)["process_heartbeat_utc"])
        return now - max(self.heartbeat or self.bot.started, self.bot.started) > START_GRACE

    def _tend(self, child: Child, now: datetime) -> None:
        if child.process is None:
            if child.next_start is None or now >= child.next_start:
                child.process = self._spawn(child.arguments, self._environment(child))
                child.started = now
            return
        code = child.process.poll()
        if code is not None:
            child.process = None
            if child is self.bot and code == CONFIG_ERROR:
                message = "The bot refused its settings, credentials or database, so it was not restarted. See the message above."
                self._say(now, "supervisor", message, "critical")
                raise SupervisorStopped(message)
            self._failed(child, now, f"stopped with code {code}")
        elif child is self.bot and self._frozen(now):
            self._stop(child)
            self._failed(child, now, "stopped responding")

    def _renew_token(self, now: datetime) -> None:
        if not self.can_renew or (self.renew_retry is not None and now < self.renew_retry):
            return
        if self.renewed is not None:
            age = now - self.renewed
            if age < (RENEW_NOW if self.calendar.active(now) else RENEW_AFTER):
                return
        try:
            self._token = self._renew(self._client_id, self._token)
        except MarketDataAccessError as exc:
            self.can_renew = False
            self._say(now, "token", f"{exc}. Start again with a new token before this one reaches 24 hours.", "critical")
            return
        except MarketDataError as exc:
            if self.renew_retry is None:
                self._say(now, "token", f"{exc}. It will be tried again every 5 minutes.")
            self.renew_retry = now + RETRY
            return
        self.renewed, self.renew_retry = now, None
        for child in filter(None, (self.bot, self.momentum)):
            if child.process is not None:  # It still holds the old token.
                self._stop(child)
                child.next_start = None

    def _last_closed(self, now: datetime) -> MarketSession | None:
        day = now.astimezone(IST).date()
        session = self.calendar.session(day)
        if session is None or now < session.closes + CLOSE_DELAY:
            previous = self.calendar.previous_session(day)
            session = self.calendar.session(previous) if previous else None
        return session

    def _keep_record(self, now: datetime) -> None:
        session = self._last_closed(now)
        if session is None or not self.db.exists() or (self.record_retry is not None and now < self.record_retry):
            return
        name = f"{self.db.stem}-{session.day:%Y%m%d}"
        report = self.folder / f"{name}.md"
        if report.exists():
            return
        try:
            snapshot = read_telemetry(self.db, now=now)
            day = session.day.isoformat()
            if snapshot["current_session"] != day and all(row["session"] != day for row in snapshot["daily_equity"]):
                return  # The account did not run in that session, so there is nothing to record.
            backup(self.db, self.folder, session.day)
            partial = report.with_suffix(".md.partial")
            partial.write_text(day_report(snapshot, session.day), encoding="utf-8")
            os.replace(partial, report)
        except Exception as exc:  # A failed copy must never stop the bot.
            if self.record_retry is None:
                self._say(now, "backup", f"The backup or report for {session.day} failed ({type(exc).__name__}). It will be tried again.", "critical")
            self.record_retry = now + RETRY
            return
        self.record_retry = None
        self._say(now, f"record:{session.day}", f"Saved the backup and report for {session.day}.")

    def step(self, now: datetime) -> None:
        self._renew_token(now)
        self._tend(self.bot, now)
        started = self.bot.started
        # Alerts wait for the first heartbeat, or a normal start would raise a false alarm.
        if self.alerts.started or (self.heartbeat and self.heartbeat >= started) or now - started > ALERTS_WAIT:
            self._tend(self.alerts, now)
            if self.momentum is not None:
                self._tend(self.momentum, now)
        self._keep_record(now)

    def close(self) -> None:
        self._stop(self.bot)
        self._stop(self.alerts)
        if self.momentum is not None:
            self._stop(self.momentum)

    def run(self, stop: Event) -> None:
        keep_awake(True)
        try:
            while not stop.is_set():
                self.step(datetime.now(timezone.utc))
                stop.wait(2)
        finally:
            self.close()
            keep_awake(False)
