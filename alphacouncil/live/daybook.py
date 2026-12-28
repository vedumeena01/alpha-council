"""Save a checked copy of the paper account and a short report after each session."""

from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime
import os
from pathlib import Path
import sqlite3

from alphacouncil.live.calendar import IST
from alphacouncil.live.ledger import LiveState
from alphacouncil.live.store import open_read_only

KEEP_BACKUPS = 30


def _check_account(copy: sqlite3.Connection) -> None:
    LiveState.model_validate_json(copy.execute("SELECT state FROM live_checkpoint WHERE id=1").fetchone()[0])


def backup(
    db: Path, folder: Path, day: date, check: Callable[[sqlite3.Connection], object] = _check_account,
) -> Path:
    """Copy the account while the bot runs, prove that the copy opens, then keep the newest copies."""
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f"{db.stem}-{day:%Y%m%d}.sqlite3"
    partial = final.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    with closing(open_read_only(db)) as source, closing(sqlite3.connect(partial)) as copy:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")  # One file, with no sidecars to lose.
        if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise sqlite3.DatabaseError("The backup is damaged")
        check(copy)
    os.replace(partial, final)
    for old in sorted(folder.glob(f"{db.stem}-{'[0-9]' * 8}.sqlite3"))[:-KEEP_BACKUPS]:
        old.unlink()
    return final


def _ist_day(timestamp: str) -> str:
    # Python 3.10 does not read the "Z" that Pydantic writes for UTC.
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone(IST).date().isoformat()


def day_report(snapshot: dict, day: date) -> str:
    """Describe one session in plain text, from account telemetry."""
    key = day.isoformat()
    values = snapshot["daily_equity"]
    today = next((row for row in values if row["session"] == key), None)
    lines = [f"# Paper account, {day:%d %B %Y}", "", "Orders are virtual. Prices come from Dhan.", ""]
    if today is None:
        lines += ["No account value was recorded. The bot had no usable prices in this session.", ""]
    else:
        before = next((row["equity"] for row in reversed(values) if row["session"] < key),
                      snapshot["portfolio"]["starting_capital_inr"])
        change = today["equity"] - before
        lines += [
            f"- Account value: ₹{today['equity']:,.2f} ({change:+,.2f} since the previous record)",
            f"- Lowest value seen: ₹{today['low']:,.2f}",
            f"- Cash: ₹{today['cash']:,.2f}. Shares held: ₹{today['exposure']:,.2f}",
        ]
        if today["estimated"]:
            lines.append("- This value is an estimate, because a held stock is paused.")
        lines.append("")
    closed = [trade for trade in snapshot["recent_trades"] if _ist_day(trade["exit_at"]) == key]
    lines += [f"## Trades closed: {len(closed)}", ""]
    lines += [
        f"- {trade['position']['order']['setup']['symbol']}: ₹{trade['net_pnl']:+,.2f} after charges ({trade['exit_reason']})"
        for trade in closed
    ]
    held = snapshot["positions"]
    lines += ["", f"## Holdings: {len(held)}", ""]
    lines += [
        f"- {symbol}: {row['shares']} at ₹{row['entry_price']:,.2f}, stop ₹{row['stop']:,.2f}"
        for symbol, row in sorted(held.items())
    ]
    waiting = snapshot["pending_orders"]
    lines += ["", f"## Orders waiting: {len(waiting)}", ""]
    lines += [f"- {symbol}: {row['shares']} at ₹{row['setup']['limit_price']:,.2f}" for symbol, row in sorted(waiting.items())]
    return "\n".join(lines).rstrip() + "\n"
