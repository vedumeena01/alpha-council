"""The monthly momentum rule, exactly as it was frozen before its final test.

Rank the 200 most traded NSE shares by their return over 252 sessions, leaving out the latest 21, divided by
their volatility. Hold the best 10. Sell a share when it leaves the best 20. No stop loss, no market filter.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from hashlib import sha256
from math import isfinite, log
from pathlib import Path

import numpy as np

from alphacouncil.data.provider import DailyCandle

PLACES = 10
KEEP = 20
UNIVERSE = 200
SKIP = 21
LOOKBACK = 252
TURNOVER_DAYS = 63
SESSIONS_NEEDED = SKIP + LOOKBACK + 1

# Opening price against the previous close on the day of a common split or bonus issue.
_SPLIT_RATIOS = (2 / 3, 3 / 5, 1 / 2, 2 / 5, 1 / 3, 1 / 4, 1 / 5, 1 / 6, 1 / 10, 1 / 20, 1 / 50, 1 / 100)


def split_multiplier(previous_close: float, opened: float) -> float | None:
    """How many shares one old share became, if the opening gap looks like a split or bonus issue.

    On 2010 to 2026 NSE data this found 310 of 321 real ones and mistook 7 real falls for one.
    """
    ratio = opened / previous_close
    if ratio > 0.72:
        return None
    nearest = min(_SPLIT_RATIOS, key=lambda known: abs(log(ratio / known)))
    return 1 / nearest if abs(log(ratio / nearest)) < 0.12 else None


def comparable(candles: Sequence[DailyCandle], raw: bool) -> list[DailyCandle]:
    """Put older candles on today's share basis. `raw` means that the vendor has not done it."""
    if not raw:
        return list(candles)
    result, factor, newer = [], 1.0, None
    for candle in reversed(candles):
        if newer is not None:
            factor *= split_multiplier(candle.close, newer.open) or 1.0
        newer = candle
        result.append(candle if factor == 1 else replace(
            candle, open=candle.open / factor, high=candle.high / factor, low=candle.low / factor,
            close=candle.close / factor, volume=candle.volume * factor,
        ))
    return result[::-1]


@dataclass(frozen=True)
class Ranked:
    security_id: int
    score: float
    gain: float  # Return over the ranking window.
    volatility: float  # Daily.


def turnover(candles: Sequence[DailyCandle], sessions: Sequence[date]) -> float:
    """Average rupees traded per session. A session without a trade counts as zero."""
    recent = set(sessions[-TURNOVER_DAYS:])
    return sum(c.close * c.volume for c in candles if c.session in recent) / TURNOVER_DAYS


def rank(history: Mapping[int, Sequence[DailyCandle]], sessions: Sequence[date], raw: bool) -> list[Ranked]:
    """Best shares first, from candles up to the last of `sessions`. Older candles are ignored."""
    sessions = list(sessions)[-SESSIONS_NEEDED:]
    if len(sessions) < SESSIONS_NEEDED:
        raise ValueError("The rule needs more market history")
    today = sessions[-1]
    traded_today = {
        key: turnover(candles, sessions) for key, candles in history.items()
        if any(c.session == today for c in candles[-3:])
    }
    universe = sorted(traded_today, key=lambda key: -traded_today[key])[:UNIVERSE]
    place = {session: index for index, session in enumerate(sessions)}
    result = []
    for key in universe:
        close = np.full(len(sessions), np.nan)
        for candle in comparable([c for c in history[key] if c.session in place], raw):
            close[place[candle.session]] = candle.close
        traded = ~np.isnan(close)
        if not traded[0]:  # Not listed long enough, or not traded on the first day of the window.
            first = [c for c in history[key] if c.session < sessions[0]]
            if not first:
                continue
            older = comparable([*first[-1:], *(c for c in history[key] if c.session in place)], raw)
            close[0] = older[0].close
        last_seen = np.maximum.accumulate(np.where(np.isnan(close), 0, np.arange(len(close))))
        filled = close[last_seen]
        moves = np.where(traded[1:], filled[1:] / filled[:-1] - 1, np.nan)[-LOOKBACK:]
        if traded[-LOOKBACK:].sum() < 0.95 * LOOKBACK:
            continue
        gain = float(filled[-1 - SKIP] / filled[0] - 1)
        volatility = float(np.nanstd(moves))
        if volatility > 0 and isfinite(gain):
            result.append(Ranked(key, gain / volatility, gain, volatility))
    return sorted(result, key=lambda item: -item.score)


def _rule_version() -> str:
    digest = sha256()
    for name in ("rule.py", "account.py", "../execution/friction.py"):
        digest.update((Path(__file__).parent / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


RULE_VERSION = _rule_version()
