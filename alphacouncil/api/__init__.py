"""Read-only FastAPI integration package for Alpha Council V2 Dashboard."""

from alphacouncil.api.app import app, create_app
from alphacouncil.api.contracts import (
    RealMarketCandleContract,
    RealMarketRuntimeTelemetryContract,
    RealMarketTickContract,
    TelemetrySourceAdapter,
)

__all__ = [
    "app",
    "create_app",
    "TelemetrySourceAdapter",
    "RealMarketCandleContract",
    "RealMarketTickContract",
    "RealMarketRuntimeTelemetryContract",
]
