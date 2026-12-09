"""Adapt completed real daily candles to the existing paper strategy scan."""

from dataclasses import dataclass, replace
from datetime import date
from math import log
from statistics import fmean, stdev

from alphacouncil.alpha.sector_engine import STOCK_TO_SECTOR_LOOKUP
from alphacouncil.data.calendar import PointInTimeCalendar
from alphacouncil.data.provider import DailyCandle, InvalidMarketData
from alphacouncil.execution.paper_trader import ForwardPaperTestingEngine, PendingLimitOrder

WARMUP_BARS = 31


@dataclass(frozen=True)
class StrategyBar:
    open: float
    high: float
    low: float
    close: float
    atr14: float


@dataclass(frozen=True)
class StrategyHistory:
    bars: tuple[StrategyBar, ...]
    adv20: float
    daily_volatility: float


def prepare_history(candles: list[DailyCandle], symbol: str, last_session: date) -> StrategyHistory:
    if len(candles) < WARMUP_BARS or candles[-1].session != last_session:
        raise InvalidMarketData("Missing warmup or latest completed NSE session")
    if any(candle.symbol != symbol for candle in candles) or any(
        right.session <= left.session for left, right in zip(candles, candles[1:])
    ):
        raise InvalidMarketData("Mismatched or unordered strategy history")
    ranges = [candles[0].high - candles[0].low]
    bars = []
    for i, candle in enumerate(candles):
        if i:
            prior = candles[i - 1].close
            ranges.append(max(candle.high - candle.low, abs(candle.high - prior), abs(candle.low - prior)))
        atr = fmean(ranges[i - 13:i + 1]) if i >= 14 else candle.high - candle.low
        bars.append(StrategyBar(candle.open, candle.high, candle.low, candle.close, atr))
    adv20 = fmean(candle.volume for candle in candles[-20:])
    if adv20 <= 0:
        raise InvalidMarketData("No recent traded volume for strategy sizing")
    log_closes = [log(candle.close) for candle in candles[-21:]]
    returns = [current - prior for prior, current in zip(log_closes, log_closes[1:])]
    return StrategyHistory(tuple(bars), adv20, stdev(returns))


def scan_entry(symbol: str, history: StrategyHistory, equity: float, session: date) -> PendingLimitOrder | None:
    sector = STOCK_TO_SECTOR_LOOKUP.get(symbol)
    broad_sector = PointInTimeCalendar.get_sector(symbol) if sector is None else None
    if broad_sector == "GENERAL":
        return None
    # This path only calls the daily entry scan. The legacy engine's generated prices
    # and simulated corporate calendar never run here.
    engine = ForwardPaperTestingEngine(initial_equity=equity, universe=[symbol])
    engine._scan_and_place_pending_orders({symbol: history.bars}, len(history.bars) - 1, session.isoformat())
    setup = engine.pending_orders.get(symbol)
    if setup is None:
        return None
    normalized = {"BANKING": "BANK", "METALS": "METAL"}.get(broad_sector, broad_sector)
    return replace(
        setup, sector=sector.value if sector else f"NIFTY_{normalized}",
        limit_price=float(setup.limit_price), stop_loss=float(setup.stop_loss),
        target_price=float(setup.target_price), sector_support_active=bool(setup.sector_support_active),
    )
