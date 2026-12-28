"""Bonus issues and share splits, entered by the operator in the account config.

An action maps its ex-date to a share multiplier: 2 for a 1:1 bonus, 5 for a ₹10 to ₹2
split. A multiplier of 1 records that a large gap was checked and is a real price move.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from math import log

from alphacouncil.data.provider import DailyCandle

GAP_LIMIT = 0.15


def is_large_gap(before: float, after: float) -> bool:
    return abs(after / before - 1) > GAP_LIMIT


def adjust_candles(candles: list[DailyCandle], actions: Mapping[date, float]) -> list[DailyCandle]:
    """Put earlier candles on the post-action basis unless the vendor already did."""
    for ex_date, factor in sorted(actions.items()):
        index = next((i for i, candle in enumerate(candles) if candle.session >= ex_date), 0)
        if factor == 1 or index == 0:
            continue
        move = log(candles[index].open / candles[index - 1].close)
        if abs(move + log(factor)) < abs(move):
            candles = [
                replace(
                    candle, open=candle.open / factor, high=candle.high / factor, low=candle.low / factor,
                    close=candle.close / factor, volume=candle.volume * factor,
                ) for candle in candles[:index]
            ] + candles[index:]
    return candles


def unchecked_gap(candles: list[DailyCandle], actions: Mapping[date, float]) -> date | None:
    """Latest session that opened far from the prior close with no recorded review."""
    for before, after in zip(reversed(candles[:-1]), reversed(candles[1:])):
        reviewed = any(factor == 1 and before.session < day <= after.session for day, factor in actions.items())
        if is_large_gap(before.close, after.open) and not reviewed:
            return after.session
    return None
