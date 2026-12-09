"""Read-only SQLite checkpoint reader and telemetry assembler for Alpha Council V2.

Never writes to the SQLite checkpoint database and never executes or routes orders.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Dict, List, Literal, Optional, Tuple

from alphacouncil.alpha.sector_engine import STOCK_TO_SECTOR_LOOKUP, SectorName
from alphacouncil.api.mock_data import (
    build_mock_chart,
    build_mock_dashboard,
    build_risk_panel,
    build_symbol_chart_payload,
    scan_signals_for_universe,
)
from alphacouncil.api.schemas import (
    ActivePositionItem,
    BotActivityLogItem,
    ConnectionStatusResponse,
    DashboardSnapshotResponse,
    EquityCurvePoint,
    HealthResponse,
    KillSwitchStatus,
    PendingOrderItem,
    PortfolioOverviewResponse,
    RiskAuditLogItem,
    RiskLimitsSummary,
    RiskPanelResponse,
    SafetyMetadata,
    SymbolChartResponse,
    TradeHistoryItem,
    TradingSignalItem,
)
from alphacouncil.data.feed import Bar, MarketDataFeed
from alphacouncil.paper_runtime import DEFAULT_SYMBOLS, SCHEMA_VERSION, _json

SourceMode = Literal["auto", "sqlite", "mock"]


@dataclass(frozen=True)
class ReplayConfig:
    """Configuration matching the PaperReplayRuntime database parameters."""

    db_path: str = "paper_replay.sqlite3"
    equity: float = 100_000.0
    seed: int = 42
    bars: int = 150
    symbols: Tuple[str, ...] = DEFAULT_SYMBOLS

    @classmethod
    def from_env(cls) -> "ReplayConfig":
        raw_symbols = os.getenv("ALPHACOUNCIL_REPLAY_SYMBOLS", "").strip()
        symbols = (
            tuple(s.strip().upper() for s in raw_symbols.split(",") if s.strip())
            if raw_symbols
            else DEFAULT_SYMBOLS
        )
        return cls(
            db_path=os.getenv("ALPHACOUNCIL_DB_PATH", "paper_replay.sqlite3"),
            equity=float(os.getenv("ALPHACOUNCIL_REPLAY_EQUITY", "100000.0")),
            seed=int(os.getenv("ALPHACOUNCIL_REPLAY_SEED", "42")),
            bars=int(os.getenv("ALPHACOUNCIL_REPLAY_BARS", "150")),
            symbols=symbols,
        )


@lru_cache(maxsize=8)
def _cached_universe_and_fingerprint(
    equity: float,
    seed: int,
    bars: int,
    symbols: Tuple[str, ...],
) -> Tuple[Tuple[str, ...], Dict[str, List[Bar]]]:
    """Recomputes deterministic MarketDataFeed series and candidate SHA-256 fingerprints.

    PaperReplayRuntime.__init__ defaults equity to 100_000.0 (float), whereas
    paper_runtime.py CLI argparse defaults --equity to 100_000 (int). Both serialize
    differently in JSON, so both valid numeric representations are checked.
    """
    feed = MarketDataFeed(seed=seed)
    data = feed.get_multi_symbol_universe(list(symbols), n_bars=bars)
    serialized_data = {s: [asdict(b) for b in data[s]] for s in symbols}

    equity_variants: List[float | int] = [float(equity)]
    if float(equity).is_integer():
        equity_variants.append(int(equity))

    fingerprints = tuple(
        hashlib.sha256(
            _json(
                {
                    "schema": SCHEMA_VERSION,
                    "equity": eq_val,
                    "seed": seed,
                    "bars": bars,
                    "symbols": symbols,
                    "data": serialized_data,
                }
            ).encode()
        ).hexdigest()
        for eq_val in equity_variants
    )
    return fingerprints, data


class CheckpointReadError(RuntimeError):
    """Raised when an existing SQLite checkpoint cannot be read cleanly."""

    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


def _read_sqlite_checkpoint(db_path: Path) -> Tuple[Optional[str], Optional[dict], List[str]]:
    """Opens SQLite in strict read-only URI mode and fetches checkpoint row id=1.

    Retries transient SQLite busy/lock contention during concurrent PaperReplayRuntime
    commits. Raises CheckpointReadError when the database file exists on disk but cannot
    be safely read, preventing silent fallback to mock preview data.
    """
    warnings: List[str] = []
    if not db_path.exists() or not db_path.is_file():
        return None, None, [f"SQLite checkpoint file not found at '{db_path}'."]

    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    retry_delays = (0.025, 0.05, 0.1, 0.2, 0.4)
    last_error: Optional[str] = None

    for attempt in range(len(retry_delays) + 1):
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=2.0)
            conn.execute("PRAGMA query_only = ON")
            row = conn.execute(
                "SELECT fingerprint, state FROM checkpoint WHERE id=1"
            ).fetchone()
            if row is None:
                last_error = "SQLite database exists but checkpoint row id=1 is missing."
                if attempt < len(retry_delays):
                    time.sleep(retry_delays[attempt])
                    continue
                raise CheckpointReadError(last_error)
            fingerprint_db = str(row[0])
            state = json.loads(row[1])
            if not isinstance(state, dict):
                raise CheckpointReadError("Corrupt checkpoint JSON payload: expected object.")
            return fingerprint_db, state, warnings
        except sqlite3.OperationalError as exc:
            last_error = f"Unable to read checkpoint table in read-only mode: {exc}"
            if attempt < len(retry_delays):
                time.sleep(retry_delays[attempt])
                continue
            raise CheckpointReadError(last_error) from exc
        except (ValueError, json.JSONDecodeError) as exc:
            last_error = f"Corrupt checkpoint JSON payload: {exc}"
            if attempt < len(retry_delays):
                time.sleep(retry_delays[attempt])
                continue
            raise CheckpointReadError(last_error) from exc
        finally:
            if conn is not None:
                conn.close()

    raise CheckpointReadError(last_error or "Unknown SQLite checkpoint read failure.")


def _disconnected_snapshot(config: ReplayConfig, warnings: List[str]) -> DashboardSnapshotResponse:
    now_iso = datetime.now(timezone.utc).isoformat()
    safety = SafetyMetadata(
        execution_mode="DISCONNECTED",
        data_source="NONE",
        is_mock=False,
        is_synthetic_replay=False,
        is_simulation=True,
        mode_label="DISCONNECTED • PAPER TRADING ONLY",
        safety_notice=(
            "NO SQLITE CHECKPOINT CONNECTED • READ-ONLY MODE • "
            "REAL-MONEY EXECUTION DISABLED"
        ),
    )
    connection = ConnectionStatusResponse(
        connection_status="DISCONNECTED",
        sqlite_path=config.db_path,
        sqlite_exists=Path(config.db_path).exists(),
        sqlite_read_only_mode=True,
        market_data_provider="Not Connected (Run paper_runtime.py or switch to Mock Preview)",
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
        action_taken="DISCONNECTED: Waiting for SQLite checkpoint database.",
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
            title="SQLite Checkpoint Disconnected",
            message=warnings[0] if warnings else "No checkpoint available.",
            source="REPLAY_ENGINE_DERIVED",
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


class ReadOnlyCheckpointService:
    """Provides strictly read-only inspection of PaperReplayRuntime SQLite checkpoints."""

    def __init__(self, config: ReplayConfig):
        self.config = config

    def get_dashboard(self, source: SourceMode = "auto") -> DashboardSnapshotResponse:
        if source == "mock":
            return build_mock_dashboard(self.config.db_path)

        db_path = Path(self.config.db_path)
        fingerprint_db, state, read_warnings = _read_sqlite_checkpoint(db_path)
        if state is None or fingerprint_db is None:
            if source == "auto":
                return build_mock_dashboard(self.config.db_path)
            return _disconnected_snapshot(self.config, read_warnings)

        return self._assemble_from_checkpoint(fingerprint_db, state, read_warnings)

    def get_health(self, source: SourceMode = "auto") -> HealthResponse:
        try:
            snap = self.get_dashboard(source=source)
            return HealthResponse(
                status=(
                    "ok"
                    if snap.connection.connection_status in ("CONNECTED", "MOCK_PREVIEW")
                    else "degraded"
                ),
                safety=snap.safety,
                sqlite_connected=snap.connection.sqlite_exists
                and snap.connection.connection_status != "DISCONNECTED",
                fingerprint_verified=snap.connection.fingerprint_verified,
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
            )
        except CheckpointReadError:
            safety = SafetyMetadata(
                execution_mode="DISCONNECTED",
                data_source="NONE",
                is_mock=False,
                is_synthetic_replay=False,
                is_simulation=True,
                mode_label="CHECKPOINT BUSY / UNREADABLE • PAPER TRADING ONLY",
            )
            return HealthResponse(
                status="degraded",
                safety=safety,
                sqlite_connected=False,
                fingerprint_verified=False,
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
            )

    def get_symbol_chart(
        self, symbol: str, source: SourceMode = "auto"
    ) -> Optional[SymbolChartResponse]:
        if source == "mock":
            return build_mock_chart(symbol, self.config.db_path)

        db_path = Path(self.config.db_path)
        fingerprint_db, state, _ = _read_sqlite_checkpoint(db_path)
        if state is None or fingerprint_db is None:
            if source == "auto":
                return build_mock_chart(symbol, self.config.db_path)
            return None

        snapshot = self._assemble_from_checkpoint(fingerprint_db, state, [])
        if not snapshot.connection.fingerprint_verified:
            return SymbolChartResponse(
                symbol=symbol.upper(),
                sector=STOCK_TO_SECTOR_LOOKUP.get(symbol.upper(), SectorName.NIFTY_AUTO.value),
                session=snapshot.connection.current_session,
                bars_count=0,
                replay_cursor_index=snapshot.connection.replay_cursor_index,
                replay_total_bars=snapshot.connection.replay_total_bars,
                fingerprint_verified=False,
                warnings=snapshot.connection.warnings,
                safety=snapshot.safety,
            )

        _, universe_data = _cached_universe_and_fingerprint(
            self.config.equity, self.config.seed, self.config.bars, self.config.symbols
        )
        sym = symbol.upper()
        if sym not in universe_data:
            return None

        return build_symbol_chart_payload(
            symbol=sym,
            bars=universe_data[sym],
            cursor_idx=int(state["next_index"]),
            total_bars=self.config.bars,
            fingerprint_verified=True,
            active_positions=snapshot.active_positions,
            pending_orders=snapshot.pending_orders,
            trades=snapshot.trade_history,
            safety=snapshot.safety,
            warnings=[],
        )

    def _assemble_from_checkpoint(
        self,
        fingerprint_db: str,
        state: dict,
        initial_warnings: List[str],
    ) -> DashboardSnapshotResponse:
        now_iso = datetime.now(timezone.utc).isoformat()
        warnings = list(initial_warnings)

        candidate_fps, universe_data = _cached_universe_and_fingerprint(
            self.config.equity, self.config.seed, self.config.bars, self.config.symbols
        )
        fingerprint_verified = fingerprint_db in candidate_fps
        expected_fp = fingerprint_db if fingerprint_verified else candidate_fps[0]

        next_index = int(state.get("next_index", 0))
        halted_sessions = int(state.get("halted_sessions", 0))
        realized_equity = float(state.get("current_equity", 0.0))
        peak_equity = float(state.get("peak_equity", realized_equity))
        schema_version = int(state.get("schema", SCHEMA_VERSION))
        raw_mode = str(state.get("mode", "SYNTHETIC_PAPER_REPLAY"))

        if not fingerprint_verified:
            warnings.append(
                "SQLite checkpoint fingerprint did not match configured replay settings "
                f"(equity={self.config.equity:,.0f}, seed={self.config.seed}, bars={self.config.bars}). "
                "Checkpoint state is displayed read-only; OHLCV candlesticks and zone scans require matching config."
            )

        current_session = "N/A"
        if fingerprint_verified and next_index > 0:
            first_sym = self.config.symbols[0]
            if next_index <= len(universe_data[first_sym]):
                current_session = universe_data[first_sym][next_index - 1].timestamp
        elif state.get("completed_trades"):
            current_session = str(state["completed_trades"][-1].get("exit_date", "N/A"))

        safety = SafetyMetadata(
            execution_mode="SYNTHETIC_PAPER_REPLAY",
            data_source="SQLITE_CHECKPOINT",
            is_mock=False,
            is_synthetic_replay=True,
            is_simulation=True,
            mode_label="PAPER TRADING • SYNTHETIC REPLAY",
            safety_notice=(
                f"CONNECTED READ-ONLY TO SQLITE CHECKPOINT ({raw_mode}) • "
                "REAL-MONEY EXECUTION PERMANENTLY DISABLED"
            ),
        )

        # Active positions
        active_positions: List[ActivePositionItem] = []
        for sym, pos in state.get("active_positions", {}).items():
            entry_px = float(pos["entry_price"])
            curr_sl = float(pos["current_stop_loss"])
            shares = int(pos["shares"])
            is_trailed = bool(pos.get("is_risk_free_trailed", False))
            entry_bar_idx = int(pos.get("entry_bar_index", 0))

            current_price: Optional[float] = None
            market_value: Optional[float] = None
            unrealized_pnl: Optional[float] = None
            unrealized_pct: Optional[float] = None
            holding_sessions: Optional[int] = None

            if fingerprint_verified and sym in universe_data and next_index > 0:
                current_price = float(universe_data[sym][next_index - 1].close)
                market_value = round(current_price * shares, 2)
                unrealized_pnl = round((current_price - entry_px) * shares, 2)
                unrealized_pct = (
                    round(((current_price - entry_px) / entry_px) * 100.0, 2)
                    if entry_px > 0
                    else 0.0
                )
                holding_sessions = max(0, (next_index - 1) - entry_bar_idx)

            open_risk_inr = (
                round(0.0025 * realized_equity, 2)
                if is_trailed
                else round(shares * max(0.0, entry_px - curr_sl), 2)
            )
            active_positions.append(
                ActivePositionItem(
                    trade_id=str(pos["trade_id"]),
                    symbol=sym,
                    sector=str(pos["sector"]),
                    entry_date=str(pos["entry_date"]),
                    entry_price=entry_px,
                    current_price=current_price,
                    current_stop_loss=curr_sl,
                    initial_stop_loss=float(pos["initial_stop_loss"]),
                    target_price=float(pos["target_price"]),
                    shares=shares,
                    entry_notional_inr=round(entry_px * shares, 2),
                    market_value_inr=market_value,
                    unrealized_pnl_inr=unrealized_pnl,
                    unrealized_pnl_pct=unrealized_pct,
                    allocated_risk_inr=float(pos["allocated_risk_inr"]),
                    current_open_risk_inr=open_risk_inr,
                    trade_score=float(pos["trade_score"]),
                    freshness_score=float(pos["freshness_score"]),
                    strength_score=float(pos["strength_score"]),
                    base_score=float(pos["base_score"]),
                    sector_support_active=bool(pos["sector_support_active"]),
                    entry_bar_index=entry_bar_idx,
                    holding_sessions=holding_sessions,
                    is_risk_free_trailed=is_trailed,
                    is_mock=False,
                    is_simulation=True,
                )
            )

        # Pending orders
        pending_orders: List[PendingOrderItem] = []
        for sym, order in state.get("pending_orders", {}).items():
            limit_px = float(order["limit_price"])
            sl_px = float(order["stop_loss"])
            tgt_px = float(order["target_price"])
            shares = int(order["shares"])
            placed_idx = int(order["placed_bar_idx"])
            expiry_bars = int(order.get("expiry_bars", 15))
            risk_per_share = abs(limit_px - sl_px)
            planned_rrr = round(abs(tgt_px - limit_px) / risk_per_share, 2) if risk_per_share > 0 else 0.0

            current_price = None
            dist_pct = None
            sessions_remaining = None
            if fingerprint_verified and sym in universe_data and next_index > 0:
                current_price = float(universe_data[sym][next_index - 1].close)
                if current_price > 0:
                    dist_pct = round(((current_price - limit_px) / current_price) * 100.0, 2)
                sessions_remaining = max(0, expiry_bars - ((next_index - 1) - placed_idx))

            pending_orders.append(
                PendingOrderItem(
                    symbol=sym,
                    sector=str(order["sector"]),
                    placed_date=str(order["placed_date"]),
                    limit_price=limit_px,
                    current_price=current_price,
                    distance_to_limit_pct=dist_pct,
                    stop_loss=sl_px,
                    target_price=tgt_px,
                    planned_rrr=planned_rrr,
                    shares=shares,
                    order_notional_inr=round(limit_px * shares, 2),
                    trade_score=float(order["trade_score"]),
                    freshness_score=float(order["freshness_score"]),
                    strength_score=float(order["strength_score"]),
                    base_score=float(order["base_score"]),
                    sector_support_active=bool(order["sector_support_active"]),
                    allocated_risk_inr=float(order["allocated_risk_inr"]),
                    placed_bar_idx=placed_idx,
                    expiry_bars=expiry_bars,
                    sessions_remaining=sessions_remaining,
                    is_mock=False,
                    is_simulation=True,
                )
            )

        # Completed trades
        raw_trades = state.get("completed_trades", [])
        trades = [
            TradeHistoryItem(
                **{k: v for k, v in t.items() if k in TradeHistoryItem.model_fields},
                is_mock=False,
            )
            for t in raw_trades
        ]

        gross_realized = round(sum(t.gross_pnl_inr for t in trades), 2)
        total_friction = round(sum(t.total_friction_inr for t in trades), 2)
        net_realized = round(sum(t.net_pnl_inr for t in trades), 2)
        wins = [t for t in trades if t.net_pnl_inr > 0]
        losses = [t for t in trades if t.net_pnl_inr <= 0]
        win_rate = round((len(wins) / len(trades)) * 100.0, 2) if trades else 0.0
        gross_wins = sum(t.gross_pnl_inr for t in wins)
        gross_losses = abs(sum(t.gross_pnl_inr for t in losses))
        profit_factor = round(gross_wins / gross_losses, 2) if gross_losses > 0 else (None if not wins else 999.0)
        avg_rrr = (
            round(sum(t.realized_rrr for t in trades) / len(trades), 2) if trades else 0.0
        )
        gap_events = [t for t in trades if t.exit_reason == "GAP_DOWN_STOP_SLIP"]
        total_gap_slip = round(sum(t.gap_slippage_inr for t in gap_events), 2)

        starting_capital = self.config.equity if fingerprint_verified else None
        base_curve_equity = starting_capital if starting_capital is not None else round(realized_equity - net_realized, 2)
        equity_curve: List[EquityCurvePoint] = [
            EquityCurvePoint(
                step_index=0,
                session="SIM-D030",
                trade_id="SESSION-START",
                equity_inr=round(base_curve_equity, 2),
                net_pnl_inr=0.0,
                drawdown_pct=0.0,
            )
        ]
        running_eq = base_curve_equity
        running_peak = base_curve_equity
        max_dd_pct = 0.0
        for idx, t in enumerate(trades, start=1):
            running_eq = round(running_eq + t.net_pnl_inr, 2)
            running_peak = max(running_peak, running_eq)
            dd = (
                round(((running_peak - running_eq) / running_peak) * 100.0, 2)
                if running_peak > 0
                else 0.0
            )
            max_dd_pct = max(max_dd_pct, dd)
            equity_curve.append(
                EquityCurvePoint(
                    step_index=idx,
                    session=t.exit_date,
                    trade_id=t.trade_id,
                    equity_inr=running_eq,
                    net_pnl_inr=t.net_pnl_inr,
                    drawdown_pct=dd,
                )
            )

        unrealized_total = round(sum(p.unrealized_pnl_inr or 0.0 for p in active_positions), 2)
        deployed_notional = round(sum(p.entry_notional_inr for p in active_positions), 2)
        market_exposure = round(
            sum(
                p.market_value_inr if p.market_value_inr is not None else p.entry_notional_inr
                for p in active_positions
            ),
            2,
        )
        mtm_equity = round(realized_equity + unrealized_total, 2)
        available_cash = round(max(0.0, realized_equity - deployed_notional), 2)
        cash_util = (
            round((deployed_notional / realized_equity) * 100.0, 2)
            if realized_equity > 0
            else 0.0
        )
        net_total_pnl = (
            round(mtm_equity - starting_capital, 2) if starting_capital is not None else None
        )
        return_pct = (
            round(((mtm_equity - starting_capital) / starting_capital) * 100.0, 2)
            if starting_capital is not None and starting_capital > 0
            else None
        )

        portfolio = PortfolioOverviewResponse(
            starting_capital_inr=starting_capital,
            realized_equity_inr=round(realized_equity, 2),
            unrealized_pnl_inr=unrealized_total,
            mark_to_market_equity_inr=mtm_equity,
            peak_equity_inr=round(peak_equity, 2),
            deployed_notional_inr=deployed_notional,
            current_market_exposure_inr=market_exposure,
            available_cash_inr=available_cash,
            cash_utilization_pct=cash_util,
            gross_realized_pnl_inr=gross_realized,
            total_friction_inr=total_friction,
            net_realized_pnl_inr=net_realized,
            net_total_pnl_inr=net_total_pnl,
            return_on_starting_capital_pct=return_pct,
            open_positions_count=len(active_positions),
            pending_orders_count=len(pending_orders),
            closed_trades_count=len(trades),
            winning_trades_count=len(wins),
            losing_trades_count=len(losses),
            win_rate_pct=win_rate,
            profit_factor=profit_factor,
            average_realized_rrr=avg_rrr,
            max_drawdown_pct=max_dd_pct,
            gap_down_events_count=len(gap_events),
            total_gap_slippage_inr=total_gap_slip,
            equity_curve=equity_curve,
            safety=safety,
        )

        # Kill switch
        risk_state = state.get("risk", {})
        intra_hwm = float(risk_state.get("intraday_hwm", realized_equity))
        month_hwm = float(risk_state.get("monthly_hwm", realized_equity))
        is_halted = bool(risk_state.get("is_session_halted", False))
        is_frozen = bool(risk_state.get("is_strategy_frozen", False))
        dd_intra = (
            round(max(0.0, (intra_hwm - realized_equity) / (intra_hwm + 1e-8)) * 100.0, 2)
            if intra_hwm > 0
            else 0.0
        )
        dd_month = (
            round(max(0.0, (month_hwm - realized_equity) / (month_hwm + 1e-8)) * 100.0, 2)
            if month_hwm > 0
            else 0.0
        )
        if is_frozen:
            ks_label = "STRATEGY_FROZEN"
            ks_action = (
                "STRATEGY_FROZEN: Monthly drawdown >= 6.0%. "
                "Trading halted pending risk committee audit."
            )
        elif is_halted:
            ks_label = "SESSION_HALTED"
            ks_action = (
                "SESSION_HALTED: Intraday peak-HWM drawdown >= 2.0%. "
                "Pending entries canceled for current session."
            )
        else:
            ks_label = "NOMINAL"
            ks_action = "NOMINAL: Drawdown within normal 2.0% intraday / 6.0% monthly bounds."

        audit_log = [RiskAuditLogItem(**a) for a in risk_state.get("audit_log", [])]
        kill_switch = KillSwitchStatus(
            status_label=ks_label,
            is_session_halted=is_halted,
            is_strategy_frozen=is_frozen,
            intraday_hwm=round(intra_hwm, 2),
            monthly_hwm=round(month_hwm, 2),
            current_equity=round(realized_equity, 2),
            intraday_drawdown_pct=dd_intra,
            monthly_drawdown_pct=dd_month,
            halted_sessions=halted_sessions,
            action_taken=ks_action,
            audit_log=list(reversed(audit_log)),
            safety=safety,
        )

        signals: List[TradingSignalItem] = []
        if fingerprint_verified and next_index >= 20:
            signals = scan_signals_for_universe(
                universe_data=universe_data,
                cursor_idx=next_index,
                active_symbols={p.symbol for p in active_positions},
                pending_symbols={o.symbol for o in pending_orders},
                is_mock=False,
            )

        risk_panel = build_risk_panel(
            universe_data=universe_data if fingerprint_verified else {},
            cursor_idx=next_index if fingerprint_verified else 0,
            realized_equity=realized_equity,
            active_positions=active_positions,
            kill_switch=kill_switch,
            safety=safety,
        )

        logs = self._build_activity_logs(
            current_session=current_session,
            now_iso=now_iso,
            next_index=next_index,
            total_bars=self.config.bars,
            halted_sessions=halted_sessions,
            kill_switch=kill_switch,
            audit_log=audit_log,
            trades=trades,
            active_positions=active_positions,
            pending_orders=pending_orders,
        )

        symbols_list = list(self.config.symbols) if fingerprint_verified else sorted(
            {p.symbol for p in active_positions}
            | {o.symbol for o in pending_orders}
            | {t.symbol for t in trades}
        )
        connection = ConnectionStatusResponse(
            connection_status=(
                "CONNECTED" if fingerprint_verified else "DEGRADED_CONFIG_MISMATCH"
            ),
            sqlite_path=self.config.db_path,
            sqlite_exists=True,
            sqlite_read_only_mode=True,
            schema_version=schema_version,
            fingerprint_db=fingerprint_db,
            fingerprint_expected=expected_fp,
            fingerprint_verified=fingerprint_verified,
            replay_cursor_index=next_index,
            replay_total_bars=self.config.bars if fingerprint_verified else next_index,
            replay_warmup_bars=30,
            current_session=current_session,
            halted_sessions=halted_sessions,
            symbols=symbols_list,
            market_data_provider=(
                "MarketDataFeed (Zero-Drift Martingale Jump-Diffusion — Verified via SHA-256 Fingerprint)"
                if fingerprint_verified
                else "Checkpoint State Only (Fingerprint mismatch — check replay config)"
            ),
            broker_adapter_status="DISABLED (Paper Replay Runtime — Never Routes Live Orders)",
            last_checked_utc=now_iso,
            warnings=warnings,
            safety=safety,
        )

        default_sym = (
            active_positions[0].symbol
            if active_positions
            else (
                pending_orders[0].symbol
                if pending_orders
                else (symbols_list[0] if symbols_list else None)
            )
        )

        return DashboardSnapshotResponse(
            safety=safety,
            connection=connection,
            portfolio=portfolio,
            active_positions=active_positions,
            pending_orders=pending_orders,
            trade_history=list(reversed(trades)),
            signals=signals,
            risk=risk_panel,
            logs=logs,
            default_chart_symbol=default_sym,
            charts_available=list(self.config.symbols) if fingerprint_verified else [],
        )

    @staticmethod
    def _build_activity_logs(
        current_session: str,
        now_iso: str,
        next_index: int,
        total_bars: int,
        halted_sessions: int,
        kill_switch: KillSwitchStatus,
        audit_log: List[RiskAuditLogItem],
        trades: List[TradeHistoryItem],
        active_positions: List[ActivePositionItem],
        pending_orders: List[PendingOrderItem],
    ) -> List[BotActivityLogItem]:
        events: List[BotActivityLogItem] = []

        events.append(
            BotActivityLogItem(
                id=f"RUNTIME-CURSOR-{next_index}",
                session=current_session,
                timestamp_iso=now_iso,
                category="RUNTIME",
                severity="INFO",
                symbol=None,
                title="Checkpoint Cursor Snapshot",
                message=(
                    f"Replay cursor at bar {next_index}/{total_bars} ({current_session}); "
                    f"halted sessions: {halted_sessions}."
                ),
                source="SQLITE_CHECKPOINT",
                is_mock=False,
            )
        )

        if kill_switch.is_strategy_frozen or kill_switch.is_session_halted:
            events.append(
                BotActivityLogItem(
                    id=f"KILL-SWITCH-{kill_switch.status_label}",
                    session=current_session,
                    timestamp_iso=now_iso,
                    category="KILL_SWITCH",
                    severity="CRITICAL" if kill_switch.is_strategy_frozen else "WARN",
                    symbol=None,
                    title=f"Kill Switch {kill_switch.status_label}",
                    message=kill_switch.action_taken,
                    source="SQLITE_CHECKPOINT",
                    is_mock=False,
                )
            )

        for o in pending_orders:
            events.append(
                BotActivityLogItem(
                    id=f"ORDER-{o.symbol}-{o.placed_date}",
                    session=o.placed_date,
                    timestamp_iso=now_iso,
                    category="PENDING_ORDER",
                    severity="INFO",
                    symbol=o.symbol,
                    title=f"Limit Buy Staged ({o.symbol})",
                    message=(
                        f"BUY LIMIT {o.shares} sh @ ₹{o.limit_price:,.2f} | "
                        f"SL ₹{o.stop_loss:,.2f} | Tgt ₹{o.target_price:,.2f} | Score {o.trade_score:.1f}"
                    ),
                    source="SQLITE_CHECKPOINT",
                    is_mock=False,
                )
            )

        for p in active_positions:
            trail_note = " • Trailing SL Active" if p.is_risk_free_trailed else ""
            events.append(
                BotActivityLogItem(
                    id=f"FILL-{p.trade_id}",
                    session=p.entry_date,
                    timestamp_iso=now_iso,
                    category="TRADE_FILL",
                    severity="SUCCESS",
                    symbol=p.symbol,
                    title=f"Position Active ({p.trade_id})",
                    message=(
                        f"{p.symbol} {p.shares} sh filled @ ₹{p.entry_price:,.2f} | "
                        f"SL ₹{p.current_stop_loss:,.2f} | Tgt ₹{p.target_price:,.2f}{trail_note}"
                    ),
                    source="SQLITE_CHECKPOINT",
                    is_mock=False,
                )
            )

        for t in reversed(trades):
            sev = "SUCCESS" if t.net_pnl_inr > 0 else (
                "WARN" if t.exit_reason == "GAP_DOWN_STOP_SLIP" else "INFO"
            )
            events.append(
                BotActivityLogItem(
                    id=f"EXIT-{t.trade_id}",
                    session=t.exit_date,
                    timestamp_iso=now_iso,
                    category="TRADE_EXIT",
                    severity=sev,
                    symbol=t.symbol,
                    title=f"{t.exit_reason} ({t.trade_id})",
                    message=(
                        f"{t.symbol} {t.shares} sh: Entry ₹{t.entry_price:,.2f} -> Exit ₹{t.exit_price:,.2f} | "
                        f"Net P&L ₹{t.net_pnl_inr:+,.2f} ({t.realized_rrr:+.2f}R, Friction ₹{t.total_friction_inr:,.2f})"
                    ),
                    source="SQLITE_CHECKPOINT",
                    is_mock=False,
                )
            )

        for idx, audit in enumerate(reversed(audit_log)):
            events.append(
                BotActivityLogItem(
                    id=f"AUDIT-{idx}-{int(audit.timestamp)}",
                    session=current_session,
                    timestamp_iso=audit.iso_time,
                    category="RISK_AUDIT",
                    severity="WARN" if "UNFREEZE" in audit.action else "INFO",
                    symbol=None,
                    title=audit.action,
                    message=(
                        f"{audit.reason} (Auth: {audit.authorized_by} | "
                        f"Equity ₹{audit.current_equity:,.2f})"
                    ),
                    source="SQLITE_CHECKPOINT",
                    is_mock=False,
                )
            )

        return events
