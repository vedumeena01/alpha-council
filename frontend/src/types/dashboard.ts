export type ExecutionMode =
  | 'SYNTHETIC_PAPER_REPLAY'
  | 'REAL_MARKET_PAPER'
  | 'RECORDED_MARKET_REPLAY'
  | 'PAPER_TRADING_MOCK_PREVIEW'
  | 'DISCONNECTED';

export type DataSourceType =
  | 'RECORDED_MARKET_RUNTIME'
  | 'SQLITE_CHECKPOINT'
  | 'REAL_MARKET_PAPER_RUNTIME'
  | 'MOCK_PREVIEW'
  | 'NONE';

export type ConnectionState =
  | 'CONNECTED'
  | 'DEGRADED_CONFIG_MISMATCH'
  | 'MOCK_PREVIEW'
  | 'DISCONNECTED';

export type CheckpointActivity =
  | 'RECENTLY_UPDATED'
  | 'IDLE_OR_PAUSED'
  | 'COMPLETED'
  | 'MOCK'
  | 'UNAVAILABLE';

export type ProcessHeartbeatStatus =
  | 'NOT_REPORTED'
  | 'ALIVE'
  | 'STALE'
  | 'COMPLETED'
  | 'OFFLINE';

export type ActivitySource =
  | 'INFERRED_FILE_MTIME'
  | 'PROCESS_HEARTBEAT'
  | 'MOCK_FIXTURE'
  | 'NONE';

export type MarketDataFreshness =
  | 'SYNTHETIC_REPLAY_ACTIVE'
  | 'SYNTHETIC_CHECKPOINT_STATIC'
  | 'REPLAY_COMPLETED'
  | 'RECORDED_PRICES'
  | 'LIVE_FEED_FRESH'
  | 'LIVE_FEED_STALE'
  | 'FEED_UNAVAILABLE'
  | 'MOCK_FIXTURE'
  | 'UNAVAILABLE';

export type SourceQueryMode = 'auto' | 'live' | 'sqlite' | 'mock';

export interface SafetyMetadata {
  read_only: true;
  real_money_trading_enabled: false;
  execution_mode: ExecutionMode;
  data_source: DataSourceType;
  is_mock: boolean;
  is_synthetic_replay: boolean;
  is_simulation: boolean;
  mode_label: string;
  safety_notice: string;
}

export interface ConnectionStatus {
  connection_status: ConnectionState;
  sqlite_path: string;
  sqlite_exists: boolean;
  sqlite_read_only_mode: boolean;
  schema_version: number | null;
  fingerprint_db: string | null;
  fingerprint_expected: string | null;
  fingerprint_verified: boolean;
  replay_cursor_index: number;
  replay_total_bars: number;
  replay_warmup_bars: number;
  replay_completed: boolean;
  is_replay_mode: boolean;
  checkpoint_revision: string | null;
  checkpoint_activity: CheckpointActivity;
  checkpoint_activity_inferred: boolean;
  activity_source: ActivitySource;
  process_heartbeat_status: ProcessHeartbeatStatus;
  process_heartbeat_utc: string | null;
  market_data_freshness: MarketDataFreshness;
  market_data_error: string | null;
  last_market_tick_utc: string | null;
  checkpoint_mtime_utc: string | null;
  checkpoint_age_seconds: number | null;
  runtime_instance_id?: string | null;
  feed_status?: string | null;
  stream_state?: string | null;
  market_data_received_utc?: string | null;
  history_as_of_session?: string | null;
  history_received_utc?: string | null;
  last_strategy_evaluation_utc?: string | null;
  session_open?: boolean | null;
  entry_enabled?: boolean | null;
  marks_fresh?: boolean | null;
  current_session: string;
  halted_sessions: number;
  symbols: string[];
  market_data_provider: string;
  broker_adapter_status: string;
  last_checked_utc: string;
  warnings: string[];
  safety: SafetyMetadata;
}

export interface EquityCurvePoint {
  step_index: number;
  session: string;
  trade_id: string;
  equity_inr: number;
  net_pnl_inr: number;
  drawdown_pct: number;
}

export interface PortfolioOverview {
  starting_capital_inr: number | null;
  realized_equity_inr: number;
  unrealized_pnl_inr: number;
  mark_to_market_equity_inr: number;
  peak_equity_inr: number;
  deployed_notional_inr: number;
  current_market_exposure_inr: number;
  available_cash_inr: number;
  reserved_cash_inr?: number | null;
  marks_fresh?: boolean | null;
  cash_utilization_pct: number;
  gross_realized_pnl_inr: number;
  total_friction_inr: number;
  net_realized_pnl_inr: number;
  net_total_pnl_inr: number | null;
  return_on_starting_capital_pct: number | null;
  open_positions_count: number;
  pending_orders_count: number;
  closed_trades_count: number;
  winning_trades_count: number;
  losing_trades_count: number;
  win_rate_pct: number;
  profit_factor: number | null;
  average_realized_rrr: number;
  max_drawdown_pct: number;
  gap_down_events_count: number;
  total_gap_slippage_inr: number;
  equity_curve: EquityCurvePoint[];
  safety: SafetyMetadata;
}

export interface ActivePosition {
  trade_id: string;
  symbol: string;
  sector: string;
  entry_date: string;
  entry_price: number;
  current_price: number | null;
  current_stop_loss: number;
  initial_stop_loss: number;
  target_price: number;
  shares: number;
  entry_notional_inr: number;
  market_value_inr: number | null;
  unrealized_pnl_inr: number | null;
  unrealized_pnl_pct: number | null;
  allocated_risk_inr: number;
  current_open_risk_inr: number;
  trade_score: number;
  freshness_score: number;
  strength_score: number;
  base_score: number;
  sector_support_active: boolean;
  entry_bar_index: number;
  holding_sessions: number | null;
  is_risk_free_trailed: boolean;
  is_mock: boolean;
  is_simulation: boolean;
}

export interface PendingOrder {
  symbol: string;
  sector: string;
  placed_date: string;
  limit_price: number;
  current_price: number | null;
  distance_to_limit_pct: number | null;
  stop_loss: number;
  target_price: number;
  planned_rrr: number;
  shares: number;
  order_notional_inr: number;
  trade_score: number;
  freshness_score: number;
  strength_score: number;
  base_score: number;
  sector_support_active: boolean;
  allocated_risk_inr: number;
  placed_bar_idx: number;
  expiry_bars: number;
  sessions_remaining: number | null;
  is_mock: boolean;
  is_simulation: boolean;
}

export interface TradeHistoryRecord {
  trade_id: string;
  symbol: string;
  sector: string;
  entry_date: string;
  entry_price: number;
  nominal_stop_loss: number;
  target_price: number;
  planned_rrr: number;
  trade_score: number;
  freshness_score: number;
  strength_score: number;
  base_score: number;
  sector_support_active: boolean;
  shares: number;
  allocated_notional: number;
  allocated_risk_inr: number;
  allocated_risk_pct: number;
  exit_date: string;
  exit_price: number;
  exit_reason: string;
  gross_pnl_inr: number;
  total_friction_inr: number;
  net_pnl_inr: number;
  realized_rrr: number;
  gap_slippage_inr: number;
  holding_period_days: number;
  is_simulation: boolean;
  simulation_environment: string;
  is_closed: boolean;
  is_mock: boolean;
}

export type SignalStatus =
  | 'IN_POSITION'
  | 'PENDING_ORDER'
  | 'ACTIONABLE_SETUP'
  | 'BELOW_THRESHOLD'
  | 'NO_FRESH_DEMAND';

export interface TradingSignal {
  symbol: string;
  sector: string;
  session: string;
  current_price: number | null;
  atr14: number;
  sma20: number;
  trend_5d_up: boolean;
  signal_status: SignalStatus;
  proximal_line: number | null;
  distal_line: number | null;
  stop_loss: number | null;
  target_price: number | null;
  planned_rrr: number | null;
  trade_score: number | null;
  freshness_score: number | null;
  strength_score: number | null;
  base_score: number | null;
  sector_support_active: boolean;
  distance_to_entry_pct: number | null;
  zone_type: string | null;
  base_candles_count: number | null;
  departure_strength: number | null;
  rationale: string;
  is_mock: boolean;
  is_simulation: boolean;
}

export interface CandleBar {
  time_index: number;
  session: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  upper_circuit: number | null;
  lower_circuit: number | null;
  atr14: number;
  adv20: number;
  timestamp_utc?: string | null;
}

export interface ChartZoneOverlay {
  zone_type: string;
  is_demand: boolean;
  is_fresh: boolean;
  proximal_line: number;
  distal_line: number;
  base_start_idx: number;
  base_end_idx: number;
  first_leg_out_idx: number;
  departure_strength: number;
}

export interface ChartActiveLevels {
  kind: 'ACTIVE_POSITION' | 'PENDING_ORDER';
  label: string;
  entry_or_limit_price: number;
  stop_loss: number;
  target_price: number;
}

export interface ChartTradeMarker {
  time_index: number;
  session: string;
  kind: 'ENTRY' | 'EXIT_WIN' | 'EXIT_LOSS';
  price: number;
  label: string;
}

export interface SymbolChartPayload {
  symbol: string;
  sector: string;
  session: string;
  bars_count: number;
  replay_cursor_index: number;
  replay_total_bars: number;
  replay_completed: boolean;
  checkpoint_revision: string | null;
  fingerprint_verified: boolean;
  candles: CandleBar[];
  zones: ChartZoneOverlay[];
  active_levels: ChartActiveLevels | null;
  markers: ChartTradeMarker[];
  warnings: string[];
  safety: SafetyMetadata;
}

export interface RiskAuditLogEntry {
  timestamp: number;
  iso_time: string;
  action: string;
  authorized_by: string;
  reason: string;
  current_equity: number;
  intraday_hwm: number;
  monthly_hwm: number;
  prior_session_halted: boolean;
  prior_strategy_frozen: boolean;
}

export interface KillSwitchStatus {
  status_label: 'NOMINAL' | 'SESSION_HALTED' | 'STRATEGY_FROZEN' | 'OPERATOR_STOPPED';
  is_session_halted: boolean;
  is_strategy_frozen: boolean;
  intraday_hwm: number;
  monthly_hwm: number;
  current_equity: number;
  intraday_drawdown_pct: number;
  intraday_halt_threshold_pct: number;
  monthly_drawdown_pct: number;
  monthly_freeze_threshold_pct: number;
  halted_sessions: number;
  action_taken: string;
  audit_log: RiskAuditLogEntry[];
  safety: SafetyMetadata;
}

export interface RiskLimitsSummary {
  max_single_stock_pct: number;
  current_max_single_stock_pct: number;
  max_single_stock_symbol: string | null;
  max_sector_pct: number;
  current_max_sector_pct: number;
  max_sector_name: string | null;
  max_total_open_risk_pct: number;
  current_open_risk_pct: number;
  remaining_open_risk_pct: number;
  max_gap_stress_pct: number;
  current_worst_gap_stress_pct: number;
  circuit_proximity_threshold_pct: number;
  min_atr_stop_multiple: number;
}

export interface ExposureItem {
  symbol: string;
  sector: string;
  notional_inr: number;
  pct_of_equity: number;
  limit_pct: number;
  breached: boolean;
}

export interface SectorExposureItem {
  sector: string;
  notional_inr: number;
  pct_of_equity: number;
  limit_pct: number;
  position_count: number;
  breached: boolean;
}

export interface CircuitGuardStatus {
  symbol: string;
  current_price: number;
  upper_circuit: number;
  lower_circuit: number;
  dist_upper_pct: number;
  dist_lower_pct: number;
  can_enter: boolean;
  should_emergency_exit: boolean;
  reason: string;
}

export interface EarningsWindowItem {
  symbol: string;
  session: string;
  earnings_within_24h: boolean;
  upcoming_earnings_date: string | null;
  quarter: string | null;
}

export interface RiskPanelData {
  kill_switch: KillSwitchStatus;
  limits: RiskLimitsSummary;
  symbol_exposures: ExposureItem[];
  sector_exposures: SectorExposureItem[];
  circuit_checks: CircuitGuardStatus[];
  earnings_windows: EarningsWindowItem[];
  safety: SafetyMetadata;
}

export interface BotActivityLog {
  id: string;
  session: string;
  timestamp_iso: string;
  category:
    | 'RISK_AUDIT'
    | 'TRADE_FILL'
    | 'TRADE_EXIT'
    | 'PENDING_ORDER'
    | 'ORDER_STATUS'
    | 'MARKET_DATA'
    | 'KILL_SWITCH'
    | 'RUNTIME'
    | 'MOCK_TELEMETRY';
  severity: 'INFO' | 'WARN' | 'CRITICAL' | 'SUCCESS';
  symbol: string | null;
  title: string;
  message: string;
  source:
    | 'SQLITE_CHECKPOINT'
    | 'REAL_MARKET_PAPER_RUNTIME'
    | 'REPLAY_ENGINE_DERIVED'
    | 'MOCK_PREVIEW';
  is_mock: boolean;
}

export interface EngineStage {
  key: 'prices' | 'history' | 'scan' | 'signals' | 'risk' | 'orders' | 'exits';
  label: string;
  value: string;
  detail: string;
  status: 'OK' | 'WAITING' | 'BLOCKED';
}

export interface EngineDecision {
  symbol: string;
  decision: string;
  reason: string;
}

export interface EngineRun {
  session: string | null;
  strategy_version: string | null;
  stages: EngineStage[];
  decisions: EngineDecision[];
  recording: {
    source: string;
    price_path: string;
    first_session: string;
    last_session: string;
    sessions: number;
    sessions_done: number;
    finished: boolean;
  } | null;
}

export interface DashboardSnapshot {
  safety: SafetyMetadata;
  connection: ConnectionStatus;
  portfolio: PortfolioOverview;
  active_positions: ActivePosition[];
  pending_orders: PendingOrder[];
  trade_history: TradeHistoryRecord[];
  signals: TradingSignal[];
  risk: RiskPanelData;
  logs: BotActivityLog[];
  engine?: EngineRun | null;
  default_chart_symbol: string | null;
  charts_available: string[];
}
