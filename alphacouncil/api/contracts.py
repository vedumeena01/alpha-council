"""Telemetry adapter protocol and real-market paper runtime contract schemas.

Prepares the Alpha Council V2 read-only API for integration with real-market
paper runtimes (e.g., DhanHQ daily candles and UTC trade ticks) without
inventing live market values or introducing mock execution engines.
"""

from datetime import date, datetime, timezone
import math
from typing import Dict, List, Literal, Optional, Protocol, runtime_checkable

from pydantic import BaseModel, Field, field_validator

from alphacouncil.api.schemas import (
    DashboardSnapshotResponse,
    HealthResponse,
    SymbolChartResponse,
)


@runtime_checkable
class TelemetrySourceAdapter(Protocol):
    """Read-only telemetry source contract implemented by dashboard backends."""

    def get_dashboard(self, source: str = "auto") -> DashboardSnapshotResponse:
        """Return a complete read-only dashboard snapshot."""
        ...

    def get_health(self, source: str = "auto") -> HealthResponse:
        """Return service health and safety metadata."""
        ...

    def get_symbol_chart(
        self,
        symbol: str,
        source: str = "auto",
        revision: Optional[str] = None,
    ) -> Optional[SymbolChartResponse]:
        """Return candlestick chart and overlays pinned to checkpoint revision."""
        ...


class RealMarketCandleContract(BaseModel):
    """Contract matching completed real-exchange daily candles (ISO date session)."""

    symbol: str
    session: date
    open: float
    high: float
    low: float
    close: float
    volume: float

    @field_validator("open", "high", "low", "close")
    @classmethod
    def _positive_finite_price(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("Candle prices must be positive and finite")
        return value

    @field_validator("volume")
    @classmethod
    def _non_negative_finite_volume(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0.0:
            raise ValueError("Candle volume must be finite and non-negative")
        return value


class RealMarketTickContract(BaseModel):
    """Contract matching UTC real-market last-trade ticks."""

    symbol: str
    timestamp_utc: datetime
    price: float

    @field_validator("timestamp_utc")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
            raise ValueError("Trade tick timestamp must be timezone-aware UTC")
        return value

    @field_validator("price")
    @classmethod
    def _positive_finite_tick_price(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("Trade tick price must be positive and finite")
        return value


class RealMarketRuntimeTelemetryContract(BaseModel):
    """Contract for Codex's upcoming real-market paper runtime telemetry snapshots.

    Enforces read-only paper-trading guarantees and explicit live feed health
    without allowing fabricated market quotes.
    """

    contract_version: Literal[1] = 1
    execution_mode: Literal["REAL_MARKET_PAPER", "RECORDED_MARKET_REPLAY"] = "REAL_MARKET_PAPER"
    read_only: Literal[True] = True
    real_money_trading_enabled: Literal[False] = False
    is_simulation: Literal[True] = True
    checkpoint_revision: str
    runtime_instance_id: str
    process_heartbeat_utc: datetime
    process_heartbeat_status: Literal["ALIVE", "STALE", "OFFLINE", "COMPLETED"]
    market_data_provider: str
    feed_status: Literal[
        "LIVE_FEED_FRESH",
        "LIVE_FEED_STALE",
        "FEED_UNAVAILABLE",
        "ACCESS_ERROR",
        "RATE_LIMITED",
        "RECORDED_PRICES",
        "REPLAY_COMPLETED",
    ]
    feed_error: Optional[str] = None
    last_market_tick_utc: Optional[datetime] = None
    latest_ticks: Dict[str, RealMarketTickContract] = Field(default_factory=dict)
    candles_by_symbol: Dict[str, List[RealMarketCandleContract]] = Field(
        default_factory=dict
    )

    @field_validator("process_heartbeat_utc")
    @classmethod
    def _require_utc_heartbeat(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
            raise ValueError("process_heartbeat_utc must be timezone-aware UTC")
        return value

    @field_validator("checkpoint_revision", "runtime_instance_id", "market_data_provider")
    @classmethod
    def _non_empty_str(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Contract identifier fields must be non-empty")
        return value
