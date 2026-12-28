"""Say plainly what still separates this account from real money.

Each gate reads evidence from the paper account or from a saved test result. The limits below are this
project's own minimum, not a rule from Dhan, NSE or SEBI. Passing them does not switch anything on:
the program has no way to send a real order.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Literal

from alphacouncil.live.calendar import IST, NseCalendar

MIN_SESSIONS = 60
MIN_TRADES = 30
MIN_PROFIT_FACTOR = 1.2
MAX_DRAWDOWN_PCT = 10.0
DRILL_VALID = timedelta(days=30)

# No program can check these. They stay open until a person settles them.
BY_HAND = {
    "Fixed internet address": "Dhan accepts API orders only from a registered static IP.",
    "Charges": "Compare the paper charges with a real Dhan contract note.",
    "Rules for algo trading": "Ask Dhan which registration and algo ID apply, before anyone else uses it.",
    "Real order sending": "It is not built. Only Dhan's sandbox can receive orders from this program.",
}


@dataclass(frozen=True)
class Gate:
    name: str
    status: Literal["PASS", "FAIL", "BY_HAND"]
    detail: str


def _gate(name: str, ok: bool, detail: str) -> Gate:
    return Gate(name, "PASS" if ok else "FAIL", detail)


def _drawdown_pct(starting: float, days: list[dict]) -> float:
    """Largest fall from an earlier closing value to a later low."""
    peak, worst = starting, 0.0
    for day in days:
        worst = max(worst, (peak - day["low"]) / peak * 100)
        peak = max(peak, day["equity"])
    return worst


def assess(
    snapshot: dict | None, records: Path, drill: dict | None, calendar: NseCalendar, now: datetime,
) -> list[Gate]:
    gates = []
    live = snapshot is not None and snapshot["recording"] is None
    # Results from older rules, or from recorded prices, prove nothing about the rules that run now.
    version = snapshot["strategy_version"] if live else None
    days = [day for day in snapshot["daily_equity"] if day["strategy_version"] == version] if live else []
    trades = [
        trade for trade in snapshot["recent_trades"] if trade["position"]["order"]["strategy_version"] == version
    ] if live else []
    gates.append(_gate("Live Dhan prices", bool(days), (
        f"{len(days)} sessions recorded with the current rules, last {days[-1]['session']}" if days
        else "The engine has not recorded one session on live Dhan prices with the current rules"
    )))
    gates.append(_gate("Length of the paper record", len(days) >= MIN_SESSIONS and len(trades) >= MIN_TRADES,
                       f"{len(days)} of {MIN_SESSIONS} sessions, {len(trades)} of {MIN_TRADES} closed trades"))
    won = sum(trade["net_pnl"] for trade in trades if trade["net_pnl"] > 0)
    lost = -sum(trade["net_pnl"] for trade in trades if trade["net_pnl"] < 0)
    factor = won / lost if lost else None
    profitable = len(trades) >= MIN_TRADES and won > lost and (factor is None or factor >= MIN_PROFIT_FACTOR)
    gates.append(_gate("Profit after charges", profitable, (
        f"₹{won - lost:+,.2f} from {len(trades)} trades" + (f", profit factor {factor:.2f}" if factor is not None else "")
        + f". It needs {MIN_TRADES} trades and a profit factor of {MIN_PROFIT_FACTOR}"
    )))
    if days:
        fall = _drawdown_pct(snapshot["portfolio"]["starting_capital_inr"], days)
        gates.append(_gate("Largest fall", len(days) >= MIN_SESSIONS and fall <= MAX_DRAWDOWN_PCT,
                           f"{fall:.1f}% over {len(days)} sessions. The limit is {MAX_DRAWDOWN_PCT:.0f}% over {MIN_SESSIONS}"))
    else:
        gates.append(_gate("Largest fall", False, "No live record yet"))
    saved = bool(days) and any(records.glob(f"*-{days[-1]['session'].replace('-', '')}.sqlite3"))
    gates.append(_gate("Backup of the last session", saved, "Saved and checked" if saved else "No backup of a live session"))
    recent = drill is not None and drill["passed"] and timedelta(0) <= now - datetime.fromisoformat(drill["at"]) <= DRILL_VALID
    gates.append(_gate("Orders in Dhan's sandbox", recent, (
        f"Passed on {datetime.fromisoformat(drill['at']).astimezone(IST).date()}" if recent
        else "The sandbox drill has not passed in the last 30 days"
    )))
    left = (calendar.end - now.astimezone(IST).date()).days
    gates.append(_gate("Market calendar", left > 30, f"Covers trading days until {calendar.end}"))
    return gates + [Gate(name, "BY_HAND", detail) for name, detail in BY_HAND.items()]


def load_drill(path: Path) -> dict | None:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
        return {"passed": result["passed"] is True, "at": datetime.fromisoformat(result["at"]).astimezone(IST).isoformat()}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def describe(gates: list[Gate]) -> dict:
    return {
        "ready_for_real_money": False,  # Real order sending does not exist, whatever the gates say.
        "passed": sum(gate.status == "PASS" for gate in gates),
        "failed": sum(gate.status == "FAIL" for gate in gates),
        "by_hand": sum(gate.status == "BY_HAND" for gate in gates),
        "gates": [asdict(gate) for gate in gates],
    }
