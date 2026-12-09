"""Read-only market data contract for paper-trading consumers."""

from collections.abc import Generator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import isfinite
from typing import Protocol


class MarketDataError(Exception):
    """A provider could not return usable data."""


class InvalidMarketData(MarketDataError):
    """The upstream response violates the market data contract."""


class MarketDataAccessError(MarketDataError):
    """Authentication or market data entitlement failed."""


class MarketDataUnavailable(MarketDataError):
    """A transport or upstream service failed."""


class StaleMarketData(MarketDataUnavailable):
    """At least one subscribed symbol stopped delivering fresh trades."""


class MarketDataRateLimited(MarketDataError):
    """The provider requires a cooldown before another request."""

    def __init__(self, retry_after: float):
        self.retry_after = retry_after
        super().__init__(f"Market data rate limited. Retry in {retry_after:.1f}s.")


def _valid_number(value: float, minimum: float) -> bool:
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool)
        and value >= minimum and isfinite(value)
    )


@dataclass(frozen=True)
class DailyCandle:
    """Completed OHLCV candle labeled by exchange-local session date."""

    symbol: str
    session: date
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        prices = (self.open, self.high, self.low, self.close)
        if not all(_valid_number(price, 0) and price > 0 for price in prices):
            raise InvalidMarketData("Candle prices must be finite and positive")
        if self.low > min(self.open, self.close) or self.high < max(self.open, self.close):
            raise InvalidMarketData("Candle OHLC values are inconsistent")
        if not _valid_number(self.volume, 0):
            raise InvalidMarketData("Candle volume must be finite and nonnegative")


@dataclass(frozen=True)
class TradeTick:
    """Last traded price and exchange trade time in UTC."""

    symbol: str
    timestamp: datetime
    price: float

    def __post_init__(self) -> None:
        if self.timestamp.utcoffset() != timedelta(0):
            raise InvalidMarketData("Trade timestamp must use UTC")
        if not _valid_number(self.price, 0) or self.price <= 0:
            raise InvalidMarketData("Trade price must be finite and positive")


class MarketDataProvider(Protocol):
    """Provider interface with daily history and a closeable real-time stream."""

    def history(self, symbol: str, start: date, end: date) -> list[DailyCandle]:
        """Return completed candles in strictly increasing order for [start, end)."""
        ...

    def stream(self, symbols: Sequence[str]) -> Generator[TradeTick, None, None]:
        """Yield fresh trades until closed or the provider reports a failure."""
        ...
