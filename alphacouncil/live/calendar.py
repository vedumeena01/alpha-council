"""NSE cash-market schedule with explicit coverage and session overrides."""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Mapping

IST = timezone(timedelta(hours=5, minutes=30), "IST")
ONE_DAY = timedelta(days=1)
REGULAR = time(9, 15), time(15, 30)

# NSE/CMTR/71775 and its January election holiday amendment NSE/CMTR/72260.
HOLIDAYS_2026 = frozenset(date.fromisoformat(day) for day in (
    "2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31",
    "2026-04-03", "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26",
    "2026-09-14", "2026-10-02", "2026-10-20", "2026-11-10", "2026-11-24",
    "2026-12-25",
))

# Weekday closures from the 2027 list the exchanges published on 2026-12-22. Diwali Laxmi
# Pujan (October 29) stays closed until NSE announces the Muhurat session times.
HOLIDAYS_2027 = frozenset(date.fromisoformat(day) for day in (
    "2027-01-26", "2027-03-10", "2027-03-22", "2027-03-26", "2027-04-14",
    "2027-04-15", "2027-04-19", "2027-05-17", "2027-06-16", "2027-10-29",
))


@dataclass(frozen=True)
class MarketSession:
    day: date
    opens: datetime
    closes: datetime

    def contains(self, timestamp: datetime) -> bool:
        return self.opens <= timestamp < self.closes


@dataclass(frozen=True)
class NseCalendar:
    start: date = date(2026, 1, 1)
    end: date = date(2027, 12, 31)
    holidays: frozenset[date] = HOLIDAYS_2026 | HOLIDAYS_2027
    overrides: Mapping[date, tuple[time, time] | None] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.start > self.end or any(
            not self.covers(day) for day in (*self.holidays, *self.overrides)
        ):
            raise ValueError("Invalid NSE calendar coverage")
        if any(bounds is not None and (
            bounds[0].tzinfo is not None or bounds[1].tzinfo is not None or bounds[0] >= bounds[1]
        ) for bounds in self.overrides.values()):
            raise ValueError("Session overrides require increasing local IST times")

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end

    def session(self, day: date) -> MarketSession | None:
        if not self.covers(day):
            return None
        regular = REGULAR if day.weekday() < 5 and day not in self.holidays else None
        bounds = self.overrides.get(day, regular)
        if bounds is None:
            return None
        return MarketSession(day, datetime.combine(day, bounds[0], IST), datetime.combine(day, bounds[1], IST))

    def active(self, timestamp: datetime) -> MarketSession | None:
        session = self.session(timestamp.astimezone(IST).date())
        return session if session is not None and session.contains(timestamp) else None

    def previous_session(self, day: date) -> date | None:
        candidate = day - ONE_DAY
        while self.covers(candidate):
            if self.session(candidate) is not None:
                return candidate
            candidate -= ONE_DAY
        return None

    def elapsed_sessions(self, start: date, end: date) -> int | None:
        if start > end or not self.covers(start) or not self.covers(end):
            return None
        return sum(self.session(start + timedelta(days=offset)) is not None
                   for offset in range(1, (end - start).days + 1))
