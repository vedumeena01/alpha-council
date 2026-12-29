import { useMemo, useState } from 'react';
import { CheckCircle2, Database, FileText, Wifi, WifiOff } from 'lucide-react';
import type { BotActivityLog, ConnectionStatus } from '../types/dashboard';
import type { FreshnessLevel } from './SafetyBanner';

interface ConnectionAndLogsPanelProps {
  connection: ConnectionStatus;
  logs: BotActivityLog[];
  isStale?: boolean;
  freshnessLevel?: FreshnessLevel;
  freshnessAgeSec?: number | null;
  lastRefreshTimeFormatted?: string;
  apiLatencyMs?: number | null;
  refreshError?: string | null;
}

const SEVERITY_STYLE: Record<BotActivityLog['severity'], string> = {
  SUCCESS: 'bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30',
  WARN: 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40',
  CRITICAL: 'bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40',
  INFO: 'bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/30',
};

export function ConnectionAndLogsPanel({
  connection,
  logs,
  isStale = false,
  freshnessLevel = 'FRESH',
  freshnessAgeSec = null,
  lastRefreshTimeFormatted = '—',
  apiLatencyMs = null,
  refreshError = null,
}: ConnectionAndLogsPanelProps) {
  const [categoryFilter, setCategoryFilter] = useState('ALL');

  const categories = useMemo(
    () => ['ALL', ...Array.from(new Set(logs.map((l) => l.category)))],
    [logs]
  );

  const filteredLogs = useMemo(
    () =>
      categoryFilter === 'ALL'
        ? logs
        : logs.filter((l) => l.category === categoryFilter),
    [logs, categoryFilter]
  );

  const progressPct =
    connection.replay_total_bars > 0
      ? Math.min(
          100,
          Math.round(
            (connection.replay_cursor_index / connection.replay_total_bars) * 100
          )
        )
      : 0;

  const isConnected = !isStale && connection.connection_status === 'CONNECTED';
  const isMock = !isStale && connection.connection_status === 'MOCK_PREVIEW';
  const isRealMarketMode = !isMock && connection.activity_source === 'PROCESS_HEARTBEAT' && !connection.is_replay_mode;
  const badgeLabel = isStale
    ? 'RECONNECTING (STALE)'
    : isRealMarketMode
      ? `CONNECTED • ${connection.feed_status ?? connection.market_data_freshness}`
      : connection.is_replay_mode && connection.replay_completed
        ? 'CONNECTED • REPLAY COMPLETED'
        : connection.connection_status;

  const activityLabel = isStale ? 'UNAVAILABLE' : connection.checkpoint_activity;
  const ageSuffix =
    connection.checkpoint_age_seconds !== null
      ? ` (file mtime ${connection.checkpoint_age_seconds.toFixed(0)}s ago; inferred)`
      : '';

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Market Data & SQLite Connection Status */}
      <section
        className="rounded-xl border border-slate-800 bg-[#0d131f] p-4 xl:col-span-5"
        aria-label="Market Data Connection Status"
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {isStale || connection.connection_status === 'DISCONNECTED' ? (
              <WifiOff className="h-4 w-4 text-rose-400" />
            ) : (
              <Wifi className="h-4 w-4 text-emerald-400" />
            )}
            <h2 className="text-sm font-bold text-white">
              Prices &amp; Connection
            </h2>
          </div>

          <span
            data-testid="connection-status-badge"
            className={`rounded px-2 py-0.5 font-mono text-[10px] font-bold ${
              isConnected
                ? connection.replay_completed
                  ? 'bg-sky-500/20 text-sky-300 ring-1 ring-sky-500/40'
                  : 'bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40'
                : isMock
                  ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40'
                  : 'bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40'
            }`}
          >
            {badgeLabel}
          </span>
        </div>

        <div className="space-y-2.5 text-xs">
          {!isRealMarketMode ? (
            <div className="rounded-lg border border-slate-800 bg-[#090e18] p-3 font-mono">
              <div className="flex items-center justify-between text-slate-400">
                <span>
                  {connection.is_replay_mode && connection.replay_completed
                    ? 'Replay Status (REPLAY COMPLETED)'
                    : 'Replay Cursor Progress'}
                </span>
                <span className="text-cyan-300">
                  {connection.replay_cursor_index} / {connection.replay_total_bars}{' '}
                  {connection.activity_source === 'PROCESS_HEARTBEAT' ? 'sessions' : 'bars'} (
                  {progressPct}%)
                </span>
              </div>
              <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-800">
                <div
                  className={`h-full rounded-full ${
                    isStale
                      ? 'bg-rose-500'
                      : isMock
                        ? 'bg-amber-400'
                        : connection.replay_completed
                          ? 'bg-sky-400'
                          : 'bg-cyan-400'
                  }`}
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>
          ) : (
            <div
              data-testid="live-session-status-card"
              className="rounded-lg border border-slate-800 bg-[#090e18] p-3 font-mono"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-slate-300">
                <span>
                  Session:{' '}
                  <strong className={connection.session_open ? 'text-emerald-300' : 'text-amber-300'}>
                    {connection.current_session} (
                    {connection.session_open == null ? 'UNKNOWN' : connection.session_open ? 'OPEN' : 'CLOSED'})
                  </strong>
                </span>
                <span>
                  Entries:{' '}
                  <strong className={connection.entry_enabled ? 'text-emerald-300' : 'text-amber-300'}>
                    {connection.entry_enabled ? 'ENABLED' : 'GATED'}
                  </strong>{' '}
                  • Marks:{' '}
                  <strong className={connection.marks_fresh ? 'text-emerald-300' : 'text-amber-300'}>
                    {connection.marks_fresh ? 'FRESH' : 'CACHED/UNAVAILABLE'}
                  </strong>
                </span>
              </div>
              <div className="mt-1.5 text-[11px] text-slate-400">
                Stream State: <span className="text-cyan-300">{connection.stream_state ?? 'UNKNOWN'}</span>{' '}
                • Runtime ID:{' '}
                <span className="text-slate-200">{connection.runtime_instance_id ?? '—'}</span>
              </div>
            </div>
          )}

          <details>
            <summary className="cursor-pointer text-slate-400 hover:text-slate-200">Technical details</summary>
          <dl className="mt-2 grid grid-cols-1 gap-2 font-mono text-[11px] sm:grid-cols-2">
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
              <dt className="text-slate-500">API Connectivity &amp; Poll Freshness</dt>
              <dd className="mt-0.5 text-slate-200">
                {isStale ? 'UNREACHABLE' : 'REACHABLE'} • {lastRefreshTimeFormatted} (
                <span
                  className={
                    freshnessLevel === 'STALE'
                      ? 'text-rose-400'
                      : freshnessLevel === 'AGING'
                        ? 'text-amber-300'
                        : 'text-emerald-300'
                  }
                >
                  {freshnessLevel}
                  {freshnessAgeSec !== null ? ` ${freshnessAgeSec}s` : ''}
                </span>
                )
              </dd>
            </div>
            {!isRealMarketMode ? (
              <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
                <dt className="text-slate-500">Inferred Checkpoint Activity (mtime)</dt>
                <dd className="mt-0.5 text-slate-200">
                  <strong
                    className={
                      activityLabel === 'RECENTLY_UPDATED'
                        ? 'text-cyan-300'
                        : activityLabel === 'COMPLETED'
                          ? 'text-sky-300'
                          : activityLabel === 'MOCK'
                            ? 'text-amber-300'
                            : 'text-slate-300'
                    }
                  >
                    {activityLabel}
                  </strong>
                  <span className="text-slate-500">{ageSuffix}</span>
                </dd>
              </div>
            ) : (
              <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
                <dt className="text-slate-500">History As-Of &amp; Strategy Eval</dt>
                <dd className="mt-0.5 text-slate-200">
                  <strong className="text-cyan-300">{connection.history_as_of_session ?? 'Pending'}</strong>
                  {connection.last_strategy_evaluation_utc
                    ? ` (Eval: ${connection.last_strategy_evaluation_utc})`
                    : ''}
                </dd>
              </div>
            )}
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
              <dt className="text-slate-500">Process Heartbeat</dt>
              <dd className="mt-0.5 text-slate-300">
                <strong>{connection.process_heartbeat_status}</strong>
                {connection.process_heartbeat_utc
                  ? ` (${connection.process_heartbeat_utc})`
                  : connection.checkpoint_activity_inferred
                    ? ' (file mtime is inferred, not a live heartbeat)'
                    : ''}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
              <dt className="text-slate-500">Market-Data Freshness</dt>
              <dd className="mt-0.5 text-cyan-300">
                {connection.feed_status ?? connection.market_data_freshness}
              </dd>
            </div>
            {isRealMarketMode && (
              <>
                <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
                  <dt className="text-slate-500">Exchange Tick Timestamp (UTC)</dt>
                  <dd className="mt-0.5 truncate text-slate-200" data-testid="exchange-tick-utc">
                    {connection.last_market_tick_utc ?? '—'}
                  </dd>
                </div>
                <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
                  <dt className="text-slate-500">Tick Receipt Timestamp (UTC)</dt>
                  <dd className="mt-0.5 truncate text-slate-200" data-testid="receipt-tick-utc">
                    {connection.market_data_received_utc ?? '—'}
                  </dd>
                </div>
                <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5 sm:col-span-2">
                  <dt className="text-slate-500">History Receipt Timestamp (UTC)</dt>
                  <dd className="mt-0.5 truncate text-slate-300">
                    {connection.history_received_utc ?? '—'}
                  </dd>
                </div>
              </>
            )}
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
              <dt className="text-slate-500">API Latency &amp; Revision</dt>
              <dd className="mt-0.5 truncate text-sky-300" title={connection.checkpoint_revision ?? undefined}>
                {apiLatencyMs !== null ? `${apiLatencyMs} ms` : '—'} •{' '}
                {connection.checkpoint_revision ?? 'N/A'}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5">
              <dt className="text-slate-500">SQLite Checkpoint</dt>
              <dd className="mt-0.5 truncate text-slate-200" title={connection.sqlite_path}>
                <Database className="mr-1 inline h-3 w-3 text-cyan-400" />
                {connection.sqlite_path}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5 sm:col-span-2">
              <dt className="text-slate-500">SHA-256 Fingerprint</dt>
              <dd className="mt-0.5 flex items-center gap-1">
                {connection.fingerprint_verified ? (
                  <span className="text-emerald-300">
                    <CheckCircle2 className="mr-1 inline h-3 w-3" />
                    VERIFIED
                  </span>
                ) : (
                  <span className="text-amber-300">UNVERIFIED / MOCK</span>
                )}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5 sm:col-span-2">
              <dt className="text-slate-500">Market Data Feed</dt>
              <dd className="mt-0.5 text-slate-200">{connection.market_data_provider}</dd>
            </div>
            <div className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5 sm:col-span-2">
              <dt className="text-slate-500">Broker Execution Adapter</dt>
              <dd className="mt-0.5 text-emerald-300">{connection.broker_adapter_status}</dd>
            </div>
          </dl>
          </details>

          {(refreshError || connection.market_data_error) && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-2.5 font-mono text-xs text-rose-200">
              Latest sync/feed error: {refreshError ?? connection.market_data_error}
            </div>
          )}

          {connection.warnings.length > 0 && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-950/20 p-2.5 text-xs text-amber-200">
              {connection.warnings.map((w, idx) => (
                <p key={idx}>{w}</p>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* Bot Activity Logs */}
      <section
        className="rounded-xl border border-slate-800 bg-[#0d131f] p-4 xl:col-span-7"
        aria-label="Bot Activity Logs"
      >
        <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-cyan-400" />
            <h2 className="text-sm font-bold text-white">
              What the engine did ({filteredLogs.length})
            </h2>
          </div>

          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            aria-label="Filter bot activity logs"
            className="rounded-lg border border-slate-800 bg-[#090e18] px-2.5 py-1 font-mono text-xs text-slate-200 focus:border-cyan-500/60 focus:outline-none"
          >
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat === 'ALL' ? 'All Categories' : cat}
              </option>
            ))}
          </select>
        </div>

        <div className="max-h-80 space-y-2 overflow-y-auto pr-1">
          {filteredLogs.map((log) => (
            <div
              key={log.id}
              className="rounded-lg border border-slate-800/80 bg-[#090e18] p-2.5 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span
                    className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                      SEVERITY_STYLE[log.severity]
                    }`}
                  >
                    {log.category}
                  </span>
                  <span className="font-semibold text-white">{log.title}</span>
                  {log.is_mock && (
                    <span className="rounded bg-amber-500/20 px-1.5 py-0.5 font-mono text-[9px] font-bold text-amber-300">
                      MOCK
                    </span>
                  )}
                </div>
                <span className="font-mono text-[10px] text-slate-500">
                  {log.session} • {log.source}
                </span>
              </div>
              <p className="mt-1 font-mono text-[11px] text-slate-300">{log.message}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
