"""Read-only FastAPI application exposing Alpha Council V2 dashboard endpoints."""

import os
from pathlib import Path
import sqlite3
from typing import List, Literal, Optional, Tuple

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from alphacouncil.api.contracts import TelemetrySourceAdapter
from alphacouncil.api.dhan_view import read_dhan, uses_dhan
from alphacouncil.api.method_view import read_method
from alphacouncil.api.reader import (
    CheckpointReadError,
    CheckpointValidationError,
    ReadOnlyCheckpointService,
    ReplayConfig,
    RevisionMismatchError,
    SourceMode,
)
from alphacouncil.api.schemas import (
    ActivePositionItem,
    BotActivityLogsResponse,
    ConnectionStatusResponse,
    HealthResponse,
    KillSwitchStatus,
    PendingOrderItem,
    PortfolioOverviewResponse,
    RiskPanelResponse,
    SymbolChartResponse,
    TradeHistoryResponse,
    TradingSignalItem,
    DashboardSnapshotResponse,
)
from alphacouncil.momentum.view import read_momentum

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


def create_app(
    db_path: Optional[str] = None,
    equity: Optional[float] = None,
    seed: Optional[int] = None,
    bars: Optional[int] = None,
    symbols: Optional[Tuple[str, ...]] = None,
    static_dir: Optional[Path] = None,
    telemetry_adapter: Optional[TelemetrySourceAdapter] = None,
    live_db_path: Optional[str] = None,
    momentum_db_path: Optional[str] = None,
    drills_path: Optional[str] = None,
    rehearsal_path: Optional[str] = None,
) -> FastAPI:
    """Builds the strictly read-only FastAPI app for Alpha Council V2."""
    env_cfg = ReplayConfig.from_env()
    config = ReplayConfig(
        db_path=db_path if db_path is not None else env_cfg.db_path,
        live_db_path=live_db_path if live_db_path is not None else env_cfg.live_db_path,
        equity=equity if equity is not None else env_cfg.equity,
        seed=seed if seed is not None else env_cfg.seed,
        bars=bars if bars is not None else env_cfg.bars,
        symbols=tuple(symbols) if symbols is not None else env_cfg.symbols,
    )
    service: TelemetrySourceAdapter = (
        telemetry_adapter
        if telemetry_adapter is not None
        else ReadOnlyCheckpointService(config)
    )

    application = FastAPI(
        title="Alpha Council V2 Read-Only Dashboard API",
        description=(
            "Strictly read-only telemetry endpoints inspecting PaperReplayRuntime "
            "SQLite checkpoints. Never executes or routes live broker orders."
        ),
        version="2.0.0",
    )

    cors_origins = [
        origin.strip()
        for origin in os.getenv(
            "ALPHACOUNCIL_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000",
        ).split(",")
        if origin.strip()
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_no_cache_headers(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/api/") or path == "/":
            response.headers["Cache-Control"] = (
                "no-store, no-cache, must-revalidate, max-age=0"
            )
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    @application.exception_handler(CheckpointReadError)
    async def handle_checkpoint_read_error(
        _request: Request, exc: CheckpointReadError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": str(exc),
                "error_type": "CHECKPOINT_UNAVAILABLE",
                "read_only": True,
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @application.exception_handler(CheckpointValidationError)
    async def handle_checkpoint_validation_error(
        _request: Request, exc: CheckpointValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": str(exc),
                "error_type": "CHECKPOINT_VALIDATION_ERROR",
                "read_only": True,
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @application.exception_handler(RevisionMismatchError)
    async def handle_revision_mismatch(
        _request: Request, exc: RevisionMismatchError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": str(exc),
                "error_type": "REVISION_MISMATCH",
                "expected_revision": exc.expected,
                "actual_revision": exc.actual,
                "read_only": True,
            },
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "X-Actual-Revision": exc.actual,
            },
        )

    @application.exception_handler(sqlite3.Error)
    async def handle_sqlite_error(
        _request: Request, exc: sqlite3.Error
    ) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "detail": f"SQLite read error: {exc}",
                "error_type": "SQLITE_ERROR",
                "read_only": True,
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "detail": f"Internal read-only telemetry error: {exc}",
                "error_type": "INTERNAL_ERROR",
                "read_only": True,
            },
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @application.get("/api/health", response_model=HealthResponse, tags=["System"])
    def get_health(source: SourceMode = Query(default="auto")) -> HealthResponse:
        return service.get_health(source=source)

    @application.get("/api/connection", response_model=ConnectionStatusResponse, tags=["System"])
    def get_connection(source: SourceMode = Query(default="auto")) -> ConnectionStatusResponse:
        return service.get_dashboard(source=source).connection

    @application.get("/api/dashboard", response_model=DashboardSnapshotResponse, tags=["Dashboard"])
    def get_dashboard(source: SourceMode = Query(default="auto")) -> DashboardSnapshotResponse:
        return service.get_dashboard(source=source)

    @application.get("/api/portfolio", response_model=PortfolioOverviewResponse, tags=["Portfolio"])
    def get_portfolio(source: SourceMode = Query(default="auto")) -> PortfolioOverviewResponse:
        return service.get_dashboard(source=source).portfolio

    @application.get("/api/positions", response_model=List[ActivePositionItem], tags=["Portfolio"])
    def get_positions(source: SourceMode = Query(default="auto")) -> List[ActivePositionItem]:
        return service.get_dashboard(source=source).active_positions

    @application.get("/api/orders", response_model=List[PendingOrderItem], tags=["Portfolio"])
    def get_orders(source: SourceMode = Query(default="auto")) -> List[PendingOrderItem]:
        return service.get_dashboard(source=source).pending_orders

    @application.get("/api/trades", response_model=TradeHistoryResponse, tags=["Portfolio"])
    def get_trades(
        source: SourceMode = Query(default="auto"),
        symbol: Optional[str] = Query(default=None),
        exit_reason: Optional[str] = Query(default=None),
        outcome: Optional[Literal["win", "loss"]] = Query(default=None),
    ) -> TradeHistoryResponse:
        snap = service.get_dashboard(source=source)
        all_trades = snap.trade_history
        filtered = all_trades
        if symbol:
            sym_up = symbol.strip().upper()
            filtered = [t for t in filtered if t.symbol.upper() == sym_up]
        if exit_reason:
            reason_up = exit_reason.strip().upper()
            filtered = [t for t in filtered if t.exit_reason.upper() == reason_up]
        if outcome == "win":
            filtered = [t for t in filtered if t.net_pnl_inr > 0]
        elif outcome == "loss":
            filtered = [t for t in filtered if t.net_pnl_inr <= 0]

        wins = [t for t in filtered if t.net_pnl_inr > 0]
        win_rate = round((len(wins) / len(filtered)) * 100.0, 2) if filtered else 0.0
        return TradeHistoryResponse(
            trades=filtered,
            total_count=len(all_trades),
            filtered_count=len(filtered),
            gross_pnl_inr=round(sum(t.gross_pnl_inr for t in filtered), 2),
            total_friction_inr=round(sum(t.total_friction_inr for t in filtered), 2),
            net_pnl_inr=round(sum(t.net_pnl_inr for t in filtered), 2),
            win_rate_pct=win_rate,
            safety=snap.safety,
        )

    @application.get("/api/signals", response_model=List[TradingSignalItem], tags=["Market"])
    def get_signals(source: SourceMode = Query(default="auto")) -> List[TradingSignalItem]:
        return service.get_dashboard(source=source).signals

    @application.get(
        "/api/charts/{symbol}", response_model=SymbolChartResponse, tags=["Market"]
    )
    def get_symbol_chart(
        symbol: str,
        source: SourceMode = Query(default="auto"),
        revision: Optional[str] = Query(default=None),
    ) -> SymbolChartResponse:
        chart = service.get_symbol_chart(symbol=symbol, source=source, revision=revision)
        if chart is None:
            raise HTTPException(
                status_code=404,
                detail=f"Chart telemetry unavailable for symbol '{symbol.upper()}'.",
            )
        return chart

    @application.get("/api/risk", response_model=RiskPanelResponse, tags=["Risk"])
    def get_risk(source: SourceMode = Query(default="auto")) -> RiskPanelResponse:
        return service.get_dashboard(source=source).risk

    @application.get("/api/kill-switch", response_model=KillSwitchStatus, tags=["Risk"])
    def get_kill_switch(source: SourceMode = Query(default="auto")) -> KillSwitchStatus:
        return service.get_dashboard(source=source).risk.kill_switch

    @application.get("/api/logs", response_model=BotActivityLogsResponse, tags=["Logs"])
    def get_logs(
        source: SourceMode = Query(default="auto"),
        category: Optional[str] = Query(default=None),
        severity: Optional[str] = Query(default=None),
    ) -> BotActivityLogsResponse:
        snap = service.get_dashboard(source=source)
        logs = snap.logs
        if category:
            cat_up = category.strip().upper()
            logs = [entry for entry in logs if entry.category.upper() == cat_up]
        if severity:
            sev_up = severity.strip().upper()
            logs = [entry for entry in logs if entry.severity.upper() == sev_up]
        return BotActivityLogsResponse(
            logs=logs,
            total_count=len(snap.logs),
            safety=snap.safety,
        )

    momentum_db = Path(momentum_db_path or os.getenv("ALPHACOUNCIL_MOMENTUM_DB_PATH", "momentum_paper.sqlite3"))

    @application.get("/api/momentum", tags=["Momentum"])
    def get_momentum() -> dict:
        """The separate virtual account with the monthly momentum rule."""
        return read_momentum(momentum_db)

    drills = Path(drills_path or os.getenv("ALPHACOUNCIL_DRILLS_PATH", "paper_records/safety_drills.json"))
    rehearsal = Path(rehearsal_path or os.getenv("ALPHACOUNCIL_REHEARSAL_PATH", "paper_records/rehearsal.json"))

    @application.get("/api/dhan", tags=["DhanHQ"])
    def get_dhan() -> dict:
        """The Dhan requests for the engine's orders, the state of each connection, and the last safety drills."""
        return read_dhan(Path(config.live_db_path), drills, rehearsal)

    @application.get("/api/method", tags=["Method"])
    def get_method() -> dict:
        """The rules of the main engine, its limits, its price sources and its result on past prices."""
        return read_method(uses_dhan(Path(config.live_db_path)))

    dist_root = static_dir if static_dir is not None else FRONTEND_DIST
    assets_dir = dist_root / "assets"
    index_html = dist_root / "index.html"
    if assets_dir.exists() and assets_dir.is_dir():
        application.mount(
            "/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets"
        )
    if index_html.exists() and index_html.is_file():

        @application.get("/", include_in_schema=False)
        def serve_spa_root() -> FileResponse:
            return FileResponse(index_html)

    return application


app = create_app()
