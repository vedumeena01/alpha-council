"""How the engine decides and which prices it uses, for the dashboard. Limits come from the code that applies them."""

from functools import lru_cache
import json
from pathlib import Path

from alphacouncil.execution.entry_rules import MIN_ENTRY_SCORE, SECTOR_LOOKBACK, SECTOR_SUPPORT_BONUS
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.risk.kill_switch import IntradayKillSwitch
from alphacouncil.risk.pre_trade import PreTradeRiskEngine

_CACHE = Path(__file__).resolve().parent.parent / "data" / "real_cache"

SCORE = [
    {"name": "Freshness", "points": 3, "detail": "3 if the price has not come back to the zone, 1.5 after one return, 0 after two"},
    {"name": "Departure", "points": 2, "detail": "2 if the price left with two strong candles or a gap, otherwise 1"},
    {"name": "Base", "points": 2, "detail": "2 for up to three quiet candles, 1 for four or five, 0 for more"},
]


def _percent(value: float) -> str:
    return f"{value * 100:g}%"


@lru_cache(maxsize=1)
def _demo_prices() -> str:
    """Count the candles that come with the program, so the page cannot differ from the files."""
    stocks, rows, days = 0, 0, set()
    for file in _CACHE.glob("*_2y.json"):
        candles = [row for row in json.loads(file.read_text(encoding="utf-8")) if row["close"]]
        stocks, rows = stocks + 1, rows + len(candles)
        days.update(row["timestamp"] for row in candles)
    return f"{stocks} stocks, {rows:,} daily candles, {min(days)} to {max(days)}"


def read_method(dhan_used: bool = False) -> dict:
    risk, stop = PreTradeRiskEngine(), IntradayKillSwitch()
    exposure = LivePaperConfig.model_fields["max_exposure_pct"].default
    try:
        demo = _demo_prices()
    except (OSError, ValueError, KeyError, TypeError):
        demo = "The files could not be read"
    return {
        "idea": (
            "Fixed rules look for demand zones: a price area where a stock paused and then rose strongly. The engine places a "
            "limit order there and waits for the price to return. Nothing is trained, and the score is not a forecast."),
        "score": SCORE,
        "entry": (
            f"An order needs {MIN_ENTRY_SCORE:g} points. {SECTOR_SUPPORT_BONUS:g} extra points count when the other stocks of its "
            f"sector rose on average over {SECTOR_LOOKBACK} sessions."),
        "limits": [
            {"name": "Planned loss in one trade", "value": "1% of the account"},
            {"name": "Target", "value": "2.5 times the planned loss"},
            {"name": "One stock", "value": f"{_percent(risk.max_single_stock_pct)} of the account"},
            {"name": "One sector", "value": f"{_percent(risk.max_sector_pct)} of the account"},
            {"name": "Planned loss of all open trades", "value": f"{_percent(risk.max_total_open_risk_pct)} of the account"},
            {"name": "All holdings together", "value": f"{_percent(exposure)} of the account"},
            {"name": "No new orders for the day", "value": f"after a fall of {_percent(stop.intraday_halt_threshold)}"},
            {"name": "No new orders for the month", "value": f"after a fall of {_percent(stop.monthly_freeze_threshold)}"},
        ],
        "data": [
            {"name": "Recorded demo", "source": "Yahoo Finance", "used": True, "size": demo,
             "limit": "One candle a day. The path inside a day is assumed, always the unfavourable side first."},
            {"name": "Research on new rules", "source": "NSE daily files", "used": True, "size": "Prices since 2010",
             "limit": "Kept on the owner's computer, not part of this program."},
            {"name": "Daily candles and live trades", "source": "DhanHQ", "used": dhan_used,
             "size": "In use by this paper account" if dhan_used else "Not used yet",
             "limit": "The prices of the running account come from here. Orders stay virtual." if dhan_used
             else "The connection is built. This account has not received prices from Dhan."},
        ],
        "result": {
            "period": "464 sessions, 7 January 2025 to 20 November 2026",
            "start": 100_000, "end": 93_483, "trades": 60, "wins": 11, "hold_percent": 5.8,
        },
    }
