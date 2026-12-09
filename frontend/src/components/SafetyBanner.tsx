import {
  Activity,
  AlertTriangle,
  Database,
  Lock,
  RefreshCw,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import type { ConnectionStatus, SafetyMetadata, SourceQueryMode } from '../types/dashboard';

export type NavTab =
  | 'overview'
  | 'charts'
  | 'positions'
  | 'history'
  | 'risk'
  | 'logs';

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
}

const NAV_TABS: { id: NavTab; label: string }[] = [
  { id: 'overview', label: 'Terminal Overview' },
  { id: 'charts', label: 'Charts & Signals' },
  { id: 'positions', label: 'Positions & Orders' },
  { id: 'history', label: 'Trade History' },
  { id: 'risk', label: 'Risk & Kill Switch' },
  { id: 'logs', label: 'Logs & Connection' },
];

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
}: SafetyBannerProps) {
  const isMock = safety.is_mock;
  const isDisconnected = connection.connection_status === 'DISCONNECTED';

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#070b12]/95 backdrop-blur-md">
      {/* Persistent safety & mode ribbon */}
      <div
        className={`border-b px-4 py-1.5 text-xs font-medium ${
          isMock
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
            <span className="inline-flex items-center gap-1 rounded bg-slate-900/90 px-2 py-0.5 font-mono text-[11px] text-slate-300 ring-1 ring-slate-700">
              <Lock className="h-3 w-3 text-emerald-400" />
              READ-ONLY • NO REAL-MONEY EXECUTION
            </span>
          </div>
          <div className="flex items-center gap-3 font-mono text-[11px] text-slate-300">
            <span>
              SESSION:{' '}
              <strong className="text-white">{connection.current_session}</strong>
            </span>
            <span className="hidden sm:inline text-slate-500">|</span>
            <span className="hidden sm:inline">
              CURSOR:{' '}
              <strong className="text-cyan-300">
                {connection.replay_cursor_index}/{connection.replay_total_bars}
              </strong>
            </span>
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
                  Paper Terminal
                </span>
              </div>
              <p className="text-xs text-slate-400">
                GTF Demand/Supply • Deterministic Risk &amp; Kill Switch Monitor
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
              {(['auto', 'sqlite', 'mock'] as SourceQueryMode[]).map((mode) => {
                const active = sourceMode === mode;
                const label =
                  mode === 'auto'
                    ? 'Auto'
                    : mode === 'sqlite'
                      ? 'SQLite'
                      : 'Mock Preview';
                return (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => onSourceModeChange(mode)}
                    className={`rounded-md px-2.5 py-1 font-medium transition ${
                      active
                        ? mode === 'mock'
                          ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40'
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
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 font-mono text-xs transition ${
                autoPoll
                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                  : 'border-slate-800 bg-[#0d131f] text-slate-400 hover:text-slate-200'
              }`}
              title="Toggle 5s read-only telemetry polling"
            >
              <Activity className={`h-3.5 w-3.5 ${autoPoll ? 'animate-pulse' : ''}`} />
              {autoPoll ? 'LIVE 5s' : 'PAUSED'}
            </button>

            <button
              type="button"
              onClick={onRefresh}
              disabled={isRefreshing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#121b2b] px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-cyan-500/50 hover:text-white disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </div>

        {/* Workspace section navigation */}
        <nav
          className="mt-3 flex gap-1 overflow-x-auto pb-0.5"
          aria-label="Dashboard sections"
        >
          {NAV_TABS.map((tab) => {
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
