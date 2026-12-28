"""Pydantic response schemas for Alpha Council V2 read-only dashboard API."""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


ExecutionMode = Literal[
    "SYNTHETIC_PAPER_REPLAY",
    "REAL_MARKET_PAPER",
    "RECORDED_MARKET_REPLAY",
    "PAPER_TRADING_MOCK_PREVIEW",
    "DISCONNECTED",
]
DataSourceType = Literal[
    "SQLITE_CHECKPOINT",
    "REAL_MARKET_PAPER_RUNTIME", "RECORDED_MARKET_RUNTIME",
    "MOCK_PREVIEW",
    "NONE",
]
ConnectionState = Literal[
    "CONNECTED",
    "DEGRADED_CONFIG_MISMATCH",
    "MOCK_PREVIEW",
    "DISCONNECTED",
]
CheckpointActivity = Literal[
    "RECENTLY_UPDATED",
    "IDLE_OR_PAUSED",
    "COMPLETED",
    "MOCK",
    "UNAVAILABLE",
]
ProcessHeartbeatStatus = Literal[
    "NOT_REPORTED",
    "ALIVE",
    "STALE",
    "COMPLETED",
    "OFFLINE",
]
ActivitySource = Literal[
    "INFERRED_FILE_MTIME",
    "PROCESS_HEARTBEAT",
    "MOCK_FIXTURE",
    "NONE",
]
MarketDataFreshness = Literal[
    "SYNTHETIC_REPLAY_ACTIVE",
    "SYNTHETIC_CHECKPOINT_STATIC",
    "REPLAY_COMPLETED",
    "RECORDED_PRICES",
    "LIVE_FEED_FRESH",
    "LIVE_FEED_STALE",
    "FEED_UNAVAILABLE",
    "MOCK_FIXTURE",
    "UNAVAILABLE",
]


class SafetyMetadata(BaseModel):
    """Explicit safety and mode provenance flags exposed on API payloads."""

    read_only: Literal[True] = True
    real_money_trading_enabled: Literal[False] = False
    execution_mode: ExecutionMode
    data_source: DataSourceType
    is_mock: bool
    is_synthetic_replay: bool
    is_simulation: bool = True
    mode_label: str
    safety_notice: str = (
        "READ-ONLY PAPER DASHBOARD • REAL-MONEY EXECUTION PERMANENTLY DISABLED"
    )


class HealthResponse(BaseModel):
    """Health check and safety boundary response."""

    status: Literal["ok", "degraded"]
    service: str = "alpha-council-dashboard-api"
    version: str = "2.0.0"
    safety: SafetyMetadata
    sqlite_connected: bool
    fingerprint_verified: bool
    timestamp_utc: str


class ConnectionStatusResponse(BaseModel):
    """Market data and SQLite checkpoint connection telemetry."""

    connection_status: ConnectionState
    sqlite_path: str
    sqlite_exists: bool
    sqlite_read_only_mode: bool = True
    schema_version: Optional[int] = None
    fingerprint_db: Optional[str] = None
    fingerprint_expected: Optional[str] = None
    fingerprint_verified: bool = False
    replay_cursor_index: int = 0
    replay_total_bars: int = 0
    replay_warmup_bars: int = 30
    replay_completed: bool = False
    is_replay_mode: bool = True
    checkpoint_revision: Optional[str] = None
    checkpoint_activity: CheckpointActivity = "UNAVAILABLE"
    checkpoint_activity_inferred: bool = True
    activity_source: ActivitySource = "NONE"
    process_heartbeat_status: ProcessHeartbeatStatus = "NOT_REPORTED"
    process_heartbeat_utc: Optional[str] = None
    market_data_freshness: MarketDataFreshness = "UNAVAILABLE"
    market_data_error: Optional[str] = None
    last_market_tick_utc: Optional[str] = None
    checkpoint_mtime_utc: Optional[str] = None
    checkpoint_age_seconds: Optional[float] = None
    runtime_instance_id: Optional[str] = None
    feed_status: Optional[str] = None
    stream_state: Optional[str] = None
    market_data_received_utc: Optional[str] = None
    history_as_of_session: Optional[str] = None
    history_received_utc: Optional[str] = None
    last_strategy_evaluation_utc: Optional[str] = None
    session_open: Optional[bool] = None
    entry_enabled: Optional[bool] = None
    marks_fresh: Optional[bool] = None
    current_session: str = "N/A"
    halted_sessions: int = 0
    symbols: List[str] = Field(default_factory=list)
    market_data_provider: str
    broker_adapter_status: str = (
        "DISABLED (Paper Replay Runtime — Never Routes Live Orders)"
    )
    last_checked_utc: str
    warnings: List[str] = Field(default_factory=list)
    safety: SafetyMetadata


class EquityCurvePoint(BaseModel):
    """Account value per session (`DAY-` ids), or realized equity after each closed trade."""

    step_index: int
    session: str
    trade_id: str
    equity_inr: float
    net_pnl_inr: float
    drawdown_pct: float


class PortfolioOverviewResponse(BaseModel):
    """Portfolio capital, exposure, and realized/unrealized P&L summary."""

    starting_capital_inr: Optional[float] = None
    realized_equity_inr: float
    unrealized_pnl_inr: float
    mark_to_market_equity_inr: float
    peak_equity_inr: float
    deployed_notional_inr: float
    current_market_exposure_inr: float
    available_cash_inr: float
    reserved_cash_inr: Optional[float] = None
    marks_fresh: Optional[bool] = None
    cash_utilization_pct: float
    gross_realized_pnl_inr: float
    total_friction_inr: float
    net_realized_pnl_inr: float
    net_total_pnl_inr: Optional[float] = None
    return_on_starting_capital_pct: Optional[float] = None
    open_positions_count: int
    pending_orders_count: int
    closed_trades_count: int
    winning_trades_count: int
    losing_trades_count: int
    win_rate_pct: float
    profit_factor: Optional[float] = None
    average_realized_rrr: float
    max_drawdown_pct: float
    gap_down_events_count: int
    total_gap_slippage_inr: float
    equity_curve: List[EquityCurvePoint] = Field(default_factory=list)
    safety: SafetyMetadata


class ActivePositionItem(BaseModel):
    """Open paper position enriched with mark-to-market telemetry."""

    trade_id: str
    symbol: str
    sector: str
    entry_date: str
    entry_price: float
    current_price: Optional[float] = None
    current_stop_loss: float
    initial_stop_loss: float
    target_price: float
    shares: int
    entry_notional_inr: float
    market_value_inr: Optional[float] = None
    unrealized_pnl_inr: Optional[float] = None
    unrealized_pnl_pct: Optional[float] = None
    allocated_risk_inr: float
    current_open_risk_inr: float
    trade_score: float
    freshness_score: float
    strength_score: float
    base_score: float
    sector_support_active: bool
    entry_bar_index: int
    holding_sessions: Optional[int] = None
    is_risk_free_trailed: bool
    is_mock: bool = False
    is_simulation: bool = True


class PendingOrderItem(BaseModel):
    """Unfilled limit order staged at a demand zone proximal line."""

    symbol: str
    sector: str
    placed_date: str
    limit_price: float
    current_price: Optional[float] = None
    distance_to_limit_pct: Optional[float] = None
    stop_loss: float
    target_price: float
    planned_rrr: float
    shares: int
    order_notional_inr: float
    trade_score: float
    freshness_score: float
    strength_score: float
    base_score: float
    sector_support_active: bool
    allocated_risk_inr: float
    placed_bar_idx: int
    expiry_bars: int
    sessions_remaining: Optional[int] = None
    is_mock: bool = False
    is_simulation: bool = True


class TradeHistoryItem(BaseModel):
    """Closed paper trade audit record."""

    trade_id: str
    symbol: str
    sector: str
    entry_date: str
    entry_price: float
    nominal_stop_loss: float
    target_price: float
    planned_rrr: float
    trade_score: float
    freshness_score: float
    strength_score: float
    base_score: float
    sector_support_active: bool
    shares: int
    allocated_notional: float
    allocated_risk_inr: float
    allocated_risk_pct: float
    exit_date: str
    exit_price: float
    exit_reason: str
    gross_pnl_inr: float
    total_friction_inr: float
    net_pnl_inr: float
    realized_rrr: float
    gap_slippage_inr: float
    holding_period_days: int
    is_simulation: bool = True
    simulation_environment: str
    is_closed: bool = True
    is_mock: bool = False


class TradeHistoryResponse(BaseModel):
    """Filtered closed trade history and aggregate metrics."""

    trades: List[TradeHistoryItem]
    total_count: int
    filtered_count: int
    gross_pnl_inr: float
    total_friction_inr: float
    net_pnl_inr: float
    win_rate_pct: float
    safety: SafetyMetadata


class TradingSignalItem(BaseModel):
    """Read-only zone signal scan evaluated up to the current replay cursor."""

    symbol: str
    sector: str
    session: str
    current_price: Optional[float] = None
    atr14: float
    sma20: float
    trend_5d_up: bool
    signal_status: Literal[
        "IN_POSITION",
        "PENDING_ORDER",
        "ACTIONABLE_SETUP",
        "BELOW_THRESHOLD",
        "NO_FRESH_DEMAND",
    ]
    proximal_line: Optional[float] = None
    distal_line: Optional[float] = None
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    planned_rrr: Optional[float] = None
    trade_score: Optional[float] = None
    freshness_score: Optional[float] = None
    strength_score: Optional[float] = None
    base_score: Optional[float] = None
    sector_support_active: bool = False
    distance_to_entry_pct: Optional[float] = None
    zone_type: Optional[str] = None
    base_candles_count: Optional[int] = None
    departure_strength: Optional[int] = None
    rationale: str
    is_mock: bool = False
    is_simulation: bool = True


class CandleBarItem(BaseModel):
    """Single OHLCV bar with circuit limits and volatility telemetry."""

    time_index: int
    session: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    upper_circuit: Optional[float] = None
    lower_circuit: Optional[float] = None
    atr14: float
    adv20: float
    timestamp_utc: Optional[str] = None


class ChartZoneOverlay(BaseModel):
    """Demand or supply zone bounds for candlestick chart overlay."""

    zone_type: str
    is_demand: bool
    is_fresh: bool
    proximal_line: float
    distal_line: float
    base_start_idx: int
    base_end_idx: int
    first_leg_out_idx: int
    departure_strength: int


class ChartActiveLevels(BaseModel):
    """Active position or pending order price levels for chart rendering."""

    kind: Literal["ACTIVE_POSITION", "PENDING_ORDER"]
    label: str
    entry_or_limit_price: float
    stop_loss: float
    target_price: float


class ChartTradeMarker(BaseModel):
    """Historical or active trade marker on a symbol chart."""

    time_index: int
    session: str
    kind: Literal["ENTRY", "EXIT_WIN", "EXIT_LOSS"]
    price: float
    label: str


class SymbolChartResponse(BaseModel):
    """OHLCV candlestick payload and overlays for one symbol."""

    symbol: str
    sector: str
    session: str
    bars_count: int
    replay_cursor_index: int
    replay_total_bars: int
    replay_completed: bool = False
    checkpoint_revision: Optional[str] = None
    fingerprint_verified: bool
    candles: List[CandleBarItem] = Field(default_factory=list)
    zones: List[ChartZoneOverlay] = Field(default_factory=list)
    active_levels: Optional[ChartActiveLevels] = None
    markers: List[ChartTradeMarker] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    safety: SafetyMetadata


class RiskAuditLogItem(BaseModel):
    """Serialized IntradayKillSwitch audit record."""

    timestamp: float
    iso_time: str
    action: str
    authorized_by: str
    reason: str
    current_equity: float
    intraday_hwm: float
    monthly_hwm: float
    prior_session_halted: bool
    prior_strategy_frozen: bool


class KillSwitchStatus(BaseModel):
    """Current drawdown state and sticky halt/freeze status."""

    status_label: Literal["NOMINAL", "SESSION_HALTED", "STRATEGY_FROZEN", "OPERATOR_STOPPED"]
    is_session_halted: bool
    is_strategy_frozen: bool
    intraday_hwm: float
    monthly_hwm: float
    current_equity: float
    intraday_drawdown_pct: float
    intraday_halt_threshold_pct: float = 2.0
    monthly_drawdown_pct: float
    monthly_freeze_threshold_pct: float = 6.0
    halted_sessions: int = 0
    action_taken: str
    audit_log: List[RiskAuditLogItem] = Field(default_factory=list)
    safety: SafetyMetadata


class RiskLimitsSummary(BaseModel):
    """Configured institutional limits vs current live utilization."""

    max_single_stock_pct: float = 20.0
    current_max_single_stock_pct: float = 0.0
    max_single_stock_symbol: Optional[str] = None
    max_sector_pct: float = 30.0
    current_max_sector_pct: float = 0.0
    max_sector_name: Optional[str] = None
    max_total_open_risk_pct: float = 3.0
    current_open_risk_pct: float = 0.0
    remaining_open_risk_pct: float = 3.0
    max_gap_stress_pct: float = 2.0
    current_worst_gap_stress_pct: float = 0.0
    circuit_proximity_threshold_pct: float = 1.5
    min_atr_stop_multiple: float = 0.75


class ExposureItem(BaseModel):
    """Single-stock notional concentration vs 20% cap."""

    symbol: str
    sector: str
    notional_inr: float
    pct_of_equity: float
    limit_pct: float = 20.0
    breached: bool


class SectorExposureItem(BaseModel):
    """Sector notional concentration vs 30% cap."""

    sector: str
    notional_inr: float
    pct_of_equity: float
    limit_pct: float = 30.0
    position_count: int
    breached: bool


class CircuitGuardStatus(BaseModel):
    """Circuit band proximity evaluation for a symbol."""

    symbol: str
    current_price: float
    upper_circuit: float
    lower_circuit: float
    dist_upper_pct: float
    dist_lower_pct: float
    can_enter: bool
    should_emergency_exit: bool
    reason: str


class EarningsWindowItem(BaseModel):
    """SEBI LODR 29 pre-earnings blackout check."""

    symbol: str
    session: str
    earnings_within_24h: bool
    upcoming_earnings_date: Optional[str] = None
    quarter: Optional[str] = None


class RiskPanelResponse(BaseModel):
    """Comprehensive pre-trade risk limits, exposures, circuits, and kill switch."""

    kill_switch: KillSwitchStatus
    limits: RiskLimitsSummary
    symbol_exposures: List[ExposureItem] = Field(default_factory=list)
    sector_exposures: List[SectorExposureItem] = Field(default_factory=list)
    circuit_checks: List[CircuitGuardStatus] = Field(default_factory=list)
    earnings_windows: List[EarningsWindowItem] = Field(default_factory=list)
    safety: SafetyMetadata


class BotActivityLogItem(BaseModel):
    """Chronological activity event reconstructed from checkpoint state."""

    id: str
    session: str
    timestamp_iso: str
    category: Literal[
        "RISK_AUDIT",
        "TRADE_FILL",
        "TRADE_EXIT",
        "PENDING_ORDER",
        "ORDER_STATUS",
        "MARKET_DATA",
        "KILL_SWITCH",
        "RUNTIME",
        "MOCK_TELEMETRY",
    ]
    severity: Literal["INFO", "WARN", "CRITICAL", "SUCCESS"]
    symbol: Optional[str] = None
    title: str
    message: str
    source: Literal[
        "SQLITE_CHECKPOINT",
        "REAL_MARKET_PAPER_RUNTIME", "RECORDED_MARKET_RUNTIME",
        "REPLAY_ENGINE_DERIVED",
        "MOCK_PREVIEW",
    ]
    is_mock: bool = False


class BotActivityLogsResponse(BaseModel):
    """Activity log feed response."""

    logs: List[BotActivityLogItem]
    total_count: int
    safety: SafetyMetadata


EngineStageStatus = Literal["OK", "WAITING", "BLOCKED"]


class EngineStage(BaseModel):
    """One step of the path from a price to a finished paper trade."""

    key: Literal["prices", "history", "scan", "signals", "risk", "orders", "exits"]
    label: str
    value: str
    detail: str
    status: EngineStageStatus


class EngineDecision(BaseModel):
    """What the engine decided for one stock in the current session, and why."""

    symbol: str
    decision: str
    reason: str


class RecordingStatus(BaseModel):
    """Where recorded prices came from and how far the replay has gone."""

    source: str
    price_path: str
    first_session: str
    last_session: str
    sessions: int
    sessions_done: int
    finished: bool


class EngineResponse(BaseModel):
    """Today's run of the engine, from prices to exits."""

    session: Optional[str] = None
    strategy_version: Optional[str] = None
    stages: List[EngineStage]
    decisions: List[EngineDecision]
    recording: Optional[RecordingStatus] = None


class DashboardSnapshotResponse(BaseModel):
    """Full dashboard snapshot combining all read-only trading terminal panels."""

    safety: SafetyMetadata
    connection: ConnectionStatusResponse
    portfolio: PortfolioOverviewResponse
    active_positions: List[ActivePositionItem]
    pending_orders: List[PendingOrderItem]
    trade_history: List[TradeHistoryItem]
    signals: List[TradingSignalItem]
    risk: RiskPanelResponse
    logs: List[BotActivityLogItem]
    engine: Optional[EngineResponse] = None
    default_chart_symbol: Optional[str] = None
    charts_available: List[str] = Field(default_factory=list)
