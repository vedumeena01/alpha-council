"""Check the configured stocks against Dhan's public instrument list. No account or token is used."""

from collections.abc import Iterable, Mapping
import csv
from http.client import HTTPException
from io import TextIOWrapper
from urllib.error import URLError
from urllib.request import Request, urlopen

URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
_FIELDS = {
    "SEM_EXM_EXCH_ID", "SEM_SEGMENT", "SEM_SMST_SECURITY_ID", "SEM_TRADING_SYMBOL", "SEM_TICK_SIZE", "SEM_SERIES",
}


class InstrumentListError(Exception):
    """The list could not be read, so nothing was proved about the config."""


def check_instruments(lines: Iterable[str], security_ids: Mapping[str, int]) -> dict:
    """Compare each configured stock with its row in the list. A wrong ID would trade another company."""
    reader = csv.DictReader(lines)
    if not _FIELDS <= set(reader.fieldnames or ()):
        raise InstrumentListError("Dhan's instrument list has an unknown layout")
    wanted = {str(security_id): symbol for symbol, security_id in security_ids.items()}
    ticks, problems = {}, []
    for row in reader:
        if row["SEM_EXM_EXCH_ID"] != "NSE" or row["SEM_SEGMENT"] != "E":
            continue
        symbol = wanted.pop(row["SEM_SMST_SECURITY_ID"], None)
        if symbol is None:
            continue
        if row["SEM_TRADING_SYMBOL"] != symbol:
            problems.append(f"{symbol}: this security ID now belongs to {row['SEM_TRADING_SYMBOL']}")
        elif row["SEM_SERIES"] != "EQ":
            problems.append(f"{symbol}: it trades in series {row['SEM_SERIES']}, not in the normal EQ series")
        else:
            try:
                ticks[symbol] = float(row["SEM_TICK_SIZE"]) / 100  # The list gives the price step in paise.
            except (TypeError, ValueError):
                raise InstrumentListError("Dhan's instrument list has an unreadable price step") from None
    problems += [f"{symbol}: its security ID is not in Dhan's NSE list" for symbol in wanted.values()]
    return {"checked": len(security_ids), "problems": sorted(problems), "price_steps_inr": ticks}


def fetch_and_check(security_ids: Mapping[str, int]) -> dict:
    try:
        with urlopen(Request(URL, headers={"Accept": "text/csv"}), timeout=30) as response:  # nosec B310
            return check_instruments(TextIOWrapper(response, encoding="utf-8", newline=""), security_ids)
    except (URLError, OSError, HTTPException, UnicodeError, csv.Error):
        raise InstrumentListError("Dhan's instrument list could not be downloaded") from None
