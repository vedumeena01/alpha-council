"""Entry rules shared by the paper engines and the dashboard signal table.

A demand zone gets a quality score out of 7 from `DemandSupplyEngine.calculate_trade_score`
(freshness 3, departure 2, base 2). Sector support adds 2 points for the entry decision
only. An entry needs 6.5, so a perfect zone passes alone, a weaker or once-tested zone
needs a rising sector, and a zone tested twice or broken is never traded.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean

import numpy as np

from alphacouncil.alpha.sector_engine import SectorName, trading_sector
from alphacouncil.alpha.zone_engine import DemandSupplyEngine, IdentifiedZone, TimeframeTier

MIN_ENTRY_SCORE = 6.5
SECTOR_SUPPORT_BONUS = 2.0
SECTOR_LOOKBACK = 5
MIN_SECTOR_PEERS = 2


@dataclass(frozen=True)
class ScoredZone:
    zone: IdentifiedZone
    freshness: float
    strength: float
    base: float
    score: float
    qualifies: bool


def sector_support(bars_by_symbol: Mapping[str, Sequence]) -> dict[str, bool | None]:
    """Whether each symbol's sector rose over the last five sessions.

    The sector move is the average move of the other tracked stocks in that sector.
    None means the sector is unknown or has fewer than two other tracked stocks.
    """
    moves = {
        symbol: bars[-1].close / bars[-SECTOR_LOOKBACK].open - 1
        for symbol, bars in bars_by_symbol.items() if len(bars) >= SECTOR_LOOKBACK
    }
    support: dict[str, bool | None] = {}
    for symbol in bars_by_symbol:
        sector = trading_sector(symbol)
        peers = [move for other, move in moves.items() if other != symbol and trading_sector(other) == sector]
        known = sector is not SectorName.UNCLASSIFIED and len(peers) >= MIN_SECTOR_PEERS
        support[symbol] = bool(fmean(peers) >= 0) if known else None
    return support


def _retests(zone: IdentifiedZone, lows: np.ndarray) -> int | None:
    """Separate returns to a demand zone since it formed, or None once price broke below it."""
    if zone.is_fresh:
        return 0
    later = lows[zone.first_leg_out_idx + 1:]
    if np.any(later < zone.distal_line):
        return None
    inside = later <= zone.proximal_line
    return max(1, int(np.sum(inside & ~np.r_[False, inside[:-1]])))


def score_demand_zones(bars: Sequence, supported: bool | None) -> list[ScoredZone]:
    """Unbroken demand zones below the latest close, nearest first."""
    lows = np.array([bar.low for bar in bars])
    zones = DemandSupplyEngine().scan_for_zones(
        opens=np.array([bar.open for bar in bars]),
        highs=np.array([bar.high for bar in bars]),
        lows=lows,
        closes=np.array([bar.close for bar in bars]),
        timeframe=TimeframeTier.DAILY,
        atr14=np.array([bar.atr14 for bar in bars]),
    )
    scored = []
    for zone in zones:
        if not zone.is_demand or zone.proximal_line >= bars[-1].close:
            continue
        retests = _retests(zone, lows)
        if retests is None:
            continue
        freshness, strength, base, score, _ = DemandSupplyEngine.calculate_trade_score(zone, test_count=retests)
        qualifies = score + (SECTOR_SUPPORT_BONUS if supported else 0.0) >= MIN_ENTRY_SCORE
        scored.append(ScoredZone(zone, freshness, strength, base, score, qualifies))
    return sorted(scored, key=lambda item: item.zone.proximal_line, reverse=True)
