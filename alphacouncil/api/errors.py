"""Shared API error types, source modes, and disconnected snapshot builder."""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import List, Literal, Optional

from alphacouncil.api.schemas import (
    BotActivityLogItem,
    ConnectionStatusResponse,
    DashboardSnapshotResponse,
    KillSwitchStatus,
    PortfolioOverviewResponse,
    RiskLimitsSummary,
    RiskPanelResponse,
    SafetyMetadata,
)

SourceMode = Literal["auto", "live", "sqlite", "mock"]


class CheckpointReadError(RuntimeError):
    """Raised when an existing SQLite database cannot be read cleanly."""

    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


class CheckpointValidationError(ValueError):
    """Raised when persisted schema, mode, bounds, or telemetry fields are invalid."""

    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


class RevisionMismatchError(RuntimeError):
    """Raised when chart request revision disagrees with current snapshot revision."""

    def __init__(self, expected: str, actual: str):
        super().__init__(
            f"Checkpoint revision mismatch: expected '{expected}', actual '{actual}'."
        )
        self.expected = expected
        self.actual = actual
        self.status_code = 409


def sqlite_has_table(db_path: Path, table_name: str, *, if_unreadable: bool = False) -> bool:
    """Inspects an existing SQLite database read-only to check whether a table exists."""
    if not db_path.exists() or not db_path.is_file():
        return False
    conn: Optional[sqlite3.Connection] = None
    try:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=1.0)
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return if_unreadable
    finally:
        if conn is not None:
            conn.close()


def build_disconnected_snapshot(
    sqlite_path: str,
    warnings: List[str],
    *,
    sqlite_exists: Optional[bool] = None,
    target_mode: Literal["replay", "live"] = "replay",
) -> DashboardSnapshotResponse:
    """Explicit disconnected state when no SQLite telemetry database is available."""
    now_iso = datetime.now(timezone.utc).isoformat()
    exists = sqlite_exists if sqlite_exists is not None else Path(sqlite_path).exists()
    is_live = target_mode == "live"
    safety = SafetyMetadata(
        execution_mode="DISCONNECTED",
        data_source="NONE",
        is_mock=False,
        is_synthetic_replay=False,
        is_simulation=True,
        mode_label="DISCONNECTED • PAPER TRADING ONLY",
        safety_notice=(
            "DISCONNECTED READ-ONLY SHELL • NO REAL-MARKET OR REPLAY DATABASE CONNECTED • "
            "REAL-MONEY EXECUTION PERMANENTLY DISABLED"
        ),
    )
    connection = ConnectionStatusResponse(
        connection_status="DISCONNECTED",
        sqlite_path=sqlite_path,
        sqlite_exists=exists,
        sqlite_read_only_mode=True,
        is_replay_mode=not is_live,
        checkpoint_activity="UNAVAILABLE",
        checkpoint_activity_inferred=False,
        activity_source="NONE",
        process_heartbeat_status="OFFLINE",
        market_data_freshness="FEED_UNAVAILABLE" if is_live else "UNAVAILABLE",
        market_data_error=warnings[0] if (is_live and warnings) else None,
        market_data_provider=(
            "DhanHQ V2 (Disconnected — Run alphacouncil.live or switch mode)"
            if is_live
            else "Not Connected (Run runtime or switch to Mock Preview)"
        ),
        broker_adapter_status=(
            "DISABLED (Real-Market Paper Runtime — Never Routes Live Orders)"
            if is_live
            else "DISABLED (Paper Replay Runtime — Never Routes Live Orders)"
        ),
        last_checked_utc=now_iso,
        warnings=warnings,
        safety=safety,
    )
    portfolio = PortfolioOverviewResponse(
        starting_capital_inr=None,
        realized_equity_inr=0.0,
        unrealized_pnl_inr=0.0,
        mark_to_market_equity_inr=0.0,
        peak_equity_inr=0.0,
        deployed_notional_inr=0.0,
        current_market_exposure_inr=0.0,
        available_cash_inr=0.0,
        reserved_cash_inr=0.0 if is_live else None,
        marks_fresh=False if is_live else None,
        cash_utilization_pct=0.0,
        gross_realized_pnl_inr=0.0,
        total_friction_inr=0.0,
        net_realized_pnl_inr=0.0,
        net_total_pnl_inr=None,
        return_on_starting_capital_pct=None,
        open_positions_count=0,
        pending_orders_count=0,
        closed_trades_count=0,
        winning_trades_count=0,
        losing_trades_count=0,
        win_rate_pct=0.0,
        profit_factor=None,
        average_realized_rrr=0.0,
        max_drawdown_pct=0.0,
        gap_down_events_count=0,
        total_gap_slippage_inr=0.0,
        equity_curve=[],
        safety=safety,
    )
    kill_switch = KillSwitchStatus(
        status_label="NOMINAL",
        is_session_halted=False,
        is_strategy_frozen=False,
        intraday_hwm=0.0,
        monthly_hwm=0.0,
        current_equity=0.0,
        intraday_drawdown_pct=0.0,
        monthly_drawdown_pct=0.0,
        halted_sessions=0,
        action_taken="DISCONNECTED: Waiting for SQLite database.",
        audit_log=[],
        safety=safety,
    )
    risk = RiskPanelResponse(
        kill_switch=kill_switch,
        limits=RiskLimitsSummary(),
        safety=safety,
    )
    logs = [
        BotActivityLogItem(
            id="RUNTIME-DISCONNECTED",
            session="N/A",
            timestamp_iso=now_iso,
            category="RUNTIME",
            severity="WARN",
            symbol=None,
            title="Live Paper Runtime Disconnected" if is_live else "SQLite Checkpoint Disconnected",
            message=warnings[0] if warnings else "No SQLite database available.",
            source="REAL_MARKET_PAPER_RUNTIME" if is_live else "REPLAY_ENGINE_DERIVED",
            is_mock=False,
        )
    ]
    return DashboardSnapshotResponse(
        safety=safety,
        connection=connection,
        portfolio=portfolio,
        active_positions=[],
        pending_orders=[],
        trade_history=[],
        signals=[],
        risk=risk,
        logs=logs,
        default_chart_symbol=None,
        charts_available=[],
    )
