import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ApiClientError,
  fetchDashboardSnapshot,
  fetchSymbolChart,
} from './api/client';
import { CandlestickPanel } from './components/CandlestickPanel';
import { ConnectionAndLogsPanel } from './components/ConnectionAndLogsPanel';
import { DhanPanel } from './components/DhanPanel';
import { EnginePanel } from './components/EnginePanel';
import { EquityCurveCard } from './components/EquityCurveCard';
import { MethodPanel } from './components/MethodPanel';
import { MomentumPanel } from './components/MomentumPanel';
import { PerformancePanel } from './components/PerformancePanel';
import { PortfolioKpiGrid } from './components/PortfolioKpiGrid';
import { PositionsAndOrdersPanel } from './components/PositionsAndOrdersPanel';
import { RiskAndKillSwitchPanel } from './components/RiskAndKillSwitchPanel';
import {
  SafetyBanner,
  type FreshnessLevel,
  type NavTab,
} from './components/SafetyBanner';
import { SignalsTable } from './components/SignalsTable';
import { TradeHistoryPanel } from './components/TradeHistoryPanel';
import type {
  ConnectionStatus,
  DashboardSnapshot,
  SourceQueryMode,
  SymbolChartPayload,
} from './types/dashboard';

const POLL_INTERVAL_MS = 5000;
const MAX_REVISION_RESYNC_ATTEMPTS = 3;
const VALID_TABS: readonly NavTab[] = [
  'overview',
  'performance',
  'charts',
  'positions',
  'history',
  'risk',
  'logs',
  'momentum',
  'dhan',
  'method',
];

function initialSourceMode(): SourceQueryMode {
  if (typeof window === 'undefined') return 'auto';
  const param = new URLSearchParams(window.location.search).get('source');
  if (param === 'live' || param === 'mock' || param === 'sqlite' || param === 'auto') {
    return param;
  }
  return 'auto';
}

function initialActiveTab(): NavTab {
  if (typeof window === 'undefined') return 'overview';
  const param = new URLSearchParams(window.location.search).get('tab');
  if (param && (VALID_TABS as readonly string[]).includes(param)) {
    return param as NavTab;
  }
  return 'overview';
}

function initialSymbol(): string {
  if (typeof window === 'undefined') return 'RELIANCE';
  const param = new URLSearchParams(window.location.search).get('symbol');
  return param ? param.trim().toUpperCase() : 'RELIANCE';
}

function formatLocalTime(epochMs: number | null): string {
  if (epochMs === null) return '—';
  return new Date(epochMs).toLocaleTimeString([], {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function App() {
  const [sourceMode, setSourceMode] = useState<SourceQueryMode>(initialSourceMode);
  const [activeTab, setActiveTab] = useState<NavTab>(initialActiveTab);
  const [autoPoll, setAutoPoll] = useState(true);
  const [snapshotState, setSnapshotState] = useState<{
    data: DashboardSnapshot;
    source: SourceQueryMode;
  } | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState<string>(initialSymbol);
  const [chartData, setChartData] = useState<SymbolChartPayload | null>(null);
  const [loadingDash, setLoadingDash] = useState(true);
  const [loadingChart, setLoadingChart] = useState(false);
  const [dashError, setDashError] = useState<string | null>(null);
  const [chartError, setChartError] = useState<string | null>(null);
  const [refreshFailed, setRefreshFailed] = useState(false);
  const [lastSuccessAtMs, setLastSuccessAtMs] = useState<number | null>(null);
  const [apiLatencyMs, setApiLatencyMs] = useState<number | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Refs eliminate overlapping polling/manual/symbol-switch races and enforce atomic revision sync.
  const inFlightControllerRef = useRef<AbortController | null>(null);
  const symbolAbortRef = useRef<AbortController | null>(null);
  const refreshSeqRef = useRef(0);
  const chartEpochRef = useRef(0);
  const snapshotRef = useRef<DashboardSnapshot | null>(null);
  const sourceChangedRef = useRef(false);
  const selectedSymbolRef = useRef(selectedSymbol);

  // After a source switch the old numbers stay on screen until the new source answers.
  const sourceChanged = snapshotState !== null && snapshotState.source !== sourceMode;
  const isStale = refreshFailed || sourceChanged;
  snapshotRef.current = snapshotState?.data ?? null;
  sourceChangedRef.current = sourceChanged;
  selectedSymbolRef.current = selectedSymbol;

  // Persist tab, selected symbol, and source mode in URL across Ctrl+R / Ctrl+Shift+R reloads.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const url = new URL(window.location.href);
    url.searchParams.set('source', sourceMode);
    url.searchParams.set('tab', activeTab);
    if (selectedSymbol) {
      url.searchParams.set('symbol', selectedSymbol);
    }
    const nextRelative = `${url.pathname}${url.search}${url.hash}`;
    const currentRelative = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (nextRelative !== currentRelative) {
      window.history.replaceState(null, '', nextRelative);
    }
  }, [sourceMode, activeTab, selectedSymbol]);

  // 1-second clock tick for live freshness age calculation
  useEffect(() => {
    const ticker = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(ticker);
  }, []);

  const refreshAll = useCallback(
    async (reason: 'init' | 'manual' | 'poll' | 'source') => {
      // Skip automatic poll tick if a refresh cycle or symbol-switch chart request is active.
      if (
        reason === 'poll' &&
        (inFlightControllerRef.current !== null || symbolAbortRef.current !== null)
      ) {
        return;
      }

      // Cancel any in-flight refresh cycle and any standalone symbol-switch chart fetch.
      inFlightControllerRef.current?.abort();
      symbolAbortRef.current?.abort();

      const controller = new AbortController();
      inFlightControllerRef.current = controller;
      const seq = ++refreshSeqRef.current;
      const requestedSource = sourceMode;

      setLoadingDash(true);

      try {
        let syncedDash: DashboardSnapshot | null = null;
        let syncedChart: SymbolChartPayload | null = null;
        let syncedTargetSymbol = '';
        let totalLatency = 0;
        let lastSyncError: string | null = null;

        for (let revAttempt = 0; revAttempt < MAX_REVISION_RESYNC_ATTEMPTS; revAttempt++) {
          const dashRes = await fetchDashboardSnapshot(requestedSource, controller.signal);
          if (seq !== refreshSeqRef.current || controller.signal.aborted) {
            return;
          }

          // Strict explicit-mock boundary: never accept mock payload unless sourceMode === 'mock'.
          if (requestedSource !== 'mock' && dashRes.data.safety.is_mock) {
            throw new Error(
              'Unexpected mock payload returned without explicit Mock Preview selection; retaining real state as STALE.'
            );
          }

          const available = dashRes.data.charts_available;
          const currentSym = selectedSymbolRef.current;
          const targetSymbol =
            available.length === 0
              ? ''
              : available.includes(currentSym)
                ? currentSym
                : (dashRes.data.default_chart_symbol ?? available[0] ?? currentSym);

          totalLatency = dashRes.latencyMs;

          if (!targetSymbol) {
            // No chart required (e.g. DISCONNECTED or unverified fingerprint mismatch).
            syncedDash = dashRes.data;
            syncedChart = null;
            syncedTargetSymbol = '';
            lastSyncError = null;
            break;
          }

          const expectedRev = dashRes.data.connection.checkpoint_revision;
          if (!expectedRev) {
            lastSyncError = 'Dashboard snapshot missing checkpoint_revision for chart sync';
            if (revAttempt < MAX_REVISION_RESYNC_ATTEMPTS - 1) {
              continue;
            }
            break;
          }

          const epochAtChartStart = chartEpochRef.current;
          setLoadingChart(true);
          try {
            const chartRes = await fetchSymbolChart(
              targetSymbol,
              requestedSource,
              controller.signal,
              expectedRev
            );
            if (
              seq !== refreshSeqRef.current ||
              controller.signal.aborted ||
              epochAtChartStart !== chartEpochRef.current ||
              (available.includes(selectedSymbolRef.current) &&
                selectedSymbolRef.current !== targetSymbol)
            ) {
              return;
            }

            // Strictly reject chart responses with missing or mismatched checkpoint_revision.
            if (
              !chartRes.data.checkpoint_revision ||
              chartRes.data.checkpoint_revision !== expectedRev
            ) {
              lastSyncError = `Rejected chart response: expected revision '${expectedRev}', received '${chartRes.data.checkpoint_revision ?? 'missing'}'`;
              if (revAttempt < MAX_REVISION_RESYNC_ATTEMPTS - 1) {
                continue;
              }
              break;
            }

            syncedDash = dashRes.data;
            syncedChart = chartRes.data;
            syncedTargetSymbol = targetSymbol;
            totalLatency += chartRes.latencyMs;
            lastSyncError = null;
            break;
          } catch (chartErr) {
            if ((chartErr as Error).name === 'AbortError') {
              return;
            }
            if (chartErr instanceof ApiClientError && chartErr.status === 409) {
              lastSyncError =
                chartErr.message ||
                'Checkpoint updated between dashboard and chart requests';
              if (revAttempt < MAX_REVISION_RESYNC_ATTEMPTS - 1) {
                continue;
              }
              break;
            }
            lastSyncError =
              (chartErr as Error).message || 'Failed to synchronize candlestick chart';
            break;
          } finally {
            if (seq === refreshSeqRef.current) {
              setLoadingChart(false);
            }
          }
        }

        if (seq !== refreshSeqRef.current || controller.signal.aborted) {
          return;
        }

        // Atomic commit: if chart synchronization failed or retries exhausted, do NOT commit
        // a partial/newer dashboard without its matching chart. Preserve the last consistent pair.
        if (!syncedDash || lastSyncError !== null) {
          const failureMessage =
            lastSyncError ??
            'Revision synchronization retries exhausted; preserving last consistent dashboard/chart pair';
          setDashError(failureMessage);
          setChartError(failureMessage);
          if (snapshotRef.current !== null) {
            setRefreshFailed(true);
          }
          return;
        }

        setSnapshotState({ data: syncedDash, source: requestedSource });
        if (syncedTargetSymbol && syncedTargetSymbol !== selectedSymbolRef.current) {
          selectedSymbolRef.current = syncedTargetSymbol;
          setSelectedSymbol(syncedTargetSymbol);
        }

        setChartData(syncedChart);
        setChartError(null);
        setDashError(null);
        setRefreshFailed(false);
        const completedAt = Date.now();
        setApiLatencyMs(totalLatency);
        setLastSuccessAtMs(completedAt);
        setNowMs(completedAt);
      } catch (err) {
        if ((err as Error).name === 'AbortError') {
          return;
        }
        if (seq === refreshSeqRef.current) {
          const message =
            (err as Error).message || 'Failed to refresh dashboard telemetry';
          setDashError(message);
          if (snapshotRef.current !== null) {
            setRefreshFailed(true);
          }
        }
      } finally {
        if (inFlightControllerRef.current === controller) {
          inFlightControllerRef.current = null;
        }
        if (seq === refreshSeqRef.current) {
          setLoadingDash(false);
          setLoadingChart(false);
        }
      }
    },
    [sourceMode]
  );

  // Initial load & source mode changes
  useEffect(() => {
    void refreshAll('source');
    return () => {
      inFlightControllerRef.current?.abort();
      symbolAbortRef.current?.abort();
    };
  }, [refreshAll]);

  // Automatic 5s non-overlapping polling
  useEffect(() => {
    if (!autoPoll) return;
    const timer = window.setInterval(() => {
      void refreshAll('poll');
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [autoPoll, refreshAll]);

  const handleSelectSymbol = useCallback(
    (sym: string) => {
      const normalized = sym.toUpperCase();
      selectedSymbolRef.current = normalized;
      setSelectedSymbol(normalized);

      // Cancel both any in-flight poll (preventing old symbol chart overwrite) and previous symbol switch.
      chartEpochRef.current += 1;
      const myEpoch = chartEpochRef.current;
      refreshSeqRef.current += 1;
      inFlightControllerRef.current?.abort();
      inFlightControllerRef.current = null;
      symbolAbortRef.current?.abort();

      if (sourceChangedRef.current) {
        void refreshAll('manual');
        return;
      }

      const activeSnapshot = snapshotRef.current;
      if (!activeSnapshot || !activeSnapshot.charts_available.includes(normalized)) {
        setLoadingDash(false);
        setLoadingChart(false);
        return;
      }

      const pinnedRevision = activeSnapshot.connection.checkpoint_revision;
      if (!pinnedRevision) {
        void refreshAll('manual');
        return;
      }

      const controller = new AbortController();
      symbolAbortRef.current = controller;
      setLoadingDash(false);
      setLoadingChart(true);
      setChartError(null);

      fetchSymbolChart(normalized, sourceMode, controller.signal, pinnedRevision)
        .then((res) => {
          if (
            myEpoch !== chartEpochRef.current ||
            controller.signal.aborted ||
            selectedSymbolRef.current !== normalized
          ) {
            return;
          }
          // Reject missing or mismatched chart revision even on HTTP 200.
          if (
            !res.data.checkpoint_revision ||
            res.data.checkpoint_revision !== pinnedRevision
          ) {
            void refreshAll('manual');
            return;
          }
          setChartData(res.data);
          setApiLatencyMs(res.latencyMs);
          setChartError(null);
        })
        .catch((err) => {
          if ((err as Error).name === 'AbortError') {
            return;
          }
          if (
            myEpoch === chartEpochRef.current &&
            err instanceof ApiClientError &&
            err.status === 409
          ) {
            // Checkpoint advanced while switching symbol; resync dashboard + selected symbol cleanly.
            void refreshAll('manual');
            return;
          }
          if (myEpoch === chartEpochRef.current) {
            setChartError(
              (err as Error).message || `Failed to load chart for ${normalized}`
            );
            setRefreshFailed(true);
          }
        })
        .finally(() => {
          if (symbolAbortRef.current === controller) {
            symbolAbortRef.current = null;
          }
          if (myEpoch === chartEpochRef.current) {
            setLoadingChart(false);
          }
        });
    },
    [sourceMode, refreshAll]
  );

  const snapshot = snapshotState?.data ?? null;

  const activeSymbols = useMemo(
    () => new Set(snapshot?.active_positions.map((p) => p.symbol) ?? []),
    [snapshot?.active_positions]
  );
  const pendingSymbols = useMemo(
    () => new Set(snapshot?.pending_orders.map((o) => o.symbol) ?? []),
    [snapshot?.pending_orders]
  );

  const freshnessAgeSec =
    lastSuccessAtMs !== null ? Math.max(0, Math.floor((nowMs - lastSuccessAtMs) / 1000)) : null;

  const freshnessLevel: FreshnessLevel = isStale
    ? 'STALE'
    : freshnessAgeSec === null
      ? 'FRESH'
      : freshnessAgeSec > 30
        ? 'STALE'
        : freshnessAgeSec > 10
          ? 'AGING'
          : 'FRESH';

  const lastRefreshTimeFormatted = formatLocalTime(lastSuccessAtMs);

  if (!snapshot && loadingDash) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#070b12] font-mono text-sm text-cyan-300">
        Connecting to Alpha Council V2 Read-Only Telemetry...
      </div>
    );
  }

  if (!snapshot) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-[#070b12] p-6 text-center">
        <h1 className="font-mono text-lg font-bold text-rose-400">
          Telemetry Connection Error
        </h1>
        <p className="max-w-md font-mono text-xs text-slate-300">
          {dashError ?? 'Unable to reach FastAPI read-only backend.'}
        </p>
        <button
          type="button"
          onClick={() => void refreshAll('manual')}
          className="rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-4 py-2 font-mono text-xs text-cyan-200 hover:bg-cyan-500/25"
        >
          Retry Connection
        </button>
      </div>
    );
  }

  // Old health fields must not look live while refreshes fail.
  const connection: ConnectionStatus = isStale
    ? {
        ...snapshot.connection,
        process_heartbeat_status:
          snapshot.connection.process_heartbeat_status === 'ALIVE'
            ? 'STALE'
            : snapshot.connection.process_heartbeat_status,
        market_data_freshness: 'UNAVAILABLE',
        feed_status: null,
        stream_state: null,
        session_open: null,
        entry_enabled: false,
        marks_fresh: false,
      }
    : snapshot.connection;
  const isMock = snapshot.safety.is_mock;
  const isDisconnected = snapshot.connection.connection_status === 'DISCONNECTED';
  const chartSymbols =
    snapshot.charts_available.length > 0
      ? snapshot.charts_available
      : snapshot.connection.symbols;

  return (
    <div className="min-h-screen bg-[#070b12] text-slate-100">
      <SafetyBanner
        safety={snapshot.safety}
        connection={connection}
        sourceMode={sourceMode}
        onSourceModeChange={setSourceMode}
        activeTab={activeTab}
        onTabChange={setActiveTab}
        autoPoll={autoPoll}
        onToggleAutoPoll={() => setAutoPoll((v) => !v)}
        onRefresh={() => void refreshAll('manual')}
        isRefreshing={loadingDash || loadingChart}
        isStale={isStale}
        freshnessLevel={freshnessLevel}
        freshnessAgeSec={freshnessAgeSec}
        lastRefreshTimeFormatted={lastRefreshTimeFormatted}
        apiLatencyMs={apiLatencyMs}
      />

      <main className="mx-auto max-w-[1600px] space-y-5 px-4 py-5">
        {isStale && (
          <div
            data-testid="stale-warning-banner"
            className="rounded-xl border border-rose-500/50 bg-rose-950/35 px-4 py-3 font-mono text-xs text-rose-100"
          >
            <strong className="text-rose-300">STALE DATA WARNING:</strong>{' '}
            {sourceChanged
              ? `These numbers are from the previous source (${snapshot.safety.mode_label}). `
              : ''}
            {refreshFailed || dashError
              ? `Latest refresh failed (${dashError ?? chartError ?? 'connection lost'}).`
              : 'Loading the selected source.'}{' '}
            Showing last consistent snapshot from{' '}
            <strong>{lastRefreshTimeFormatted}</strong>
            {freshnessAgeSec !== null ? ` (${freshnessAgeSec}s ago)` : ''}. Real data is
            preserved and will recover automatically when backend reconnects.
          </div>
        )}

        {!isStale && dashError && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-4 py-2.5 font-mono text-xs text-rose-200">
            Refresh warning: {dashError}
          </div>
        )}

        {isDisconnected && !isStale && (
          <div
            data-testid="disconnected-banner"
            className="flex flex-col gap-3 rounded-xl border border-rose-500/40 bg-rose-950/25 px-4 py-3 text-xs text-rose-100 sm:flex-row sm:items-center sm:justify-between"
          >
            <div>
              <strong className="font-mono text-rose-300">
                {sourceMode === 'live'
                  ? 'NO REAL-MARKET PAPER RUNTIME CONNECTED:'
                  : 'NO SQLITE CHECKPOINT CONNECTED:'}
              </strong>{' '}
              No initialized SQLite database was found at{' '}
              <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono">
                {snapshot.connection.sqlite_path}
              </code>
              . Automatic mock/synthetic fallback is disabled — start{' '}
              <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono">
                {sourceMode === 'live'
                  ? `python -m alphacouncil.live run --config <config.json> --db ${snapshot.connection.sqlite_path}`
                  : `python -m alphacouncil.paper_runtime --db ${snapshot.connection.sqlite_path}`}
              </code>{' '}
              or explicitly select Mock Preview.
            </div>
            <button
              type="button"
              onClick={() => setSourceMode('mock')}
              className="whitespace-nowrap rounded-lg border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 font-mono text-xs font-semibold text-amber-200 hover:bg-amber-500/25"
            >
              Switch to Mock Preview
            </button>
          </div>
        )}

        {snapshot.connection.is_replay_mode && snapshot.connection.replay_completed && !isStale && (
          <div
            data-testid="replay-completed-banner"
            className="rounded-xl border border-sky-500/40 bg-sky-950/25 px-4 py-2.5 font-mono text-xs text-sky-100"
          >
            <strong className="text-sky-300">REPLAY COMPLETED:</strong> Replay cursor
            reached {snapshot.connection.replay_cursor_index}/
            {snapshot.connection.replay_total_bars}{' '}
            {snapshot.engine?.recording ? 'sessions' : 'bars'} ({snapshot.connection.current_session}).
            The run is complete and not actively trading. The screen shows its result.
          </div>
        )}

        {snapshot.connection.market_data_error && !isStale && (
          <div
            data-testid="market-data-error-banner"
            className="rounded-xl border border-amber-500/40 bg-amber-950/25 px-4 py-2.5 font-mono text-xs text-amber-100"
          >
            <strong className="text-amber-300">MARKET DATA STATUS:</strong>{' '}
            {snapshot.connection.market_data_error}
          </div>
        )}

        {isMock && (
          <div
            className="rounded-xl border border-amber-500/40 bg-amber-950/25 px-4 py-3 text-xs text-amber-100"
            data-testid="mock-warning-banner"
          >
            <strong className="font-mono text-amber-300">MOCK DATA PREVIEW:</strong>{' '}
            This view displays clearly labeled mock preview fixtures because Mock Preview
            mode was explicitly selected. Run{' '}
            <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono">
              python -m alphacouncil.paper_runtime --db {snapshot.connection.sqlite_path} --max-sessions 91
            </code>{' '}
            and switch Source to Auto/SQLite for real synthetic paper-replay checkpoints.
          </div>
        )}

        {activeTab === 'overview' && (
          <>
            {snapshot.engine && (
              <EnginePanel
                engine={snapshot.engine}
                selectedSymbol={selectedSymbol}
                onSelectSymbol={handleSelectSymbol}
              />
            )}
            <PortfolioKpiGrid
              portfolio={snapshot.portfolio}
              killSwitch={snapshot.risk.kill_switch}
              connection={snapshot.connection}
              isMock={isMock}
            />

            <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
              <div className="xl:col-span-8">
                <CandlestickPanel
                  symbols={chartSymbols}
                  selectedSymbol={selectedSymbol}
                  onSelectSymbol={handleSelectSymbol}
                  chartData={chartData}
                  loading={loadingChart}
                  error={chartError}
                  isStale={isStale}
                  activeSymbols={activeSymbols}
                  pendingSymbols={pendingSymbols}
                />
              </div>
              <div className="space-y-4 xl:col-span-4">
                <EquityCurveCard
                  points={snapshot.portfolio.equity_curve}
                  isMock={isMock}
                />
                <RiskAndKillSwitchPanel risk={snapshot.risk} compact />
              </div>
            </div>

            <SignalsTable
              signals={snapshot.signals}
              selectedSymbol={selectedSymbol}
              onSelectSymbol={handleSelectSymbol}
              isMock={isMock}
            />

            <PositionsAndOrdersPanel
              positions={snapshot.active_positions}
              orders={snapshot.pending_orders}
              onSelectSymbol={handleSelectSymbol}
              isMock={isMock}
            />

            <TradeHistoryPanel
              trades={snapshot.trade_history}
              onSelectSymbol={handleSelectSymbol}
              isMock={isMock}
            />

            <ConnectionAndLogsPanel
              connection={connection}
              logs={snapshot.logs}
              isStale={isStale}
              freshnessLevel={freshnessLevel}
              freshnessAgeSec={freshnessAgeSec}
              lastRefreshTimeFormatted={lastRefreshTimeFormatted}
              apiLatencyMs={apiLatencyMs}
              refreshError={dashError}
            />
          </>
        )}

        {activeTab === 'performance' && (
          <PerformancePanel
            key={snapshotState?.source}
            snapshot={snapshot}
            onSelectSymbol={handleSelectSymbol}
          />
        )}

        {activeTab === 'charts' && (
          <>
            <CandlestickPanel
              symbols={chartSymbols}
              selectedSymbol={selectedSymbol}
              onSelectSymbol={handleSelectSymbol}
              chartData={chartData}
              loading={loadingChart}
              error={chartError}
              isStale={isStale}
              activeSymbols={activeSymbols}
              pendingSymbols={pendingSymbols}
            />
            <SignalsTable
              signals={snapshot.signals}
              selectedSymbol={selectedSymbol}
              onSelectSymbol={handleSelectSymbol}
              isMock={isMock}
            />
          </>
        )}

        {activeTab === 'positions' && (
          <>
            <PortfolioKpiGrid
              portfolio={snapshot.portfolio}
              killSwitch={snapshot.risk.kill_switch}
              connection={snapshot.connection}
              isMock={isMock}
            />
            <PositionsAndOrdersPanel
              positions={snapshot.active_positions}
              orders={snapshot.pending_orders}
              onSelectSymbol={handleSelectSymbol}
              isMock={isMock}
            />
          </>
        )}

        {activeTab === 'history' && (
          <>
            <EquityCurveCard
              points={snapshot.portfolio.equity_curve}
              isMock={isMock}
              wide
            />
            <TradeHistoryPanel
              trades={snapshot.trade_history}
              onSelectSymbol={handleSelectSymbol}
              isMock={isMock}
            />
          </>
        )}

        {activeTab === 'dhan' && <DhanPanel />}

        {activeTab === 'method' && <MethodPanel />}

        {activeTab === 'momentum' && <MomentumPanel />}

        {activeTab === 'risk' && <RiskAndKillSwitchPanel risk={snapshot.risk} />}

        {activeTab === 'logs' && (
          <ConnectionAndLogsPanel
            connection={connection}
            logs={snapshot.logs}
            isStale={isStale}
            freshnessLevel={freshnessLevel}
            freshnessAgeSec={freshnessAgeSec}
            lastRefreshTimeFormatted={lastRefreshTimeFormatted}
            apiLatencyMs={apiLatencyMs}
            refreshError={dashError}
          />
        )}
      </main>
    </div>
  );
}

export default App;
