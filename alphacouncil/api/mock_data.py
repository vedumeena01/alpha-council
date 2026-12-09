"""Deterministic, clearly labeled mock preview dataset for offline UI preview.

Only served when explicitly requested (`source=mock`) or when no SQLite
checkpoint database exists in `source=auto` mode. All records carry
`is_mock=True` and unmistakable `MOCK_` identifiers.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from alphacouncil.alpha.sector_engine import STOCK_TO_SECTOR_LOOKUP, SectorName
from alphacouncil.alpha.zone_engine import DemandSupplyEngine, TimeframeTier
from alphacouncil.api.schemas import (
    ActivePositionItem,
    BotActivityLogItem,
    CandleBarItem,
    ChartActiveLevels,
    ChartTradeMarker,
    ChartZoneOverlay,
    CircuitGuardStatus,
    ConnectionStatusResponse,
    DashboardSnapshotResponse,
    EarningsWindowItem,
    EquityCurvePoint,
    ExposureItem,
    KillSwitchStatus,
    PendingOrderItem,
    PortfolioOverviewResponse,
    RiskAuditLogItem,
    RiskLimitsSummary,
    RiskPanelResponse,
    SafetyMetadata,
    SectorExposureItem,
    SymbolChartResponse,
    TradeHistoryItem,
    TradingSignalItem,
)
from alphacouncil.data.calendar import PointInTimeCalendar
from alphacouncil.data.feed import Bar, MarketDataFeed
from alphacouncil.paper_runtime import DEFAULT_SYMBOLS
from alphacouncil.risk.circuits import CircuitBandGuard


def _mock_safety() -> SafetyMetadata:
    return SafetyMetadata(
        execution_mode="PAPER_TRADING_MOCK_PREVIEW",
        data_source="MOCK_PREVIEW",
        is_mock=True,
        is_synthetic_replay=True,
        is_simulation=True,
        mode_label="MOCK DATA PREVIEW • PAPER TRADING ONLY",
        safety_notice=(
            "MOCK PREVIEW DATA (NO SQLITE CHECKPOINT CONNECTED) • "
            "READ-ONLY • REAL-MONEY TRADING DISABLED"
        ),
    )


def _generate_mock_bars(symbols: List[str], n_bars: int = 110) -> Dict[str, List[Bar]]:
    feed = MarketDataFeed(seed=99)
    return feed.get_multi_symbol_universe(symbols, n_bars=n_bars)


def build_mock_dashboard(sqlite_path: str) -> DashboardSnapshotResponse:
    """Builds a self-consistent, clearly labeled mock dashboard snapshot."""
    now_iso = datetime.now(timezone.utc).isoformat()
    safety = _mock_safety()
    symbols = list(DEFAULT_SYMBOLS)
    universe = _generate_mock_bars(symbols, n_bars=110)
    cursor_idx = 110
    current_session = universe[symbols[0]][-1].timestamp

    starting_capital = 100_000.0

    # Mock closed trades (clearly marked MOCK-TRD-* and is_mock=True)
    trades: List[TradeHistoryItem] = [
        TradeHistoryItem(
            trade_id="MOCK-TRD-001",
            symbol="INFY",
            sector="NIFTY_IT",
            entry_date="SIM-D042",
            entry_price=1792.40,
            nominal_stop_loss=1764.20,
            target_price=1862.90,
            planned_rrr=2.5,
            trade_score=7.0,
            freshness_score=3.0,
            strength_score=2.0,
            base_score=2.0,
            sector_support_active=True,
            shares=10,
            allocated_notional=17924.0,
            allocated_risk_inr=282.0,
            allocated_risk_pct=0.28,
            exit_date="SIM-D051",
            exit_price=1862.90,
            exit_reason="TARGET_HIT",
            gross_pnl_inr=705.0,
            total_friction_inr=86.42,
            net_pnl_inr=618.58,
            realized_rrr=2.5,
            gap_slippage_inr=0.0,
            holding_period_days=9,
            is_simulation=True,
            simulation_environment="MOCK_PREVIEW_FIXTURE",
            is_closed=True,
            is_mock=True,
        ),
        TradeHistoryItem(
            trade_id="MOCK-TRD-002",
            symbol="TCS",
            sector="NIFTY_IT",
            entry_date="SIM-D058",
            entry_price=3890.00,
            nominal_stop_loss=3838.50,
            target_price=4018.75,
            planned_rrr=2.5,
            trade_score=6.5,
            freshness_score=3.0,
            strength_score=2.0,
            base_score=1.5,
            sector_support_active=False,
            shares=5,
            allocated_notional=19450.0,
            allocated_risk_inr=257.5,
            allocated_risk_pct=0.26,
            exit_date="SIM-D064",
            exit_price=3831.20,
            exit_reason="GAP_DOWN_STOP_SLIP",
            gross_pnl_inr=-294.0,
            total_friction_inr=90.15,
            net_pnl_inr=-384.15,
            realized_rrr=-1.14,
            gap_slippage_inr=36.5,
            holding_period_days=6,
            is_simulation=True,
            simulation_environment="MOCK_PREVIEW_FIXTURE",
            is_closed=True,
            is_mock=True,
        ),
        TradeHistoryItem(
            trade_id="MOCK-TRD-003",
            symbol="HDFCBANK",
            sector="NIFTY_FIN_SERVICES",
            entry_date="SIM-D072",
            entry_price=1612.50,
            nominal_stop_loss=1586.00,
            target_price=1678.75,
            planned_rrr=2.5,
            trade_score=7.0,
            freshness_score=3.0,
            strength_score=2.0,
            base_score=2.0,
            sector_support_active=True,
            shares=12,
            allocated_notional=19350.0,
            allocated_risk_inr=318.0,
            allocated_risk_pct=0.32,
            exit_date="SIM-D084",
            exit_price=1648.10,
            exit_reason="TRAILING_STOP_EXIT",
            gross_pnl_inr=427.20,
            total_friction_inr=89.64,
            net_pnl_inr=337.56,
            realized_rrr=1.34,
            gap_slippage_inr=0.0,
            holding_period_days=12,
            is_simulation=True,
            simulation_environment="MOCK_PREVIEW_FIXTURE",
            is_closed=True,
            is_mock=True,
        ),
        TradeHistoryItem(
            trade_id="MOCK-TRD-004",
            symbol="ICICIBANK",
            sector="NIFTY_FIN_SERVICES",
            entry_date="SIM-D088",
            entry_price=1218.00,
            nominal_stop_loss=1195.00,
            target_price=1275.50,
            planned_rrr=2.5,
            trade_score=7.0,
            freshness_score=3.0,
            strength_score=2.0,
            base_score=2.0,
            sector_support_active=True,
            shares=14,
            allocated_notional=17052.0,
            allocated_risk_inr=322.0,
            allocated_risk_pct=0.32,
            exit_date="SIM-D095",
            exit_price=1275.50,
            exit_reason="TARGET_HIT",
            gross_pnl_inr=805.0,
            total_friction_inr=84.30,
            net_pnl_inr=720.70,
            realized_rrr=2.5,
            gap_slippage_inr=0.0,
            holding_period_days=7,
            is_simulation=True,
            simulation_environment="MOCK_PREVIEW_FIXTURE",
            is_closed=True,
            is_mock=True,
        ),
    ]

    net_realized = round(sum(t.net_pnl_inr for t in trades), 2)
    gross_realized = round(sum(t.gross_pnl_inr for t in trades), 2)
    total_friction = round(sum(t.total_friction_inr for t in trades), 2)
    realized_equity = round(starting_capital + net_realized, 2)

    # Mock active positions anchored around latest bar prices
    rel_bar = universe["RELIANCE"][-1]
    infy_bar = universe["INFY"][-1]
    rel_entry = round(rel_bar.close * 0.985, 2)
    rel_sl = round(rel_entry - max(0.75 * rel_bar.atr14, rel_entry * 0.018), 2)
    rel_tgt = round(rel_entry + 2.5 * (rel_entry - rel_sl), 2)

    infy_entry = round(infy_bar.close * 1.006, 2)
    infy_sl = round(infy_entry - max(0.75 * infy_bar.atr14, infy_entry * 0.016), 2)
    infy_tgt = round(infy_entry + 2.5 * (infy_entry - infy_sl), 2)

    active_positions = [
        ActivePositionItem(
            trade_id="MOCK-TRD-005",
            symbol="RELIANCE",
            sector=STOCK_TO_SECTOR_LOOKUP.get("RELIANCE", SectorName.NIFTY_ENERGY.value),
            entry_date="SIM-D104",
            entry_price=rel_entry,
            current_price=rel_bar.close,
            current_stop_loss=round(rel_entry + 0.1 * (rel_entry - rel_sl), 2),
            initial_stop_loss=rel_sl,
            target_price=rel_tgt,
            shares=7,
            entry_notional_inr=round(rel_entry * 7, 2),
            market_value_inr=round(rel_bar.close * 7, 2),
            unrealized_pnl_inr=round((rel_bar.close - rel_entry) * 7, 2),
            unrealized_pnl_pct=round(((rel_bar.close - rel_entry) / rel_entry) * 100, 2),
            allocated_risk_inr=round((rel_entry - rel_sl) * 7, 2),
            current_open_risk_inr=round(0.0025 * realized_equity, 2),
            trade_score=7.0,
            freshness_score=3.0,
            strength_score=2.0,
            base_score=2.0,
            sector_support_active=True,
            entry_bar_index=103,
            holding_sessions=7,
            is_risk_free_trailed=True,
            is_mock=True,
            is_simulation=True,
        ),
        ActivePositionItem(
            trade_id="MOCK-TRD-006",
            symbol="INFY",
            sector=STOCK_TO_SECTOR_LOOKUP.get("INFY", SectorName.NIFTY_IT.value),
            entry_date="SIM-D107",
            entry_price=infy_entry,
            current_price=infy_bar.close,
            current_stop_loss=infy_sl,
            initial_stop_loss=infy_sl,
            target_price=infy_tgt,
            shares=10,
            entry_notional_inr=round(infy_entry * 10, 2),
            market_value_inr=round(infy_bar.close * 10, 2),
            unrealized_pnl_inr=round((infy_bar.close - infy_entry) * 10, 2),
            unrealized_pnl_pct=round(((infy_bar.close - infy_entry) / infy_entry) * 100, 2),
            allocated_risk_inr=round((infy_entry - infy_sl) * 10, 2),
            current_open_risk_inr=round(max(0.0, (infy_entry - infy_sl) * 10), 2),
            trade_score=7.0,
            freshness_score=3.0,
            strength_score=2.0,
            base_score=2.0,
            sector_support_active=True,
            entry_bar_index=106,
            holding_sessions=4,
            is_risk_free_trailed=False,
            is_mock=True,
            is_simulation=True,
        ),
    ]

    hdfc_bar = universe["HDFCBANK"][-1]
    hdfc_limit = round(hdfc_bar.close * 0.988, 2)
    hdfc_sl = round(hdfc_limit - max(0.75 * hdfc_bar.atr14, hdfc_limit * 0.015), 2)
    hdfc_tgt = round(hdfc_limit + 2.5 * (hdfc_limit - hdfc_sl), 2)

    pending_orders = [
        PendingOrderItem(
            symbol="HDFCBANK",
            sector=STOCK_TO_SECTOR_LOOKUP.get("HDFCBANK", SectorName.NIFTY_FIN_SERVICES.value),
            placed_date="SIM-D108",
            limit_price=hdfc_limit,
            current_price=hdfc_bar.close,
            distance_to_limit_pct=round(((hdfc_bar.close - hdfc_limit) / hdfc_bar.close) * 100, 2),
            stop_loss=hdfc_sl,
            target_price=hdfc_tgt,
            planned_rrr=2.5,
            shares=11,
            order_notional_inr=round(hdfc_limit * 11, 2),
            trade_score=7.0,
            freshness_score=3.0,
            strength_score=2.0,
            base_score=2.0,
            sector_support_active=True,
            allocated_risk_inr=round((hdfc_limit - hdfc_sl) * 11, 2),
            placed_bar_idx=107,
            expiry_bars=15,
            sessions_remaining=12,
            is_mock=True,
            is_simulation=True,
        )
    ]

    unrealized_total = round(sum(p.unrealized_pnl_inr or 0.0 for p in active_positions), 2)
    deployed_notional = round(sum(p.entry_notional_inr for p in active_positions), 2)
    market_exposure = round(sum(p.market_value_inr or 0.0 for p in active_positions), 2)
    mtm_equity = round(realized_equity + unrealized_total, 2)
    available_cash = round(max(0.0, realized_equity - deployed_notional), 2)
    peak_equity = max(starting_capital, realized_equity)

    # Equity curve
    equity_curve: List[EquityCurvePoint] = [
        EquityCurvePoint(
            step_index=0,
            session="SIM-D030",
            trade_id="MOCK-INIT",
            equity_inr=starting_capital,
            net_pnl_inr=0.0,
            drawdown_pct=0.0,
        )
    ]
    running_eq = starting_capital
    running_peak = starting_capital
    max_dd = 0.0
    for idx, t in enumerate(trades, start=1):
        running_eq = round(running_eq + t.net_pnl_inr, 2)
        running_peak = max(running_peak, running_eq)
        dd = round(((running_peak - running_eq) / running_peak) * 100.0, 2)
        max_dd = max(max_dd, dd)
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

    wins = [t for t in trades if t.net_pnl_inr > 0]
    losses = [t for t in trades if t.net_pnl_inr <= 0]
    gross_wins = sum(t.gross_pnl_inr for t in wins)
    gross_losses = abs(sum(t.gross_pnl_inr for t in losses))

    portfolio = PortfolioOverviewResponse(
        starting_capital_inr=starting_capital,
        realized_equity_inr=realized_equity,
        unrealized_pnl_inr=unrealized_total,
        mark_to_market_equity_inr=mtm_equity,
        peak_equity_inr=peak_equity,
        deployed_notional_inr=deployed_notional,
        current_market_exposure_inr=market_exposure,
        available_cash_inr=available_cash,
        cash_utilization_pct=round((deployed_notional / realized_equity) * 100.0, 2),
        gross_realized_pnl_inr=gross_realized,
        total_friction_inr=total_friction,
        net_realized_pnl_inr=net_realized,
        net_total_pnl_inr=round(mtm_equity - starting_capital, 2),
        return_on_starting_capital_pct=round(
            ((mtm_equity - starting_capital) / starting_capital) * 100.0, 2
        ),
        open_positions_count=len(active_positions),
        pending_orders_count=len(pending_orders),
        closed_trades_count=len(trades),
        winning_trades_count=len(wins),
        losing_trades_count=len(losses),
        win_rate_pct=round((len(wins) / len(trades)) * 100.0, 2),
        profit_factor=round(gross_wins / gross_losses, 2),
        average_realized_rrr=round(sum(t.realized_rrr for t in trades) / len(trades), 2),
        max_drawdown_pct=max_dd,
        gap_down_events_count=1,
        total_gap_slippage_inr=36.5,
        equity_curve=equity_curve,
        safety=safety,
    )

    # Scan signals from mock bars via read-only DemandSupplyEngine
    signals = scan_signals_for_universe(
        universe_data=universe,
        cursor_idx=cursor_idx,
        active_symbols={p.symbol for p in active_positions},
        pending_symbols={o.symbol for o in pending_orders},
        is_mock=True,
    )

    # Risk & Kill Switch
    audit_log = [
        RiskAuditLogItem(
            timestamp=1796800000.0,
            iso_time="2026-12-09T03:30:00+00:00",
            action="MONTHLY_SESSION_RESET",
            authorized_by="MOCK_SCHEDULER",
            reason="Mock preview: calendar month rollover baseline established",
            current_equity=100_618.58,
            intraday_hwm=100_618.58,
            monthly_hwm=100_618.58,
            prior_session_halted=False,
            prior_strategy_frozen=False,
        ),
        RiskAuditLogItem(
            timestamp=1796803600.0,
            iso_time="2026-12-09T04:30:00+00:00",
            action="MONTHLY_SESSION_RESET",
            authorized_by="MOCK_SCHEDULER",
            reason="Mock preview: second monthly window baseline refreshed",
            current_equity=realized_equity,
            intraday_hwm=realized_equity,
            monthly_hwm=realized_equity,
            prior_session_halted=False,
            prior_strategy_frozen=False,
        ),
    ]

    kill_switch = KillSwitchStatus(
        status_label="NOMINAL",
        is_session_halted=False,
        is_strategy_frozen=False,
        intraday_hwm=peak_equity,
        monthly_hwm=peak_equity,
        current_equity=realized_equity,
        intraday_drawdown_pct=0.0,
        intraday_halt_threshold_pct=2.0,
        monthly_drawdown_pct=0.0,
        monthly_freeze_threshold_pct=6.0,
        halted_sessions=0,
        action_taken="NOMINAL (MOCK PREVIEW): Drawdown within 2.0% intraday / 6.0% monthly limits.",
        audit_log=audit_log,
        safety=safety,
    )

    risk = build_risk_panel(
        universe_data=universe,
        cursor_idx=cursor_idx,
        realized_equity=realized_equity,
        active_positions=active_positions,
        kill_switch=kill_switch,
        safety=safety,
    )

    logs: List[BotActivityLogItem] = [
        BotActivityLogItem(
            id="MOCK-LOG-001",
            session=current_session,
            timestamp_iso=now_iso,
            category="MOCK_TELEMETRY",
            severity="WARN",
            symbol=None,
            title="Mock Preview Mode Active",
            message=(
                f"SQLite checkpoint not connected at '{sqlite_path}'. "
                "Displaying clearly labeled mock preview telemetry. Run paper_runtime.py to stream real checkpoints."
            ),
            source="MOCK_PREVIEW",
            is_mock=True,
        ),
        BotActivityLogItem(
            id="MOCK-LOG-002",
            session="SIM-D108",
            timestamp_iso=now_iso,
            category="PENDING_ORDER",
            severity="INFO",
            symbol="HDFCBANK",
            title="Staged Pending Limit Order",
            message=f"BUY LIMIT 11 shares @ ₹{hdfc_limit:,.2f} (SL ₹{hdfc_sl:,.2f}, Tgt ₹{hdfc_tgt:,.2f})",
            source="MOCK_PREVIEW",
            is_mock=True,
        ),
        BotActivityLogItem(
            id="MOCK-LOG-003",
            session="SIM-D107",
            timestamp_iso=now_iso,
            category="TRADE_FILL",
            severity="SUCCESS",
            symbol="INFY",
            title="Limit Order Filled (MOCK-TRD-006)",
            message=f"Filled 10 shares @ ₹{infy_entry:,.2f} | Score 7.0 | SL ₹{infy_sl:,.2f}",
            source="MOCK_PREVIEW",
            is_mock=True,
        ),
        BotActivityLogItem(
            id="MOCK-LOG-004",
            session="SIM-D104",
            timestamp_iso=now_iso,
            category="TRADE_FILL",
            severity="SUCCESS",
            symbol="RELIANCE",
            title="Trailing Stop Ratcheted (MOCK-TRD-005)",
            message=f"Filled 7 shares @ ₹{rel_entry:,.2f}; trailing stop ratcheted above breakeven.",
            source="MOCK_PREVIEW",
            is_mock=True,
        ),
        BotActivityLogItem(
            id="MOCK-LOG-005",
            session="SIM-D095",
            timestamp_iso=now_iso,
            category="TRADE_EXIT",
            severity="SUCCESS",
            symbol="ICICIBANK",
            title="Target Hit (MOCK-TRD-004)",
            message="Closed 14 shares @ ₹1,275.50 | Net P&L +₹720.70 (2.50R)",
            source="MOCK_PREVIEW",
            is_mock=True,
        ),
        BotActivityLogItem(
            id="MOCK-LOG-006",
            session="SIM-D064",
            timestamp_iso=now_iso,
            category="TRADE_EXIT",
            severity="WARN",
            symbol="TCS",
            title="Gap-Down Stop Slippage (MOCK-TRD-002)",
            message="Opened below stop @ ₹3,831.20 | Net P&L -₹384.15 (Gap slip ₹36.50)",
            source="MOCK_PREVIEW",
            is_mock=True,
        ),
    ]

    connection = ConnectionStatusResponse(
        connection_status="MOCK_PREVIEW",
        sqlite_path=sqlite_path,
        sqlite_exists=False,
        sqlite_read_only_mode=True,
        schema_version=None,
        fingerprint_db=None,
        fingerprint_expected=None,
        fingerprint_verified=False,
        replay_cursor_index=cursor_idx,
        replay_total_bars=110,
        replay_warmup_bars=30,
        replay_completed=False,
        is_replay_mode=True,
        checkpoint_revision="mock-idx110",
        checkpoint_activity="MOCK",
        checkpoint_activity_inferred=False,
        activity_source="MOCK_FIXTURE",
        process_heartbeat_status="NOT_REPORTED",
        process_heartbeat_utc=None,
        market_data_freshness="MOCK_FIXTURE",
        market_data_error=None,
        last_market_tick_utc=None,
        checkpoint_mtime_utc=None,
        checkpoint_age_seconds=None,
        current_session=current_session,
        halted_sessions=0,
        symbols=symbols,
        market_data_provider="Mock Preview Generator (MarketDataFeed seed=99 — CLEARLY LABELED MOCK)",
        broker_adapter_status="DISABLED (Mock Preview — Never Routes Live Orders)",
        last_checked_utc=now_iso,
        warnings=[
            f"No SQLite checkpoint found at '{sqlite_path}'. Showing clearly labeled MOCK PREVIEW data."
        ],
        safety=safety,
    )

    return DashboardSnapshotResponse(
        safety=safety,
        connection=connection,
        portfolio=portfolio,
        active_positions=active_positions,
        pending_orders=pending_orders,
        trade_history=list(reversed(trades)),
        signals=signals,
        risk=risk,
        logs=logs,
        default_chart_symbol="RELIANCE",
        charts_available=symbols,
    )


def build_mock_chart(symbol: str, sqlite_path: str) -> SymbolChartResponse:
    """Builds a clearly labeled mock candlestick chart for a symbol."""
    safety = _mock_safety()
    symbols = list(DEFAULT_SYMBOLS)
    universe = _generate_mock_bars(symbols, n_bars=110)
    sym = symbol.upper()
    if sym not in universe:
        sym = symbols[0]
    bars = universe[sym]
    snapshot = build_mock_dashboard(sqlite_path)
    return build_symbol_chart_payload(
        symbol=sym,
        bars=bars,
        cursor_idx=len(bars),
        total_bars=len(bars),
        fingerprint_verified=False,
        active_positions=snapshot.active_positions,
        pending_orders=snapshot.pending_orders,
        trades=snapshot.trade_history,
        safety=safety,
        warnings=["MOCK DATA PREVIEW: Candlestick bars and overlays come from mock preview fixture."],
        checkpoint_revision="mock-idx110",
        replay_completed=False,
    )


def scan_signals_for_universe(
    universe_data: Dict[str, List[Bar]],
    cursor_idx: int,
    active_symbols: set[str],
    pending_symbols: set[str],
    is_mock: bool,
    live_prices: Optional[Dict[str, Optional[float]]] = None,
) -> List[TradingSignalItem]:
    """Read-only DemandSupplyEngine zone scan matching paper_trader scoring rules."""
    import numpy as np

    signals: List[TradingSignalItem] = []
    engine = DemandSupplyEngine()

    for symbol, full_bars in universe_data.items():
        bars = full_bars[:cursor_idx]
        if len(bars) < 20:
            continue
        opens = np.array([b.open for b in bars])
        highs = np.array([b.high for b in bars])
        lows = np.array([b.low for b in bars])
        closes = np.array([b.close for b in bars])
        atrs = np.array([b.atr14 for b in bars])
        curr_bar = bars[-1]
        observed_price: Optional[float] = (
            live_prices.get(symbol) if live_prices is not None else curr_bar.close
        )
        sma20 = round(float(np.mean(closes[-20:])), 2)
        trend_5d_up = bool(curr_bar.close >= opens[-5]) if len(opens) >= 5 else False
        sector = STOCK_TO_SECTOR_LOOKUP.get(symbol, SectorName.NIFTY_AUTO.value)

        zones = engine.scan_for_zones(
            opens=opens,
            highs=highs,
            lows=lows,
            closes=closes,
            timeframe=TimeframeTier.DAILY,
            atr14=atrs,
        )
        demand_zones = [
            z for z in zones if z.is_demand and z.is_fresh and z.proximal_line < curr_bar.close
        ]

        if not demand_zones:
            status = (
                "IN_POSITION"
                if symbol in active_symbols
                else ("PENDING_ORDER" if symbol in pending_symbols else "NO_FRESH_DEMAND")
            )
            signals.append(
                TradingSignalItem(
                    symbol=symbol,
                    sector=sector,
                    session=curr_bar.timestamp,
                    current_price=observed_price,
                    atr14=curr_bar.atr14,
                    sma20=sma20,
                    trend_5d_up=trend_5d_up,
                    signal_status=status,
                    sector_support_active=trend_5d_up,
                    rationale="No fresh demand zone identified below current close.",
                    is_mock=is_mock,
                    is_simulation=True,
                )
            )
            continue

        candidate = max(demand_zones, key=lambda z: z.proximal_line)
        freshness = 3.0 if candidate.is_fresh else 1.5
        strength = 2.0 if candidate.departure_strength >= 2 else 1.0
        base_cnt = candidate.base_candles_count
        base_score = 2.0 if 1 <= base_cnt <= 3 else (1.0 if base_cnt <= 5 else 0.0)
        total_score = round(freshness + strength + base_score, 2)

        entry_price = round(float(candidate.proximal_line), 2)
        stop_loss = round(float(candidate.distal_line), 2)
        stop_dist = abs(entry_price - stop_loss)
        if stop_dist < 0.75 * curr_bar.atr14:
            stop_loss = round(entry_price - (0.75 * curr_bar.atr14), 2)
            stop_dist = abs(entry_price - stop_loss)
        target_price = round(entry_price + (2.5 * stop_dist), 2)
        dist_pct = (
            round(((observed_price - entry_price) / observed_price) * 100.0, 2)
            if observed_price is not None and observed_price > 0
            else None
        )

        if symbol in active_symbols:
            status = "IN_POSITION"
            rationale = "Position currently active in paper portfolio."
        elif symbol in pending_symbols:
            status = "PENDING_ORDER"
            rationale = f"Limit buy staged at proximal ₹{entry_price:,.2f} (Score {total_score:.1f}/7)."
        elif total_score >= 6.5 and stop_loss > 0:
            status = "ACTIONABLE_SETUP"
            if dist_pct is not None:
                rationale = (
                    f"Fresh {candidate.zone_type.value} {dist_pct:.1f}% below CMP; "
                    f"Score {total_score:.1f}/7 passes >= 6.5 threshold."
                )
            else:
                rationale = (
                    f"Fresh {candidate.zone_type.value} @ ₹{entry_price:,.2f} "
                    f"(Score {total_score:.1f}/7 passes >= 6.5 threshold; live quote pending)."
                )
        else:
            status = "BELOW_THRESHOLD"
            rationale = f"Fresh demand found but Score {total_score:.1f}/7 < 6.5 baseline."

        signals.append(
            TradingSignalItem(
                symbol=symbol,
                sector=sector,
                session=curr_bar.timestamp,
                current_price=observed_price,
                atr14=curr_bar.atr14,
                sma20=sma20,
                trend_5d_up=trend_5d_up,
                signal_status=status,
                proximal_line=entry_price,
                distal_line=stop_loss,
                stop_loss=stop_loss,
                target_price=target_price,
                planned_rrr=2.5,
                trade_score=total_score,
                freshness_score=freshness,
                strength_score=strength,
                base_score=base_score,
                sector_support_active=trend_5d_up,
                distance_to_entry_pct=dist_pct,
                zone_type=candidate.zone_type.value,
                base_candles_count=base_cnt,
                departure_strength=candidate.departure_strength,
                rationale=rationale,
                is_mock=is_mock,
                is_simulation=True,
            )
        )

    return signals


def build_risk_panel(
    universe_data: Dict[str, List[Bar]],
    cursor_idx: int,
    realized_equity: float,
    active_positions: List[ActivePositionItem],
    kill_switch: KillSwitchStatus,
    safety: SafetyMetadata,
) -> RiskPanelResponse:
    """Computes read-only pre-trade risk utilization, circuit guards, and earnings windows."""
    eq = realized_equity if realized_equity > 0 else 1.0
    symbol_exposures: List[ExposureItem] = []
    sector_totals: Dict[str, float] = {}
    sector_counts: Dict[str, int] = {}

    open_risk_inr = 0.0
    worst_gap_stress_pct = 0.0
    for pos in active_positions:
        notional = pos.entry_notional_inr
        pct = round((notional / eq) * 100.0, 2)
        symbol_exposures.append(
            ExposureItem(
                symbol=pos.symbol,
                sector=pos.sector,
                notional_inr=notional,
                pct_of_equity=pct,
                limit_pct=20.0,
                breached=pct > 20.0,
            )
        )
        sector_totals[pos.sector] = sector_totals.get(pos.sector, 0.0) + notional
        sector_counts[pos.sector] = sector_counts.get(pos.sector, 0) + 1
        open_risk_inr += pos.current_open_risk_inr
        stress_loss_pct = (
            (pos.shares * abs(pos.entry_price - pos.current_stop_loss) * 2.0) / eq
        ) * 100.0
        worst_gap_stress_pct = max(worst_gap_stress_pct, round(stress_loss_pct, 2))

    sector_exposures = [
        SectorExposureItem(
            sector=sec,
            notional_inr=round(tot, 2),
            pct_of_equity=round((tot / eq) * 100.0, 2),
            limit_pct=30.0,
            position_count=sector_counts[sec],
            breached=((tot / eq) * 100.0) > 30.0,
        )
        for sec, tot in sorted(sector_totals.items())
    ]

    max_sym = max(symbol_exposures, key=lambda x: x.pct_of_equity, default=None)
    max_sec = max(sector_exposures, key=lambda x: x.pct_of_equity, default=None)
    current_open_risk_pct = round((open_risk_inr / eq) * 100.0, 2)

    limits = RiskLimitsSummary(
        current_max_single_stock_pct=max_sym.pct_of_equity if max_sym else 0.0,
        max_single_stock_symbol=max_sym.symbol if max_sym else None,
        current_max_sector_pct=max_sec.pct_of_equity if max_sec else 0.0,
        max_sector_name=max_sec.sector if max_sec else None,
        current_open_risk_pct=current_open_risk_pct,
        remaining_open_risk_pct=round(max(0.0, 3.0 - current_open_risk_pct), 2),
        current_worst_gap_stress_pct=worst_gap_stress_pct,
    )

    guard = CircuitBandGuard(proximity_threshold_pct=0.015)
    calendar = PointInTimeCalendar()
    circuit_checks: List[CircuitGuardStatus] = []
    earnings_windows: List[EarningsWindowItem] = []

    if cursor_idx > 0:
        for symbol, full_bars in universe_data.items():
            if len(full_bars) < cursor_idx:
                continue
            bar = full_bars[cursor_idx - 1]
            res = guard.evaluate_long_position(
                current_price=bar.close,
                upper_circuit=bar.upper_circuit,
                lower_circuit=bar.lower_circuit,
                is_entry=True,
            )
            circuit_checks.append(
                CircuitGuardStatus(
                    symbol=symbol,
                    current_price=bar.close,
                    upper_circuit=bar.upper_circuit,
                    lower_circuit=bar.lower_circuit,
                    dist_upper_pct=res.proximity_pct_upper,
                    dist_lower_pct=res.proximity_pct_lower,
                    can_enter=res.can_enter,
                    should_emergency_exit=res.should_emergency_exit,
                    reason=res.reason,
                )
            )
            within_24h = calendar.is_earnings_within_window(symbol, bar.timestamp, days_ahead=1)
            calendar._ensure_symbol_events(symbol)
            sim_events = [
                e
                for e in calendar.events.get(symbol, [])
                if e.earnings_announcement_date.startswith("SIM-D")
                and e.earnings_announcement_date >= bar.timestamp
            ]
            upcoming = sim_events[0] if sim_events else calendar.get_upcoming_earnings(symbol)
            earnings_windows.append(
                EarningsWindowItem(
                    symbol=symbol,
                    session=bar.timestamp,
                    earnings_within_24h=within_24h,
                    upcoming_earnings_date=(
                        upcoming.earnings_announcement_date if upcoming else None
                    ),
                    quarter=upcoming.financial_quarter if upcoming else None,
                )
            )

    return RiskPanelResponse(
        kill_switch=kill_switch,
        limits=limits,
        symbol_exposures=symbol_exposures,
        sector_exposures=sector_exposures,
        circuit_checks=circuit_checks,
        earnings_windows=earnings_windows,
        safety=safety,
    )


def build_symbol_chart_payload(
    symbol: str,
    bars: List[Bar],
    cursor_idx: int,
    total_bars: int,
    fingerprint_verified: bool,
    active_positions: List[ActivePositionItem],
    pending_orders: List[PendingOrderItem],
    trades: List[TradeHistoryItem],
    safety: SafetyMetadata,
    warnings: List[str],
    checkpoint_revision: Optional[str] = None,
    replay_completed: bool = False,
    include_circuits: bool = True,
) -> SymbolChartResponse:
    """Assembles OHLCV bars, demand/supply zones, active levels, and trade markers."""
    import numpy as np

    sliced = bars[:cursor_idx]
    sector = STOCK_TO_SECTOR_LOOKUP.get(symbol, SectorName.NIFTY_AUTO.value)
    session = sliced[-1].timestamp if sliced else "N/A"
    session_to_idx = {b.timestamp: idx for idx, b in enumerate(sliced)}

    candles = [
        CandleBarItem(
            time_index=idx,
            session=b.timestamp,
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=b.volume,
            upper_circuit=b.upper_circuit if include_circuits else None,
            lower_circuit=b.lower_circuit if include_circuits else None,
            atr14=b.atr14,
            adv20=b.adv20,
        )
        for idx, b in enumerate(sliced)
    ]

    zones: List[ChartZoneOverlay] = []
    if len(sliced) >= 20:
        engine = DemandSupplyEngine()
        raw_zones = engine.scan_for_zones(
            opens=np.array([b.open for b in sliced]),
            highs=np.array([b.high for b in sliced]),
            lows=np.array([b.low for b in sliced]),
            closes=np.array([b.close for b in sliced]),
            timeframe=TimeframeTier.DAILY,
            atr14=np.array([b.atr14 for b in sliced]),
        )
        for z in raw_zones:
            if z.is_fresh:
                zones.append(
                    ChartZoneOverlay(
                        zone_type=z.zone_type.value,
                        is_demand=z.is_demand,
                        is_fresh=z.is_fresh,
                        proximal_line=round(float(z.proximal_line), 2),
                        distal_line=round(float(z.distal_line), 2),
                        base_start_idx=z.base_start_idx,
                        base_end_idx=z.base_end_idx,
                        first_leg_out_idx=z.first_leg_out_idx,
                        departure_strength=z.departure_strength,
                    )
                )

    active_levels = None
    for pos in active_positions:
        if pos.symbol == symbol:
            active_levels = ChartActiveLevels(
                kind="ACTIVE_POSITION",
                label=f"{pos.trade_id} ({pos.shares} sh)",
                entry_or_limit_price=pos.entry_price,
                stop_loss=pos.current_stop_loss,
                target_price=pos.target_price,
            )
            break
    if active_levels is None:
        for order in pending_orders:
            if order.symbol == symbol:
                active_levels = ChartActiveLevels(
                    kind="PENDING_ORDER",
                    label=f"LIMIT BUY ({order.shares} sh)",
                    entry_or_limit_price=order.limit_price,
                    stop_loss=order.stop_loss,
                    target_price=order.target_price,
                )
                break

    markers: List[ChartTradeMarker] = []
    for t in trades:
        if t.symbol != symbol:
            continue
        if t.entry_date in session_to_idx:
            markers.append(
                ChartTradeMarker(
                    time_index=session_to_idx[t.entry_date],
                    session=t.entry_date,
                    kind="ENTRY",
                    price=t.entry_price,
                    label=f"BUY {t.trade_id}",
                )
            )
        if t.exit_date in session_to_idx:
            markers.append(
                ChartTradeMarker(
                    time_index=session_to_idx[t.exit_date],
                    session=t.exit_date,
                    kind="EXIT_WIN" if t.net_pnl_inr > 0 else "EXIT_LOSS",
                    price=t.exit_price,
                    label=f"{t.exit_reason} ({t.net_pnl_inr:+.0f})",
                )
            )
    for pos in active_positions:
        if pos.symbol == symbol and pos.entry_date in session_to_idx:
            markers.append(
                ChartTradeMarker(
                    time_index=session_to_idx[pos.entry_date],
                    session=pos.entry_date,
                    kind="ENTRY",
                    price=pos.entry_price,
                    label=f"OPEN {pos.trade_id}",
                )
            )
    markers.sort(key=lambda m: m.time_index)

    return SymbolChartResponse(
        symbol=symbol,
        sector=sector,
        session=session,
        bars_count=len(candles),
        replay_cursor_index=cursor_idx,
        replay_total_bars=total_bars,
        replay_completed=replay_completed,
        checkpoint_revision=checkpoint_revision,
        fingerprint_verified=fingerprint_verified,
        candles=candles,
        zones=zones[-8:],
        active_levels=active_levels,
        markers=markers,
        warnings=warnings,
        safety=safety,
    )
