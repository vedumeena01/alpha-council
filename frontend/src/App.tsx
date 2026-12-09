import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fetchDashboardSnapshot, fetchSymbolChart } from './api/client';
import { CandlestickPanel } from './components/CandlestickPanel';
import { ConnectionAndLogsPanel } from './components/ConnectionAndLogsPanel';
import { EquityCurveCard } from './components/EquityCurveCard';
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
  DashboardSnapshot,
  SourceQueryMode,
  SymbolChartPayload,
} from './types/dashboard';

const POLL_INTERVAL_MS = 5000;
const VALID_TABS: readonly NavTab[] = [
  'overview',
  'charts',
  'positions',
  'history',
  'risk',
  'logs',
];

function initialSourceMode(): SourceQueryMode {
  if (typeof window === 'undefined') return 'auto';
  const param = new URLSearchParams(window.location.search).get('source');
  if (param === 'mock' || param === 'sqlite' || param === 'auto') {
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
  const [isStale, setIsStale] = useState(false);
  const [lastSuccessAtMs, setLastSuccessAtMs] = useState<number | null>(null);
  const [apiLatencyMs, setApiLatencyMs] = useState<number | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Refs prevent overlapping polling/refresh requests & stale out-of-order overwrites.
  const inFlightControllerRef = useRef<AbortController | null>(null);
  const symbolAbortRef = useRef<AbortController | null>(null);
  const refreshSeqRef = useRef(0);
  const chartSeqRef = useRef(0);
  const snapshotRef = useRef<DashboardSnapshot | null>(null);
  const selectedSymbolRef = useRef(selectedSymbol);

  snapshotRef.current = snapshotState?.data ?? null;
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
      // Skip automatic poll tick if a refresh cycle is already active.
      if (reason === 'poll' && inFlightControllerRef.current !== null) {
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
        const dashRes = await fetchDashboardSnapshot(requestedSource, controller.signal);
        if (seq !== refreshSeqRef.current || controller.signal.aborted) {
          return;
        }

        const prevSnap = snapshotRef.current;
        // Never silently fall back to mock data if real SQLite data was previously active.
        if (
          requestedSource === 'auto' &&
          prevSnap !== null &&
          !prevSnap.safety.is_mock &&
          dashRes.data.safety.is_mock
        ) {
          throw new Error(
            'SQLite checkpoint became unavailable; retaining previous live data as STALE instead of switching to mock.'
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

        let nextChart: SymbolChartPayload | null = null;
        let totalLatency = dashRes.latencyMs;
        let chartSyncError: string | null = null;

        if (targetSymbol) {
          setLoadingChart(true);
          try {
            const chartRes = await fetchSymbolChart(
              targetSymbol,
              requestedSource,
              controller.signal
            );
            if (seq !== refreshSeqRef.current || controller.signal.aborted) {
              return;
            }
            nextChart = chartRes.data;
            totalLatency += chartRes.latencyMs;
          } catch (chartErr) {
            if ((chartErr as Error).name === 'AbortError') {
              return;
            }
            chartSyncError =
              (chartErr as Error).message || 'Failed to synchronize candlestick chart';
          } finally {
            if (seq === refreshSeqRef.current) {
              setLoadingChart(false);
            }
          }
        }

        if (seq !== refreshSeqRef.current || controller.signal.aborted) {
          return;
        }

        setSnapshotState({ data: dashRes.data, source: requestedSource });
        if (targetSymbol && targetSymbol !== currentSym) {
          setSelectedSymbol(targetSymbol);
        }

        const completedAt = Date.now();
        setApiLatencyMs(totalLatency);

        if (available.length === 0) {
          setChartData(null);
          setChartError(null);
          setDashError(null);
          setIsStale(false);
          setLastSuccessAtMs(completedAt);
          setNowMs(completedAt);
        } else if (nextChart !== null) {
          setChartData(nextChart);
          setChartError(null);
          setDashError(null);
          setIsStale(false);
          setLastSuccessAtMs(completedAt);
          setNowMs(completedAt);
        } else {
          // Portfolio updated, but chart failed to sync: preserve chart if same symbol and flag STALE.
          if (targetSymbol !== currentSym) {
            setChartData(null);
          }
          setChartError(chartSyncError);
          setDashError(chartSyncError);
          setIsStale(true);
        }
      } catch (err) {
        if ((err as Error).name === 'AbortError') {
          return;
        }
        if (seq === refreshSeqRef.current) {
          const message =
            (err as Error).message || 'Failed to refresh dashboard telemetry';
          setDashError(message);
          if (snapshotRef.current !== null) {
            setIsStale(true);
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
      setSelectedSymbol(sym);
      const activeSnapshot = snapshotRef.current;
      if (!activeSnapshot || !activeSnapshot.charts_available.includes(sym)) {
        return;
      }

      symbolAbortRef.current?.abort();
      const controller = new AbortController();
      symbolAbortRef.current = controller;
      const chartSeq = ++chartSeqRef.current;

      setLoadingChart(true);
      setChartError(null);

      fetchSymbolChart(sym, sourceMode, controller.signal)
        .then((res) => {
          if (chartSeq !== chartSeqRef.current || controller.signal.aborted) {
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
          if (chartSeq === chartSeqRef.current) {
            setChartError((err as Error).message || `Failed to load chart for ${sym}`);
          }
        })
        .finally(() => {
          if (symbolAbortRef.current === controller) {
            symbolAbortRef.current = null;
          }
          if (chartSeq === chartSeqRef.current) {
            setLoadingChart(false);
          }
        });
    },
    [sourceMode]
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

  const isMock = snapshot.safety.is_mock;
  const chartSymbols =
    snapshot.charts_available.length > 0
      ? snapshot.charts_available
      : snapshot.connection.symbols;

  return (
    <div className="min-h-screen bg-[#070b12] text-slate-100">
      <SafetyBanner
        safety={snapshot.safety}
        connection={snapshot.connection}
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
            <strong className="text-rose-300">STALE DATA WARNING:</strong> Latest refresh
            failed ({dashError ?? 'connection lost'}). Showing last verified snapshot from{' '}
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

        {isMock && (
          <div
            className="rounded-xl border border-amber-500/40 bg-amber-950/25 px-4 py-3 text-xs text-amber-100"
            data-testid="mock-warning-banner"
          >
            <strong className="font-mono text-amber-300">MOCK DATA PREVIEW:</strong>{' '}
            This view displays clearly labeled mock preview fixtures because no SQLite
            checkpoint was selected or found at{' '}
            <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono">
              {snapshot.connection.sqlite_path}
            </code>
            . Run{' '}
            <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono">
              python -m alphacouncil.paper_runtime --db {snapshot.connection.sqlite_path} --max-sessions 91
            </code>{' '}
            to stream real synthetic paper-replay checkpoints.
          </div>
        )}

        {activeTab === 'overview' && (
          <>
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
              connection={snapshot.connection}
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
            />
            <TradeHistoryPanel
              trades={snapshot.trade_history}
              onSelectSymbol={handleSelectSymbol}
              isMock={isMock}
            />
          </>
        )}

        {activeTab === 'risk' && <RiskAndKillSwitchPanel risk={snapshot.risk} />}

        {activeTab === 'logs' && (
          <ConnectionAndLogsPanel
            connection={snapshot.connection}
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
