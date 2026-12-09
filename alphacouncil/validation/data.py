"""Acquire and verify official NSE UDiFF cash-equity archives."""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO, TextIOWrapper
import csv
import json
from math import isfinite
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from alphacouncil.data.provider import DailyCandle, InvalidMarketData
from alphacouncil.live.calendar import IST, NseCalendar

SOURCE_ROOT = "https://nsearchives.nseindia.com/content/cm/"
ARCHIVE_LIMIT = 4 * 1024 * 1024
CSV_LIMIT = 16 * 1024 * 1024
DATA_MODE = "NSE_UDIFF_OFFICIAL_UNADJUSTED"
FIXTURE_MODE = "FIXTURE_SOFTWARE_VERIFICATION_ONLY"
MANIFEST = "sources.json"
REQUIRED_COLUMNS = {
    "TradDt", "Sgmt", "Src", "FinInstrmTp", "TckrSymb", "SctySrs", "ISIN", "PrvsClsgPric",
    "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol",
}


class DataError(ValueError):
    """A source is missing, unverifiable or incompatible with the study."""


@dataclass(frozen=True)
class Source:
    session: str
    url: str
    sha256: str
    retrieved_utc: str


@dataclass(frozen=True)
class NseBar:
    candle: DailyCandle
    isin: str
    previous_close: float | None


@dataclass(frozen=True)
class Panel:
    symbols: tuple[str, ...]
    sessions: tuple[date, ...]
    bars: dict[date, dict[str, NseBar]]
    sources: tuple[Source, ...] = ()
    mode: str = FIXTURE_MODE

    @property
    def fingerprint(self) -> str:
        if self.sources:
            payload = [(source.session, source.sha256) for source in self.sources]
        else:
            payload = [
                (session.isoformat(), [asdict(bar) for _, bar in sorted(self.bars.get(session, {}).items())])
                for session in self.sessions
            ]
        return sha256(json.dumps((self.mode, self.symbols, payload), sort_keys=True, default=str).encode()).hexdigest()


def source_url(session: date) -> str:
    return SOURCE_ROOT + f"BhavCopy_NSE_CM_0_0_0_{session:%Y%m%d}_F_0000.csv.zip"


def study_sessions(calendar: NseCalendar, start: date, end: date) -> tuple[date, ...]:
    if not calendar.covers(start) or not calendar.covers(end) or start > end:
        raise DataError("The study range must lie entirely within the supplied NSE calendar")
    sessions = tuple(
        session for day in range((end - start).days + 1)
        if calendar.session(session := start + timedelta(days=day)) is not None
    )
    if not sessions:
        raise DataError("The study range contains no scheduled sessions")
    return sessions


def _sources(directory: Path) -> dict[str, Source]:
    path = directory / MANIFEST
    if not path.exists():
        return {}
    try:
        document = json.loads(path.read_bytes())
        if document["version"] != 1 or document["mode"] != DATA_MODE:
            raise ValueError("Unknown source manifest version")
        sources = {}
        for row in document["archives"]:
            source = Source(**row)
            session = date.fromisoformat(source.session)
            timestamp = datetime.fromisoformat(source.retrieved_utc.replace("Z", "+00:00"))
            if (source.session != session.isoformat() or source.url != source_url(session)
                    or len(source.sha256) != 64 or any(c not in "0123456789abcdef" for c in source.sha256)
                    or timestamp.utcoffset() != timedelta() or source.session in sources):
                raise ValueError("Invalid source record")
            sources[source.session] = source
        return sources
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise DataError(f"Invalid provenance manifest {path.name}") from exc


def _read_archive(directory: Path, source: Source) -> bytes:
    path = directory / f"{source.session}.zip"
    try:
        with path.open("rb") as file:
            contents = file.read(ARCHIVE_LIMIT + 1)
    except OSError as exc:
        raise DataError(f"Missing archive for {source.session}") from exc
    if len(contents) > ARCHIVE_LIMIT or sha256(contents).hexdigest() != source.sha256:
        raise DataError(f"Archive digest or size mismatch for {source.session}")
    return contents


def _parse_archive(blob: bytes, session: date, symbols: set[str]) -> dict[str, NseBar]:
    filename = source_url(session).rsplit("/", 1)[-1].removesuffix(".zip")
    rows = {}
    seen = set()
    try:
        with ZipFile(BytesIO(blob)) as zipped:
            members = zipped.infolist()
            if (len(members) != 1 or members[0].filename != filename or members[0].file_size > CSV_LIMIT):
                raise DataError(f"Unexpected archive member for {session}")
            with TextIOWrapper(zipped.open(members[0]), encoding="utf-8-sig", newline="") as text:
                csv_rows = csv.DictReader(text)
                if not REQUIRED_COLUMNS.issubset(csv_rows.fieldnames or []):
                    raise DataError(f"Missing NSE UDiFF columns for {session}")
                count = 0
                for row in csv_rows:
                    count += 1
                    if row["TradDt"] != session.isoformat() or row["Src"] != "NSE" or row["Sgmt"] != "CM":
                        raise DataError(f"Archive venue, segment or session mismatch for {session}")
                    symbol = row["TckrSymb"]
                    if symbol not in symbols or row["SctySrs"] != "EQ" or row["FinInstrmTp"] != "STK":
                        continue
                    if symbol in seen or len(row["ISIN"]) != 12 or not row["ISIN"].isalnum():
                        raise DataError(f"Duplicate or invalid identity for {symbol} on {session}")
                    seen.add(symbol)
                    volume = int(row["TtlTradgVol"])
                    # Zero traded volume provides no executable observation for the symbol.
                    if volume == 0:
                        continue
                    previous = float(row["PrvsClsgPric"] or "0")
                    if not isfinite(previous) or previous < 0:
                        raise DataError(f"Invalid previous close for {symbol} on {session}")
                    candle = DailyCandle(symbol, session, *(float(row[key]) for key in (
                        "OpnPric", "HghPric", "LwPric", "ClsPric",
                    )), volume)
                    rows[symbol] = NseBar(candle, row["ISIN"], previous or None)
                if count == 0:
                    raise DataError(f"Empty archive for {session}")
    except DataError:
        raise
    except (BadZipFile, TypeError, ValueError, UnicodeError, InvalidMarketData, csv.Error) as exc:
        raise DataError(f"Invalid NSE archive for {session}") from exc
    return rows


def fetch_archives(directory: Path, sessions: tuple[date, ...]) -> int:
    """Download scheduled complete sessions only. Preserve verified progress on retry."""
    if any(session >= datetime.now(IST).date() for session in sessions):
        raise DataError("Download requires completed historical session dates")
    directory.mkdir(parents=True, exist_ok=True)
    sources = _sources(directory)
    retrieved = 0
    for session in sessions:
        day = session.isoformat()
        if day in sources:
            _read_archive(directory, sources[day])
            continue
        url = source_url(session)
        try:
            with urlopen(Request(url, headers={"User-Agent": "AlphaCouncil-Research/1.0"}), timeout=20) as response:
                if response.geturl() != url:
                    raise DataError(f"Unexpected archive redirect for {session}")
                blob = response.read(ARCHIVE_LIMIT + 1)
        except HTTPError as exc:
            exc.close()
            raise DataError(f"NSE returned HTTP {exc.code} for scheduled session {session}; verify the exchange calendar or retry") from exc
        except (URLError, OSError) as exc:
            raise DataError(f"Could not access the NSE archive for {session}") from exc
        if len(blob) > ARCHIVE_LIMIT:
            raise DataError(f"Archive exceeds size limit for {session}")
        _parse_archive(blob, session, set())
        source = Source(day, url, sha256(blob).hexdigest(), datetime.now(timezone.utc).isoformat())
        (directory / f"{day}.zip").write_bytes(blob)
        sources[day] = source
        pending = directory / f"{MANIFEST}.tmp"
        pending.write_text(json.dumps({
            "version": 1, "mode": DATA_MODE, "archives": [asdict(sources[key]) for key in sorted(sources)],
        }, indent=2) + "\n", encoding="utf-8")
        pending.replace(directory / MANIFEST)
        retrieved += 1
        time.sleep(0.15)
    return retrieved


def load_panel(directory: Path, sessions: tuple[date, ...], symbols: tuple[str, ...]) -> Panel:
    if (not symbols or len(set(symbols)) != len(symbols)
            or any(not s or s != s.strip().upper() for s in symbols)):
        raise DataError("Specify unique uppercase NSE equity symbols")
    sources = _sources(directory)
    missing = [day.isoformat() for day in sessions if day.isoformat() not in sources]
    if missing:
        raise DataError(f"No verified NSE source for {len(missing)} scheduled sessions, beginning {missing[0]}")
    selected = set(symbols)
    panel = {}
    ordered_sources = tuple(sources[session.isoformat()] for session in sessions)
    for session, source in zip(sessions, ordered_sources):
        panel[session] = _parse_archive(_read_archive(directory, source), session, selected)
    absent = selected.difference(symbol for bars in panel.values() for symbol in bars)
    if absent:
        raise DataError(f"No NSE EQ trades for selected symbols: {', '.join(sorted(absent))}")
    return Panel(tuple(sorted(symbols)), sessions, panel, ordered_sources, DATA_MODE)
