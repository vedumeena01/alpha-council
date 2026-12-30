import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Database,
  Gauge,
  Lock,
  RefreshCw,
  ShieldCheck,
  Terminal,
  Wifi,
  WifiOff,
} from 'lucide-react';
import type {
  CheckpointActivity,
  ConnectionStatus,
  MarketDataFreshness,
  SafetyMetadata,
  SourceQueryMode,
} from '../types/dashboard';

export type NavTab =
  | 'overview'
  | 'performance'
  | 'charts'
  | 'positions'
  | 'history'
  | 'risk'
  | 'logs'
  | 'momentum'
  | 'dhan'
  | 'method';

export type FreshnessLevel = 'FRESH' | 'AGING' | 'STALE';

interface SafetyBannerProps {
  safety: SafetyMetadata;
  connection: ConnectionStatus;
  sourceMode: SourceQueryMode;
  onSourceModeChange: (mode: SourceQueryMode) => void;
  activeTab: NavTab;
  onTabChange: (tab: NavTab) => void;
  autoPoll: boolean;
  onToggleAutoPoll: () => void;
  onRefresh: () => void;
  isRefreshing: boolean;
  isStale: boolean;
  freshnessLevel: FreshnessLevel;
  freshnessAgeSec: number | null;
  lastRefreshTimeFormatted: string;
  apiLatencyMs: number | null;
}

const NAV_TABS: { id: NavTab; label: string }[] = [
  { id: 'overview', label: 'Terminal Overview' },
  { id: 'performance', label: 'Performance' },
  { id: 'charts', label: 'Charts & Signals' },
  { id: 'positions', label: 'Positions & Orders' },
  { id: 'history', label: 'Trade History' },
  { id: 'risk', label: 'Risk & Kill Switch' },
  { id: 'logs', label: 'Logs & Connection' },
  { id: 'dhan', label: 'DhanHQ & Safety' },
  { id: 'method', label: 'Rules & Data' },
  { id: 'momentum', label: 'Momentum Account' },
];

function formatMarketDataTag(freshness: MarketDataFreshness, feedStatus?: string | null): string {
  if (feedStatus === 'ACCESS_ERROR') {
    return 'DATA: ACCESS ERROR';
  }
  if (feedStatus === 'RATE_LIMITED') {
    return 'DATA: RATE LIMITED';
  }
  switch (freshness) {
    case 'SYNTHETIC_REPLAY_ACTIVE':
      return 'DATA: SYNTHETIC (ACTIVE WRITES)';
    case 'SYNTHETIC_CHECKPOINT_STATIC':
      return 'DATA: SYNTHETIC (STATIC)';
    case 'REPLAY_COMPLETED':
      return 'DATA: REPLAY COMPLETE';
    case 'RECORDED_PRICES':
      return 'DATA: RECORDED NSE PRICES';
    case 'LIVE_FEED_FRESH':
      return 'DATA: LIVE NSE FEED';
    case 'LIVE_FEED_STALE':
      return 'DATA: FEED STALE';
    case 'FEED_UNAVAILABLE':
      return 'DATA: FEED UNAVAILABLE';
    case 'MOCK_FIXTURE':
      return 'DATA: MOCK FIXTURE';
    default:
      return 'DATA: UNAVAILABLE';
  }
}

function formatCheckpointActivityBadge(activity: CheckpointActivity): string {
  switch (activity) {
    case 'RECENTLY_UPDATED':
      return 'CKPT: RECENT (mtime)';
    case 'IDLE_OR_PAUSED':
      return 'CKPT: IDLE (mtime)';
    case 'COMPLETED':
      return 'CKPT: DONE';
    case 'MOCK':
      return 'CKPT: MOCK';
    default:
      return 'CKPT: UNAVAILABLE';
  }
}

export function SafetyBanner({
  safety,
  connection,
  sourceMode,
  onSourceModeChange,
  activeTab,
  onTabChange,
  autoPoll,
  onToggleAutoPoll,
  onRefresh,
  isRefreshing,
  isStale,
  freshnessLevel,
  freshnessAgeSec,
  lastRefreshTimeFormatted,
  apiLatencyMs,
}: SafetyBannerProps) {
  const isMock = safety.is_mock;
  const isRealMarketMode = !isMock && safety.execution_mode === 'REAL_MARKET_PAPER';
  const isRecorded = safety.execution_mode === 'RECORDED_MARKET_REPLAY';
  // A recorded market has nothing to switch to, so the test sources stay out of the way.
  const sourceModes: SourceQueryMode[] =
    isRecorded && sourceMode === 'live' ? ['live'] : ['auto', 'live', 'sqlite', 'mock'];
  const isDisconnected = connection.connection_status === 'DISCONNECTED' || isStale;
  const isReplayCompleted = connection.is_replay_mode && connection.replay_completed;

  const effectiveConnectionLabel = isStale
    ? 'API: RECONNECTING (STALE)'
    : `API: ${connection.connection_status}`;

  const effectiveActivity: CheckpointActivity = isStale
    ? 'UNAVAILABLE'
    : connection.checkpoint_activity;

  const hasDefinitiveLiveHeartbeat =
    !isStale &&
    !isRecorded &&
    connection.process_heartbeat_status === 'ALIVE' &&
    !isReplayCompleted;

  const pollButtonLabel = !autoPoll
    ? 'PAUSED'
    : isReplayCompleted
      ? 'POLL 5s (DONE)'
      : hasDefinitiveLiveHeartbeat
        ? 'LIVE 5s'
        : effectiveActivity === 'MOCK'
          ? 'POLL 5s (MOCK)'
          : effectiveActivity === 'IDLE_OR_PAUSED'
            ? 'POLL 5s (IDLE)'
            : 'POLL 5s';

  const freshnessBadgeStyle =
    freshnessLevel === 'STALE'
      ? 'bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40'
      : freshnessLevel === 'AGING'
        ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40'
        : 'bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40';

  const ageSuffix = freshnessAgeSec !== null ? ` (${freshnessAgeSec}s)` : '';

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#070b12]/95 backdrop-blur-md">
      {/* Persistent safety & mode ribbon */}
      <div
        className={`border-b px-4 py-1.5 text-xs font-medium ${
          isStale
            ? 'border-rose-500/50 bg-rose-950/60 text-rose-200'
            : isMock
              ? 'border-amber-500/40 bg-amber-950/50 text-amber-200'
              : isDisconnected
                ? 'border-rose-500/40 bg-rose-950/50 text-rose-200'
                : 'border-cyan-500/30 bg-cyan-950/40 text-cyan-200'
        }`}
      >
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded px-2 py-0.5 font-mono text-[11px] font-bold tracking-wider ${
                isMock
                  ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-400/50'
                  : isDisconnected
                    ? 'bg-rose-500/20 text-rose-300 ring-1 ring-rose-400/50'
                    : 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-400/40'
              }`}
              data-testid="mode-badge"
            >
              {isMock ? (
                <AlertTriangle className="h-3.5 w-3.5" />
              ) : (
                <ShieldCheck className="h-3.5 w-3.5" />
              )}
              {safety.mode_label}
            </span>

            {isReplayCompleted && (
              <span
                data-testid="replay-completed-badge"
                className="inline-flex items-center gap-1 rounded bg-sky-500/20 px-2 py-0.5 font-mono text-[11px] font-bold text-sky-200 ring-1 ring-sky-400/50"
              >
                <CheckCircle2 className="h-3.5 w-3.5 text-sky-300" />
                REPLAY COMPLETED
              </span>
            )}

            {isStale && (
              <span
                data-testid="stale-badge"
                className="inline-flex items-center gap-1 rounded bg-rose-500/30 px-2 py-0.5 font-mono text-[11px] font-bold text-rose-100 ring-1 ring-rose-400/60"
              >
                <AlertTriangle className="h-3 w-3" />
                STALE DATA
              </span>
            )}

            <span className="inline-flex items-center gap-1 rounded bg-slate-900/90 px-2 py-0.5 font-mono text-[11px] text-slate-300 ring-1 ring-slate-700">
              <Lock className="h-3 w-3 text-emerald-400" />
              READ-ONLY • NO REAL-MONEY EXECUTION
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-300">
            <span
              data-testid="header-connection-status"
              className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-bold ${
                isStale
                  ? 'bg-rose-500/20 text-rose-200'
                  : connection.connection_status === 'CONNECTED'
                    ? 'bg-emerald-500/15 text-emerald-300'
                    : isMock
                      ? 'bg-amber-500/20 text-amber-300'
                      : 'bg-rose-500/20 text-rose-300'
              }`}
              title="HTTP API connectivity status"
            >
              {isStale || connection.connection_status === 'DISCONNECTED' ? (
                <WifiOff className="h-3 w-3" />
              ) : (
                <Wifi className="h-3 w-3" />
              )}
              {effectiveConnectionLabel}
            </span>

            {isRecorded ? null : !isRealMarketMode ? (
              <span
                data-testid="checkpoint-activity-badge"
                className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                  effectiveActivity === 'RECENTLY_UPDATED'
                    ? 'bg-cyan-500/15 text-cyan-300'
                    : effectiveActivity === 'COMPLETED'
                      ? 'bg-sky-500/20 text-sky-300'
                      : effectiveActivity === 'MOCK'
                        ? 'bg-amber-500/20 text-amber-300'
                        : 'bg-slate-800 text-slate-300'
                }`}
                title="Inferred from SQLite checkpoint file mtime — not a definitive process heartbeat"
              >
                {formatCheckpointActivityBadge(effectiveActivity)}
              </span>
            ) : (
              <span
                data-testid="session-gate-badge"
                className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                  connection.session_open
                    ? 'bg-emerald-500/15 text-emerald-300'
                    : 'bg-slate-800 text-slate-300'
                }`}
                title="NSE market session gate and entry eligibility"
              >
                SESSION:{' '}
                {connection.session_open == null ? 'UNKNOWN' : connection.session_open ? 'OPEN' : 'CLOSED'}
              </span>
            )}

            {connection.process_heartbeat_status !== 'NOT_REPORTED' && (
              <span
                data-testid="process-heartbeat-badge"
                className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                  connection.process_heartbeat_status === 'ALIVE'
                    ? 'bg-emerald-500/15 text-emerald-300'
                    : connection.process_heartbeat_status === 'COMPLETED'
                      ? 'bg-sky-500/20 text-sky-300'
                    : connection.process_heartbeat_status === 'STALE'
                      ? 'bg-amber-500/20 text-amber-300'
                      : 'bg-rose-500/20 text-rose-300'
                }`}
                title="Definitive runtime process heartbeat"
              >
                PROC: {connection.process_heartbeat_status}
              </span>
            )}

            <span
              data-testid="data-freshness-badge"
              className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${freshnessBadgeStyle}`}
              title="HTTP telemetry poll freshness"
            >
              {freshnessLevel}
              {ageSuffix}
            </span>

            <span
              data-testid="market-data-freshness-badge"
              className="hidden rounded bg-slate-900/90 px-1.5 py-0.5 text-[10px] text-slate-300 ring-1 ring-slate-700 xl:inline"
              title="Underlying checkpoint market-data status"
            >
              {formatMarketDataTag(connection.market_data_freshness, connection.feed_status)}
            </span>

            <span
              data-testid="last-refresh-time"
              className="inline-flex items-center gap-1 text-slate-300"
              title="Last successful telemetry refresh time"
            >
              <Clock className="h-3 w-3 text-cyan-400" />
              {lastRefreshTimeFormatted}
            </span>

            <span
              data-testid="api-latency"
              className="hidden items-center gap-1 text-slate-400 sm:inline-flex"
              title="Last API round-trip latency"
            >
              <Gauge className="h-3 w-3 text-sky-400" />
              {apiLatencyMs !== null ? `${apiLatencyMs} ms` : '—'}
            </span>

            <span className="hidden text-slate-600 md:inline">|</span>
            <span className="hidden md:inline">
              SESSION: <strong className="text-white">{connection.current_session}</strong>
            </span>
            {!isRealMarketMode ? (
              <>
                <span className="hidden lg:inline text-slate-600">|</span>
                <span className="hidden lg:inline">
                  {isRecorded ? 'DAY' : 'CURSOR'}:{' '}
                  <strong className="text-cyan-300">
                    {connection.replay_cursor_index}/{connection.replay_total_bars}
                  </strong>
                </span>
              </>
            ) : (
              <>
                <span className="hidden lg:inline text-slate-600">|</span>
                <span className="hidden lg:inline">
                  ENTRIES:{' '}
                  <strong className={connection.entry_enabled ? 'text-emerald-300' : 'text-amber-300'}>
                    {connection.entry_enabled ? 'READY' : 'GATED'}
                  </strong>
                </span>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Main terminal bar */}
      <div className="mx-auto max-w-[1600px] px-4 py-3">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-400">
              <Terminal className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold tracking-tight text-white sm:text-lg">
                  ALPHA COUNCIL <span className="text-cyan-400">V2</span>
                </h1>
                <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-slate-300">
                  Trading Engine • Virtual Orders
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Market data → scan → score → risk check → virtual order → exit
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Read-only data source selector */}
            <div
              className="inline-flex items-center rounded-lg border border-slate-800 bg-[#0d131f] p-0.5 text-xs"
              role="group"
              aria-label="Data source mode"
            >
              <span className="hidden items-center gap-1 px-2 text-slate-400 sm:inline-flex">
                <Database className="h-3.5 w-3.5" />
                Source:
              </span>
              {sourceModes.map((mode) => {
                const active = sourceMode === mode;
                const label =
                  mode === 'auto'
                    ? 'Auto'
                    : mode === 'live'
                      ? isRecorded ? 'Recorded Market' : 'Real Market'
                      : mode === 'sqlite'
                        ? 'SQLite'
                        : 'Mock Preview';
                const modeTitle =
                  mode === 'auto'
                    ? 'Auto-select active Real Market DB or Synthetic Replay SQLite'
                    : mode === 'live'
                      ? 'Virtual orders on real or recorded market prices'
                      : mode === 'sqlite'
                        ? 'Synthetic Replay SQLite checkpoint'
                        : 'Clearly labeled Mock Preview fixture';
                return (
                  <button
                    key={mode}
                    type="button"
                    title={modeTitle}
                    onClick={() => onSourceModeChange(mode)}
                    className={`rounded-md px-2.5 py-1 font-medium transition ${
                      active
                        ? mode === 'mock'
                          ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40'
                          : mode === 'live'
                            ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                            : 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/40'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              onClick={onToggleAutoPoll}
              data-testid="poll-toggle-button"
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 font-mono text-xs transition ${
                hasDefinitiveLiveHeartbeat && autoPoll
                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                  : autoPoll
                    ? 'border-sky-500/30 bg-sky-500/10 text-sky-300'
                    : 'border-slate-800 bg-[#0d131f] text-slate-400 hover:text-slate-200'
              }`}
              title="Toggle 5s read-only HTTP polling (does not imply live trading)"
            >
              <Activity
                className={`h-3.5 w-3.5 ${
                  hasDefinitiveLiveHeartbeat && autoPoll ? 'animate-pulse' : ''
                }`}
              />
              {pollButtonLabel}
            </button>

            <button
              type="button"
              onClick={onRefresh}
              data-testid="refresh-button"
              title="Force refresh telemetry and candlestick chart"
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                isRefreshing
                  ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200'
                  : 'border-slate-700 bg-[#121b2b] text-slate-200 hover:border-cyan-500/50 hover:text-white'
              }`}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
              {isRefreshing ? 'Refreshing...' : 'Refresh'}
            </button>
          </div>
        </div>

        {/* Workspace section navigation */}
        <nav
          className="mt-3 flex gap-1 overflow-x-auto pb-0.5"
          aria-label="Dashboard sections"
        >
          {/* A recorded run has no momentum account, so its tab would be empty. */}
          {NAV_TABS.filter((tab) => tab.id !== 'momentum' || !isRecorded).map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onTabChange(tab.id)}
                className={`whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? 'bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/40'
                    : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
