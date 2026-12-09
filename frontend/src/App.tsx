import { useCallback, useEffect, useMemo, useState } from 'react';
import { fetchDashboardSnapshot, fetchSymbolChart } from './api/client';
import { CandlestickPanel } from './components/CandlestickPanel';
import { ConnectionAndLogsPanel } from './components/ConnectionAndLogsPanel';
import { EquityCurveCard } from './components/EquityCurveCard';
import { PortfolioKpiGrid } from './components/PortfolioKpiGrid';
import { PositionsAndOrdersPanel } from './components/PositionsAndOrdersPanel';
import { RiskAndKillSwitchPanel } from './components/RiskAndKillSwitchPanel';
import { SafetyBanner, type NavTab } from './components/SafetyBanner';
import { SignalsTable } from './components/SignalsTable';
import { TradeHistoryPanel } from './components/TradeHistoryPanel';
import type {
  DashboardSnapshot,
  SourceQueryMode,
  SymbolChartPayload,
} from './types/dashboard';

function initialSourceMode(): SourceQueryMode {
  if (typeof window === 'undefined') return 'auto';
  const param = new URLSearchParams(window.location.search).get('source');
  if (param === 'mock' || param === 'sqlite' || param === 'auto') {
    return param;
  }
  return 'auto';
}

export function App() {
  const [sourceMode, setSourceMode] = useState<SourceQueryMode>(initialSourceMode);
  const [activeTab, setActiveTab] = useState<NavTab>('overview');
  const [autoPoll, setAutoPoll] = useState(true);
  const [snapshotState, setSnapshotState] = useState<{
    data: DashboardSnapshot;
    source: SourceQueryMode;
  } | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState<string>('RELIANCE');
  const [chartData, setChartData] = useState<SymbolChartPayload | null>(null);
  const [loadingDash, setLoadingDash] = useState(true);
  const [loadingChart, setLoadingChart] = useState(false);
  const [dashError, setDashError] = useState<string | null>(null);
  const [chartError, setChartError] = useState<string | null>(null);

  const snapshot = snapshotState?.data ?? null;
  const resolvedSource = snapshotState?.source ?? sourceMode;

  const loadDashboard = useCallback(
    async (signal?: AbortSignal) => {
      setLoadingDash(true);
      setDashError(null);
      try {
        const data = await fetchDashboardSnapshot(sourceMode, signal);
        setSnapshotState({ data, source: sourceMode });
        setSelectedSymbol((prev) => {
          if (data.charts_available.includes(prev)) return prev;
          return data.default_chart_symbol ?? data.charts_available[0] ?? prev;
        });
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          setDashError((err as Error).message || 'Failed to load dashboard telemetry');
        }
      } finally {
        setLoadingDash(false);
      }
    },
    [sourceMode]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadDashboard(controller.signal);
    return () => controller.abort();
  }, [loadDashboard]);

  useEffect(() => {
    if (!autoPoll) return;
    const timer = window.setInterval(() => {
      void loadDashboard();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [autoPoll, loadDashboard]);

  const cursorKey = snapshot?.connection.replay_cursor_index ?? 0;
  const chartsCount = snapshot?.charts_available.length ?? 0;

  useEffect(() => {
    if (!selectedSymbol || chartsCount === 0) {
      setChartData(null);
      return;
    }
    const controller = new AbortController();
    setLoadingChart(true);
    setChartError(null);
    fetchSymbolChart(selectedSymbol, resolvedSource, controller.signal)
      .then((payload) => setChartData(payload))
      .catch((err) => {
        if ((err as Error).name !== 'AbortError') {
          setChartError((err as Error).message || 'Failed to load symbol chart');
        }
      })
      .finally(() => setLoadingChart(false));

    return () => controller.abort();
  }, [selectedSymbol, resolvedSource, cursorKey, chartsCount]);

  const activeSymbols = useMemo(
    () => new Set(snapshot?.active_positions.map((p) => p.symbol) ?? []),
    [snapshot?.active_positions]
  );
  const pendingSymbols = useMemo(
    () => new Set(snapshot?.pending_orders.map((o) => o.symbol) ?? []),
    [snapshot?.pending_orders]
  );

  const handleSelectSymbol = useCallback((sym: string) => {
    setSelectedSymbol(sym);
  }, []);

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
          onClick={() => void loadDashboard()}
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
        onRefresh={() => void loadDashboard()}
        isRefreshing={loadingDash}
      />

      <main className="mx-auto max-w-[1600px] space-y-5 px-4 py-5">
        {dashError && (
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

        {/* Always show KPI strip on Overview, and show section-focused layout on sub-tabs */}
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
          />
        )}
      </main>
    </div>
  );
}

export default App;
