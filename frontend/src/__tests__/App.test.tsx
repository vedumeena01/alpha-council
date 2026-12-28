import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';
import App from '../App';
import type { DashboardSnapshot, SymbolChartPayload } from '../types/dashboard';

vi.mock('lightweight-charts', () => {
  const seriesStub = {
    setData: vi.fn(),
    createPriceLine: vi.fn(() => ({})),
    removePriceLine: vi.fn(),
    setMarkers: vi.fn(),
    priceScale: () => ({ applyOptions: vi.fn() }),
  };
  return {
    ColorType: { Solid: 'solid' },
    CrosshairMode: { Normal: 0 },
    LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 },
    createChart: vi.fn(() => ({
      addCandlestickSeries: vi.fn(() => seriesStub),
      addHistogramSeries: vi.fn(() => seriesStub),
      timeScale: () => ({ fitContent: vi.fn() }),
      subscribeCrosshairMove: vi.fn(),
      applyOptions: vi.fn(),
      remove: vi.fn(),
    })),
  };
});

function makeSnapshot(isMock: boolean): DashboardSnapshot {
  return {
    safety: {
      read_only: true,
      real_money_trading_enabled: false,
      execution_mode: isMock ? 'PAPER_TRADING_MOCK_PREVIEW' : 'SYNTHETIC_PAPER_REPLAY',
      data_source: isMock ? 'MOCK_PREVIEW' : 'SQLITE_CHECKPOINT',
      is_mock: isMock,
      is_synthetic_replay: true,
      is_simulation: true,
      mode_label: isMock
        ? 'MOCK DATA PREVIEW • PAPER TRADING ONLY'
        : 'PAPER TRADING • SYNTHETIC REPLAY',
      safety_notice: 'READ-ONLY PAPER DASHBOARD • REAL-MONEY EXECUTION PERMANENTLY DISABLED',
    },
    connection: {
      connection_status: isMock ? 'MOCK_PREVIEW' : 'CONNECTED',
      sqlite_path: 'paper_replay.sqlite3',
      sqlite_exists: !isMock,
      sqlite_read_only_mode: true,
      schema_version: isMock ? null : 1,
      fingerprint_db: isMock ? null : 'abc123',
      fingerprint_expected: isMock ? null : 'abc123',
      fingerprint_verified: !isMock,
      replay_cursor_index: 121,
      replay_total_bars: 150,
      replay_warmup_bars: 30,
      replay_completed: false,
      is_replay_mode: true,
      checkpoint_revision: isMock ? 'mock-idx110' : 'idx121-testrev',
      checkpoint_activity: isMock ? 'MOCK' : 'RECENTLY_UPDATED',
      checkpoint_activity_inferred: !isMock,
      activity_source: isMock ? 'MOCK_FIXTURE' : 'INFERRED_FILE_MTIME',
      process_heartbeat_status: 'NOT_REPORTED',
      process_heartbeat_utc: null,
      market_data_freshness: isMock ? 'MOCK_FIXTURE' : 'SYNTHETIC_REPLAY_ACTIVE',
      market_data_error: null,
      last_market_tick_utc: null,
      checkpoint_mtime_utc: isMock ? null : '2026-12-09T09:00:00Z',
      checkpoint_age_seconds: isMock ? null : 2.0,
      current_session: 'SIM-D121',
      halted_sessions: 0,
      symbols: ['RELIANCE', 'INFY'],
      market_data_provider: 'MarketDataFeed',
      broker_adapter_status: 'DISABLED (Paper Replay Runtime)',
      last_checked_utc: '2026-12-09T09:00:00Z',
      warnings: [],
      safety: {
        read_only: true,
        real_money_trading_enabled: false,
        execution_mode: isMock ? 'PAPER_TRADING_MOCK_PREVIEW' : 'SYNTHETIC_PAPER_REPLAY',
        data_source: isMock ? 'MOCK_PREVIEW' : 'SQLITE_CHECKPOINT',
        is_mock: isMock,
        is_synthetic_replay: true,
        is_simulation: true,
        mode_label: isMock
          ? 'MOCK DATA PREVIEW • PAPER TRADING ONLY'
          : 'PAPER TRADING • SYNTHETIC REPLAY',
        safety_notice: 'READ-ONLY',
      },
    },
    portfolio: {
      starting_capital_inr: 100000,
      realized_equity_inr: 101250,
      unrealized_pnl_inr: 420,
      mark_to_market_equity_inr: 101670,
      peak_equity_inr: 101250,
      deployed_notional_inr: 15000,
      current_market_exposure_inr: 15420,
      available_cash_inr: 86250,
      cash_utilization_pct: 14.81,
      gross_realized_pnl_inr: 1500,
      total_friction_inr: 250,
      net_realized_pnl_inr: 1250,
      net_total_pnl_inr: 1670,
      return_on_starting_capital_pct: 1.67,
      open_positions_count: 1,
      pending_orders_count: 1,
      closed_trades_count: 2,
      winning_trades_count: 1,
      losing_trades_count: 1,
      win_rate_pct: 50,
      profit_factor: 2.1,
      average_realized_rrr: 0.75,
      max_drawdown_pct: 0.5,
      gap_down_events_count: 0,
      total_gap_slippage_inr: 0,
      equity_curve: [
        {
          step_index: 0,
          session: 'SIM-D030',
          trade_id: 'START',
          equity_inr: 100000,
          net_pnl_inr: 0,
          drawdown_pct: 0,
        },
        {
          step_index: 1,
          session: 'SIM-D060',
          trade_id: 'SIM-TRD-001',
          equity_inr: 101250,
          net_pnl_inr: 1250,
          drawdown_pct: 0,
        },
      ],
      safety: {
        read_only: true,
        real_money_trading_enabled: false,
        execution_mode: isMock ? 'PAPER_TRADING_MOCK_PREVIEW' : 'SYNTHETIC_PAPER_REPLAY',
        data_source: isMock ? 'MOCK_PREVIEW' : 'SQLITE_CHECKPOINT',
        is_mock: isMock,
        is_synthetic_replay: true,
        is_simulation: true,
        mode_label: isMock
          ? 'MOCK DATA PREVIEW • PAPER TRADING ONLY'
          : 'PAPER TRADING • SYNTHETIC REPLAY',
        safety_notice: 'READ-ONLY',
      },
    },
    active_positions: [
      {
        trade_id: isMock ? 'MOCK-TRD-005' : 'SIM-TRD-003',
        symbol: 'RELIANCE',
        sector: 'NIFTY_ENERGY',
        entry_date: 'SIM-D118',
        entry_price: 2500,
        current_price: 2570,
        current_stop_loss: 2450,
        initial_stop_loss: 2450,
        target_price: 2625,
        shares: 6,
        entry_notional_inr: 15000,
        market_value_inr: 15420,
        unrealized_pnl_inr: 420,
        unrealized_pnl_pct: 2.8,
        allocated_risk_inr: 300,
        current_open_risk_inr: 300,
        trade_score: 7.0,
        freshness_score: 3.0,
        strength_score: 2.0,
        base_score: 2.0,
        sector_support_active: true,
        entry_bar_index: 117,
        holding_sessions: 3,
        is_risk_free_trailed: false,
        is_mock: isMock,
        is_simulation: true,
      },
    ],
    pending_orders: [
      {
        symbol: 'INFY',
        sector: 'NIFTY_IT',
        placed_date: 'SIM-D120',
        limit_price: 1780,
        current_price: 1815,
        distance_to_limit_pct: 1.93,
        stop_loss: 1745,
        target_price: 1867.5,
        planned_rrr: 2.5,
        shares: 8,
        order_notional_inr: 14240,
        trade_score: 7.0,
        freshness_score: 3.0,
        strength_score: 2.0,
        base_score: 2.0,
        sector_support_active: true,
        allocated_risk_inr: 280,
        placed_bar_idx: 119,
        expiry_bars: 15,
        sessions_remaining: 13,
        is_mock: isMock,
        is_simulation: true,
      },
    ],
    trade_history: [
      {
        trade_id: isMock ? 'MOCK-TRD-001' : 'SIM-TRD-001',
        symbol: 'RELIANCE',
        sector: 'NIFTY_ENERGY',
        entry_date: 'SIM-D040',
        entry_price: 2400,
        nominal_stop_loss: 2350,
        target_price: 2525,
        planned_rrr: 2.5,
        trade_score: 7.0,
        freshness_score: 3.0,
        strength_score: 2.0,
        base_score: 2.0,
        sector_support_active: true,
        shares: 10,
        allocated_notional: 24000,
        allocated_risk_inr: 500,
        allocated_risk_pct: 0.5,
        exit_date: 'SIM-D060',
        exit_price: 2525,
        exit_reason: 'TARGET_HIT',
        gross_pnl_inr: 1250,
        total_friction_inr: 100,
        net_pnl_inr: 1150,
        realized_rrr: 2.5,
        gap_slippage_inr: 0,
        holding_period_days: 20,
        is_simulation: true,
        simulation_environment: isMock ? 'MOCK_PREVIEW_FIXTURE' : 'CALIBRATED_STOCHASTIC_NSE',
        is_closed: true,
        is_mock: isMock,
      },
      {
        trade_id: isMock ? 'MOCK-TRD-002' : 'SIM-TRD-002',
        symbol: 'INFY',
        sector: 'NIFTY_IT',
        entry_date: 'SIM-D065',
        entry_price: 1800,
        nominal_stop_loss: 1770,
        target_price: 1875,
        planned_rrr: 2.5,
        trade_score: 6.5,
        freshness_score: 3.0,
        strength_score: 2.0,
        base_score: 1.5,
        sector_support_active: false,
        shares: 8,
        allocated_notional: 14400,
        allocated_risk_inr: 240,
        allocated_risk_pct: 0.24,
        exit_date: 'SIM-D070',
        exit_price: 1770,
        exit_reason: 'STOP_LOSS_HIT',
        gross_pnl_inr: -240,
        total_friction_inr: 60,
        net_pnl_inr: -300,
        realized_rrr: -1.0,
        gap_slippage_inr: 0,
        holding_period_days: 5,
        is_simulation: true,
        simulation_environment: isMock ? 'MOCK_PREVIEW_FIXTURE' : 'CALIBRATED_STOCHASTIC_NSE',
        is_closed: true,
        is_mock: isMock,
      },
    ],
    signals: [
      {
        symbol: 'RELIANCE',
        sector: 'NIFTY_ENERGY',
        session: 'SIM-D121',
        current_price: 2570,
        atr14: 45,
        sma20: 2520,
        trend_5d_up: true,
        signal_status: 'IN_POSITION',
        proximal_line: 2500,
        distal_line: 2450,
        stop_loss: 2450,
        target_price: 2625,
        planned_rrr: 2.5,
        trade_score: 7.0,
        freshness_score: 3.0,
        strength_score: 2.0,
        base_score: 2.0,
        sector_support_active: true,
        distance_to_entry_pct: 2.72,
        zone_type: 'DEMAND_DBR',
        base_candles_count: 2,
        departure_strength: 2,
        rationale: 'Position currently active in paper portfolio.',
        is_mock: isMock,
        is_simulation: true,
      },
    ],
    risk: {
      kill_switch: {
        status_label: 'NOMINAL',
        is_session_halted: false,
        is_strategy_frozen: false,
        intraday_hwm: 101250,
        monthly_hwm: 101250,
        current_equity: 101250,
        intraday_drawdown_pct: 0,
        intraday_halt_threshold_pct: 2.0,
        monthly_drawdown_pct: 0,
        monthly_freeze_threshold_pct: 6.0,
        halted_sessions: 0,
        action_taken: 'NOMINAL: Drawdown within limits.',
        audit_log: [],
        safety: {
          read_only: true,
          real_money_trading_enabled: false,
          execution_mode: isMock ? 'PAPER_TRADING_MOCK_PREVIEW' : 'SYNTHETIC_PAPER_REPLAY',
          data_source: isMock ? 'MOCK_PREVIEW' : 'SQLITE_CHECKPOINT',
          is_mock: isMock,
          is_synthetic_replay: true,
          is_simulation: true,
          mode_label: isMock
            ? 'MOCK DATA PREVIEW • PAPER TRADING ONLY'
            : 'PAPER TRADING • SYNTHETIC REPLAY',
          safety_notice: 'READ-ONLY',
        },
      },
      limits: {
        max_single_stock_pct: 20,
        current_max_single_stock_pct: 14.81,
        max_single_stock_symbol: 'RELIANCE',
        max_sector_pct: 30,
        current_max_sector_pct: 14.81,
        max_sector_name: 'NIFTY_ENERGY',
        max_total_open_risk_pct: 3.0,
        current_open_risk_pct: 0.3,
        remaining_open_risk_pct: 2.7,
        max_gap_stress_pct: 2.0,
        current_worst_gap_stress_pct: 0.59,
        circuit_proximity_threshold_pct: 1.5,
        min_atr_stop_multiple: 0.75,
      },
      symbol_exposures: [],
      sector_exposures: [],
      circuit_checks: [],
      earnings_windows: [],
      safety: {
        read_only: true,
        real_money_trading_enabled: false,
        execution_mode: isMock ? 'PAPER_TRADING_MOCK_PREVIEW' : 'SYNTHETIC_PAPER_REPLAY',
        data_source: isMock ? 'MOCK_PREVIEW' : 'SQLITE_CHECKPOINT',
        is_mock: isMock,
        is_synthetic_replay: true,
        is_simulation: true,
        mode_label: isMock
          ? 'MOCK DATA PREVIEW • PAPER TRADING ONLY'
          : 'PAPER TRADING • SYNTHETIC REPLAY',
        safety_notice: 'READ-ONLY',
      },
    },
    logs: [
      {
        id: 'LOG-1',
        session: 'SIM-D121',
        timestamp_iso: '2026-12-09T09:00:00Z',
        category: isMock ? 'MOCK_TELEMETRY' : 'RUNTIME',
        severity: isMock ? 'WARN' : 'INFO',
        symbol: null,
        title: isMock ? 'Mock Preview Mode' : 'Checkpoint Cursor Snapshot',
        message: 'Replay cursor at 121/150.',
        source: isMock ? 'MOCK_PREVIEW' : 'SQLITE_CHECKPOINT',
        is_mock: isMock,
      },
    ],
    default_chart_symbol: 'RELIANCE',
    charts_available: ['RELIANCE', 'INFY'],
  };
}

function makeChart(revision = 'idx121-testrev', isMock = false): SymbolChartPayload {
  return {
    symbol: 'RELIANCE',
    sector: 'NIFTY_ENERGY',
    session: 'SIM-D121',
    bars_count: 2,
    replay_cursor_index: 121,
    replay_total_bars: 150,
    replay_completed: false,
    checkpoint_revision: revision,
    fingerprint_verified: true,
    candles: [
      {
        time_index: 0,
        session: 'SIM-D120',
        open: 2520,
        high: 2560,
        low: 2510,
        close: 2550,
        volume: 1000000,
        upper_circuit: 2772,
        lower_circuit: 2268,
        atr14: 44,
        adv20: 950000,
      },
      {
        time_index: 1,
        session: 'SIM-D121',
        open: 2550,
        high: 2585,
        low: 2540,
        close: 2570,
        volume: 1120000,
        upper_circuit: 2805,
        lower_circuit: 2295,
        atr14: 45,
        adv20: 980000,
      },
    ],
    zones: [],
    active_levels: null,
    markers: [],
    warnings: [],
    safety: makeSnapshot(isMock).safety,
  };
}

describe('Alpha Council V2 Dashboard', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/');
  });

  afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState(null, '', '/');
  });

  it('renders live synthetic replay mode, filters trade history, and switches to clearly labeled mock preview', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/charts/')) {
        const isMock = url.includes('source=mock');
        return new Response(
          JSON.stringify(makeChart(isMock ? 'mock-idx110' : 'idx121-testrev', isMock)),
          { status: 200 }
        );
      }
      if (url.includes('source=mock')) {
        return new Response(JSON.stringify(makeSnapshot(true)), { status: 200 });
      }
      return new Response(JSON.stringify(makeSnapshot(false)), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('mode-badge')).toHaveTextContent(
        'PAPER TRADING • SYNTHETIC REPLAY'
      );
    });

    expect(screen.getByTestId('kill-switch-badge')).toHaveTextContent('NOMINAL');
    expect(screen.getByTestId('connection-status-badge')).toHaveTextContent('CONNECTED');
    expect(screen.getByTestId('header-connection-status')).toHaveTextContent('API: CONNECTED');
    expect(screen.getByTestId('checkpoint-activity-badge')).toHaveTextContent(
      'CKPT: RECENT (mtime)'
    );
    expect(screen.getByTestId('market-data-freshness-badge')).toHaveTextContent(
      'DATA: SYNTHETIC (ACTIVE WRITES)'
    );
    expect(screen.getByTestId('poll-toggle-button')).toHaveTextContent('POLL 5s');
    expect(screen.getByTestId('data-freshness-badge')).toHaveTextContent('FRESH');
    expect(screen.getByTestId('api-latency')).toHaveTextContent(/ms$/);
    expect(await screen.findByTestId('chart-ohlcv-readout')).toHaveTextContent(
      'RELIANCE • SIM-D121'
    );
    expect(screen.getByText('SIM-TRD-003')).toBeInTheDocument();
    expect(screen.getByText('SIM-TRD-001')).toBeInTheDocument();
    expect(screen.getByText('SIM-TRD-002')).toBeInTheDocument();

    // Filter trade history to WIN only
    fireEvent.click(screen.getByRole('button', { name: 'WIN' }));
    expect(screen.getByText('SIM-TRD-001')).toBeInTheDocument();
    expect(screen.queryByText('SIM-TRD-002')).not.toBeInTheDocument();

    // Open one trade to read how it went
    fireEvent.click(screen.getByText('SIM-TRD-001'));
    expect(screen.getByRole('list', { name: /How the .* trade went/ })).toHaveTextContent(/Signal.*Bought.*Sold.*Result/);
    fireEvent.click(screen.getByText('SIM-TRD-001'));
    expect(screen.queryByRole('list', { name: /How the .* trade went/ })).not.toBeInTheDocument();

    // Switch to Risk & Kill Switch tab and verify deep risk section renders
    fireEvent.click(screen.getByRole('button', { name: 'Risk & Kill Switch' }));
    expect(screen.getByText(/Kill Switch Record/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Terminal Overview' }));

    // Switch to Mock Preview and verify explicit mock labeling
    fireEvent.click(screen.getByRole('button', { name: 'Mock Preview' }));
    await waitFor(() => {
      expect(screen.getByTestId('mode-badge')).toHaveTextContent(
        'MOCK DATA PREVIEW • PAPER TRADING ONLY'
      );
    });
    expect(screen.getByTestId('mock-warning-banner')).toBeInTheDocument();
  });

  it('manual refresh re-fetches both dashboard and chart even when cursor is unchanged and preserves UI state', async () => {
    let dashCalls = 0;
    let chartCalls = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/charts/')) {
        chartCalls += 1;
        const sym = url.includes('/INFY') ? 'INFY' : 'RELIANCE';
        const chart = makeChart();
        chart.symbol = sym;
        return new Response(JSON.stringify(chart), { status: 200 });
      }
      dashCalls += 1;
      return new Response(JSON.stringify(makeSnapshot(false)), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await screen.findByTestId('chart-ohlcv-readout');

    fireEvent.click(screen.getByRole('tab', { name: /INFY/ }));
    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('INFY • SIM-D121');
    });
    fireEvent.click(screen.getByRole('button', { name: 'Charts & Signals' }));
    fireEvent.click(screen.getByRole('button', { name: 'SQLite' }));

    await waitFor(() => {
      expect(window.location.search).toContain('source=sqlite');
      expect(window.location.search).toContain('tab=charts');
      expect(window.location.search).toContain('symbol=INFY');
    });

    const dashBefore = dashCalls;
    const chartBefore = chartCalls;
    fireEvent.click(screen.getByTestId('refresh-button'));

    await waitFor(() => {
      expect(dashCalls).toBeGreaterThan(dashBefore);
      expect(chartCalls).toBeGreaterThan(chartBefore);
    });

    expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('INFY • SIM-D121');
    expect(window.location.search).toContain('tab=charts');
    expect(window.location.search).toContain('source=sqlite');
  });

  it('restores tab, symbol, and source from URL after reload', async () => {
    window.history.replaceState(null, '', '/?source=sqlite&tab=charts&symbol=INFY');
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/charts/INFY')) {
        const chart = makeChart();
        chart.symbol = 'INFY';
        return new Response(JSON.stringify(chart), { status: 200 });
      }
      return new Response(JSON.stringify(makeSnapshot(false)), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('INFY • SIM-D121');
    });
    expect(screen.getByText(/Trading Signals/i)).toBeInTheDocument();
  });

  it('marks data STALE on refresh failure, refuses silent mock fallback, and recovers on reconnect', async () => {
    let failMode: 'none' | 'http500' | 'silentMock' | 'badJson' = 'none';

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (failMode === 'http500') {
        return new Response(JSON.stringify({ detail: 'Simulated DB lock' }), { status: 500 });
      }
      if (failMode === 'badJson') {
        return new Response('{broken-json', { status: 200 });
      }
      if (url.includes('/api/charts/')) {
        return new Response(JSON.stringify(makeChart()), { status: 200 });
      }
      if (failMode === 'silentMock') {
        return new Response(JSON.stringify(makeSnapshot(true)), { status: 200 });
      }
      return new Response(JSON.stringify(makeSnapshot(false)), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await screen.findByTestId('chart-ohlcv-readout');
    expect(screen.getByTestId('header-connection-status')).toHaveTextContent('CONNECTED');

    // 1. Trigger HTTP 500 on refresh -> marks data STALE and retains real data
    failMode = 'http500';
    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(
      () => {
        expect(screen.getByTestId('stale-warning-banner')).toBeInTheDocument();
      },
      { timeout: 5000 }
    );
    expect(screen.getByTestId('stale-badge')).toHaveTextContent('STALE DATA');
    expect(screen.getByTestId('header-connection-status')).toHaveTextContent('RECONNECTING (STALE)');
    expect(screen.getByTestId('mode-badge')).toHaveTextContent('PAPER TRADING • SYNTHETIC REPLAY');
    expect(screen.getByText('SIM-TRD-003')).toBeInTheDocument();

    // 2. Recover on reconnect
    failMode = 'none';
    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(() => {
      expect(screen.queryByTestId('stale-warning-banner')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('header-connection-status')).toHaveTextContent('CONNECTED');
    expect(screen.getByTestId('data-freshness-badge')).toHaveTextContent('FRESH');

    // 3. Guard against silent mock fallback in auto mode
    failMode = 'silentMock';
    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(() => {
      expect(screen.getByTestId('stale-warning-banner')).toBeInTheDocument();
    });
    expect(screen.getByTestId('mode-badge')).toHaveTextContent('PAPER TRADING • SYNTHETIC REPLAY');

    // 4. Invalid JSON handling
    failMode = 'badJson';
    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(
      () => {
        expect(screen.getByTestId('stale-warning-banner')).toHaveTextContent(/Invalid JSON/i);
      },
      { timeout: 5000 }
    );
  });

  it('cancels superseded refresh requests so older slow responses cannot overwrite newer state', async () => {
    const slowResolvers: Array<(res: Response) => void> = [];
    let callNum = 0;

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/charts/')) {
        const expectedRev = new URL(url, 'http://localhost').searchParams.get('revision');
        return Promise.resolve(
          new Response(JSON.stringify(makeChart(expectedRev ?? 'idx121-testrev')), { status: 200 })
        );
      }
      callNum += 1;
      if (callNum === 1) {
        return Promise.resolve(new Response(JSON.stringify(makeSnapshot(false)), { status: 200 }));
      }
      if (callNum === 2) {
        return new Promise<Response>((resolve, reject) => {
          slowResolvers.push(resolve);
          init?.signal?.addEventListener('abort', () => {
            const err = new Error('Aborted');
            err.name = 'AbortError';
            reject(err);
          });
        });
      }
      const newer = makeSnapshot(false);
      newer.connection.replay_cursor_index = 135;
      newer.connection.current_session = 'SIM-D135';
      newer.connection.checkpoint_revision = 'idx135-newrev';
      return Promise.resolve(new Response(JSON.stringify(newer), { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await screen.findByTestId('chart-ohlcv-readout');

    // Trigger slow refresh #2, then immediately supersede with faster refresh #3
    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(() => expect(callNum).toBe(2));

    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(() => {
      expect(screen.getByText('SIM-D135')).toBeInTheDocument();
    });

    // Even if slow #2 tries to resolve later, UI must retain SIM-D135
    for (const resolveSlow of slowResolvers) {
      resolveSlow(new Response(JSON.stringify(makeSnapshot(false)), { status: 200 }));
    }
    await waitFor(() => {
      expect(screen.getByText('SIM-D135')).toBeInTheDocument();
      expect(screen.queryByText('SIM-D121')).not.toBeInTheDocument();
    });
  });

  it('displays REPLAY COMPLETED without implying active trading when cursor reaches total bars', async () => {
    const completedSnap = makeSnapshot(false);
    completedSnap.connection.replay_cursor_index = 150;
    completedSnap.connection.replay_total_bars = 150;
    completedSnap.connection.replay_completed = true;
    completedSnap.connection.checkpoint_activity = 'COMPLETED';
    completedSnap.connection.process_heartbeat_status = 'NOT_REPORTED';
    completedSnap.connection.market_data_freshness = 'REPLAY_COMPLETED';
    completedSnap.connection.current_session = 'SIM-D150';
    completedSnap.connection.checkpoint_revision = 'idx150-done';

    const completedChart = makeChart();
    completedChart.replay_cursor_index = 150;
    completedChart.replay_completed = true;
    completedChart.checkpoint_revision = 'idx150-done';

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/charts/')) {
          return new Response(JSON.stringify(completedChart), { status: 200 });
        }
        return new Response(JSON.stringify(completedSnap), { status: 200 });
      })
    );

    render(<App />);
    await screen.findByTestId('chart-ohlcv-readout');

    expect(screen.getByTestId('replay-completed-badge')).toHaveTextContent('REPLAY COMPLETED');
    expect(screen.getByTestId('replay-completed-banner')).toHaveTextContent(
      /not actively trading/i
    );
    expect(screen.getByTestId('checkpoint-activity-badge')).toHaveTextContent('CKPT: DONE');
    expect(screen.getByTestId('poll-toggle-button')).toHaveTextContent('POLL 5s (DONE)');
  });

  it('resynchronizes dashboard and chart when 409 REVISION_MISMATCH occurs between calls', async () => {
    let dashTurn = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/dashboard')) {
        dashTurn += 1;
        const snap = makeSnapshot(false);
        if (dashTurn === 1) {
          snap.connection.replay_cursor_index = 121;
          snap.connection.current_session = 'SIM-D121';
          snap.connection.checkpoint_revision = 'idx121-revA';
        } else {
          snap.connection.replay_cursor_index = 122;
          snap.connection.current_session = 'SIM-D122';
          snap.connection.checkpoint_revision = 'idx122-revB';
        }
        return new Response(JSON.stringify(snap), { status: 200 });
      }
      if (url.includes('revision=idx121-revA')) {
        return new Response(
          JSON.stringify({
            detail: 'Checkpoint updated to idx122-revB',
            error_type: 'REVISION_MISMATCH',
          }),
          { status: 409 }
        );
      }
      const chart = makeChart();
      chart.replay_cursor_index = 122;
      chart.session = 'SIM-D122';
      chart.checkpoint_revision = 'idx122-revB';
      chart.candles[1].session = 'SIM-D122';
      return new Response(JSON.stringify(chart), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('RELIANCE • SIM-D122');
    });
    expect(screen.getByText('SIM-D122')).toBeInTheDocument();
    expect(screen.queryByTestId('stale-warning-banner')).not.toBeInTheDocument();
  });

  it('prevents symbol-selection race where delayed poll chart could overwrite newly selected symbol', async () => {
    let resolveDelayedReliance: ((res: Response) => void) | null = null;
    let relChartCount = 0;

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/charts/INFY')) {
        const infyChart = makeChart();
        infyChart.symbol = 'INFY';
        return Promise.resolve(new Response(JSON.stringify(infyChart), { status: 200 }));
      }
      if (url.includes('/api/charts/RELIANCE')) {
        relChartCount += 1;
        if (relChartCount === 1) {
          return Promise.resolve(new Response(JSON.stringify(makeChart()), { status: 200 }));
        }
        return new Promise<Response>((resolve, reject) => {
          resolveDelayedReliance = resolve;
          init?.signal?.addEventListener('abort', () => {
            const err = new Error('Aborted');
            err.name = 'AbortError';
            reject(err);
          });
        });
      }
      return Promise.resolve(new Response(JSON.stringify(makeSnapshot(false)), { status: 200 }));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await screen.findByTestId('chart-ohlcv-readout');

    // Trigger manual refresh so RELIANCE chart fetch is in-flight, then switch to INFY mid-flight
    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(() => expect(relChartCount).toBe(2));

    fireEvent.click(screen.getByRole('tab', { name: /INFY/ }));
    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('INFY • SIM-D121');
    });

    if (resolveDelayedReliance) {
      (resolveDelayedReliance as (res: Response) => void)(
        new Response(JSON.stringify(makeChart()), { status: 200 })
      );
    }

    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('INFY • SIM-D121');
    });
  });

  it('does not silently fall back to mock on initial startup when backend reports DISCONNECTED', async () => {
    const discSnap = makeSnapshot(false);
    discSnap.safety.execution_mode = 'DISCONNECTED';
    discSnap.safety.data_source = 'NONE';
    discSnap.safety.is_synthetic_replay = false;
    discSnap.safety.mode_label = 'DISCONNECTED • PAPER TRADING ONLY';
    discSnap.connection.connection_status = 'DISCONNECTED';
    discSnap.connection.sqlite_exists = false;
    discSnap.connection.checkpoint_activity = 'UNAVAILABLE';
    discSnap.connection.checkpoint_activity_inferred = false;
    discSnap.connection.activity_source = 'NONE';
    discSnap.connection.process_heartbeat_status = 'OFFLINE';
    discSnap.connection.market_data_freshness = 'UNAVAILABLE';
    discSnap.connection.checkpoint_revision = null;
    discSnap.charts_available = [];
    discSnap.default_chart_symbol = null;
    discSnap.active_positions = [];
    discSnap.pending_orders = [];
    discSnap.trade_history = [];
    discSnap.signals = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/charts/')) {
        const isMock = url.includes('source=mock');
        return new Response(
          JSON.stringify(makeChart(isMock ? 'mock-idx110' : 'idx121-testrev', isMock)),
          { status: 200 }
        );
      }
      if (url.includes('source=mock')) {
        return new Response(JSON.stringify(makeSnapshot(true)), { status: 200 });
      }
      return new Response(JSON.stringify(discSnap), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('disconnected-banner')).toBeInTheDocument();
    });
    expect(screen.getByTestId('mode-badge')).toHaveTextContent('DISCONNECTED • PAPER TRADING ONLY');
    expect(screen.queryByTestId('mock-warning-banner')).not.toBeInTheDocument();

    // Explicit click switches into Mock Preview mode
    fireEvent.click(screen.getByRole('button', { name: 'Switch to Mock Preview' }));
    await waitFor(() => {
      expect(screen.getByTestId('mock-warning-banner')).toBeInTheDocument();
    });
    expect(screen.getByTestId('mode-badge')).toHaveTextContent(
      'MOCK DATA PREVIEW • PAPER TRADING ONLY'
    );
  });

  it('preserves last consistent dashboard/chart pair and marks STALE when revision retries are exhausted', async () => {
    let phase: 'initial' | 'exhaust' = 'initial';
    let dashCall = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/dashboard')) {
        dashCall += 1;
        const snap = makeSnapshot(false);
        if (phase === 'initial') {
          snap.connection.replay_cursor_index = 121;
          snap.connection.current_session = 'SIM-D121';
          snap.connection.checkpoint_revision = 'idx121-revA';
        } else {
          const idx = 121 + dashCall;
          snap.connection.replay_cursor_index = idx;
          snap.connection.current_session = `SIM-D${idx}`;
          snap.connection.checkpoint_revision = `idx${idx}-revConflict`;
        }
        return new Response(JSON.stringify(snap), { status: 200 });
      }

      if (phase === 'initial') {
        const chart = makeChart();
        chart.checkpoint_revision = 'idx121-revA';
        return new Response(JSON.stringify(chart), { status: 200 });
      }

      return new Response(
        JSON.stringify({
          detail: 'Checkpoint moved again',
          error_type: 'REVISION_MISMATCH',
        }),
        { status: 409 }
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('RELIANCE • SIM-D121');
    });

    phase = 'exhaust';
    fireEvent.click(screen.getByTestId('refresh-button'));

    await waitFor(() => {
      expect(screen.getByTestId('stale-warning-banner')).toBeInTheDocument();
    });

    // Must preserve BOTH SIM-D121 dashboard AND SIM-D121 chart (never commit SIM-D123/124/125 dashboard!)
    expect(screen.getByTestId('stale-badge')).toHaveTextContent('STALE DATA');
    expect(screen.getByTestId('chart-stale-badge')).toHaveTextContent('STALE CHART');
    expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('RELIANCE • SIM-D121');
    expect(screen.getByText('SIM-D121')).toBeInTheDocument();
    expect(screen.queryByText(/SIM-D12[2-9]/)).not.toBeInTheDocument();
  });

  it('rejects HTTP 200 chart responses with missing or mismatched checkpoint revisions', async () => {
    let phase: 'initial' | 'badChartRev' = 'initial';

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/dashboard')) {
        const snap = makeSnapshot(false);
        if (phase === 'initial') {
          snap.connection.replay_cursor_index = 121;
          snap.connection.current_session = 'SIM-D121';
          snap.connection.checkpoint_revision = 'idx121-revA';
        } else {
          snap.connection.replay_cursor_index = 122;
          snap.connection.current_session = 'SIM-D122';
          snap.connection.checkpoint_revision = 'idx122-revB';
        }
        return new Response(JSON.stringify(snap), { status: 200 });
      }

      if (phase === 'initial') {
        const chart = makeChart();
        chart.checkpoint_revision = 'idx121-revA';
        return new Response(JSON.stringify(chart), { status: 200 });
      }

      // Return HTTP 200 with missing checkpoint_revision
      const badChart = makeChart();
      badChart.replay_cursor_index = 122;
      badChart.session = 'SIM-D122';
      badChart.checkpoint_revision = null;
      return new Response(JSON.stringify(badChart), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('RELIANCE • SIM-D121');
    });

    phase = 'badChartRev';
    fireEvent.click(screen.getByTestId('refresh-button'));

    await waitFor(() => {
      expect(screen.getByTestId('stale-warning-banner')).toHaveTextContent(
        /Rejected chart response/i
      );
    });
    // Preserves consistent SIM-D121 pair
    expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent('RELIANCE • SIM-D121');
    expect(screen.getByText('SIM-D121')).toBeInTheDocument();
    expect(screen.queryByText('SIM-D122')).not.toBeInTheDocument();
  });

  it('supports real-market paper telemetry contract with process heartbeat and ISO session dates', async () => {
    const realSnap = makeSnapshot(false);
    realSnap.safety.execution_mode = 'REAL_MARKET_PAPER';
    realSnap.safety.data_source = 'REAL_MARKET_PAPER_RUNTIME';
    realSnap.safety.is_synthetic_replay = false;
    realSnap.safety.mode_label = 'PAPER TRADING • REAL NSE MARKET DATA';
    realSnap.connection.is_replay_mode = false;
    realSnap.connection.replay_completed = false;
    realSnap.connection.checkpoint_revision = 'real-20261209-1';
    realSnap.connection.checkpoint_activity = 'RECENTLY_UPDATED';
    realSnap.connection.checkpoint_activity_inferred = false;
    realSnap.connection.activity_source = 'PROCESS_HEARTBEAT';
    realSnap.connection.process_heartbeat_status = 'ALIVE';
    realSnap.connection.process_heartbeat_utc = '2026-12-09T10:00:00Z';
    realSnap.connection.market_data_freshness = 'LIVE_FEED_FRESH';
    realSnap.connection.current_session = '2026-12-09';

    const realChart = makeChart();
    realChart.session = '2026-12-09';
    realChart.checkpoint_revision = 'real-20261209-1';
    realChart.candles[0].session = '2026-12-08';
    realChart.candles[1].session = '2026-12-09';

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/charts/')) {
          return new Response(JSON.stringify(realChart), { status: 200 });
        }
        return new Response(JSON.stringify(realSnap), { status: 200 });
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('chart-ohlcv-readout')).toHaveTextContent(
        'RELIANCE • 2026-12-09'
      );
    });
    expect(screen.getByTestId('process-heartbeat-badge')).toHaveTextContent('PROC: ALIVE');
    expect(screen.getByTestId('poll-toggle-button')).toHaveTextContent('LIVE 5s');
    expect(screen.queryByTestId('replay-completed-badge')).not.toBeInTheDocument();
  });

  it('switches cleanly across Real Market, SQLite Replay, and Mock Preview while surfacing live timestamps and errors', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/charts/')) {
        const isMock = url.includes('source=mock');
        const isLive = url.includes('source=live');
        if (isLive) {
          const liveChart = makeChart('live-rev-9', false);
          liveChart.safety.execution_mode = 'REAL_MARKET_PAPER';
          liveChart.safety.data_source = 'REAL_MARKET_PAPER_RUNTIME';
          liveChart.safety.is_synthetic_replay = false;
          liveChart.safety.mode_label = 'PAPER TRADING • DHAN MARKET DATA';
          liveChart.session = '2026-12-09';
          liveChart.candles[0].session = '2026-12-08';
          liveChart.candles[1].session = '2026-12-09';
          liveChart.candles[0].upper_circuit = null;
          liveChart.candles[0].lower_circuit = null;
          liveChart.candles[1].upper_circuit = null;
          liveChart.candles[1].lower_circuit = null;
          return new Response(JSON.stringify(liveChart), { status: 200 });
        }
        return new Response(
          JSON.stringify(makeChart(isMock ? 'mock-idx110' : 'idx121-testrev', isMock)),
          { status: 200 }
        );
      }

      if (url.includes('source=mock')) {
        return new Response(JSON.stringify(makeSnapshot(true)), { status: 200 });
      }

      if (url.includes('source=live')) {
        const liveSnap = makeSnapshot(false);
        liveSnap.safety.execution_mode = 'REAL_MARKET_PAPER';
        liveSnap.safety.data_source = 'REAL_MARKET_PAPER_RUNTIME';
        liveSnap.safety.is_synthetic_replay = false;
        liveSnap.safety.mode_label = 'PAPER TRADING • DHAN MARKET DATA';
        liveSnap.portfolio.marks_fresh = false;
        liveSnap.connection.is_replay_mode = false;
        liveSnap.connection.replay_completed = false;
        liveSnap.connection.checkpoint_revision = 'live-rev-9';
        liveSnap.connection.checkpoint_activity = 'IDLE_OR_PAUSED';
        liveSnap.connection.checkpoint_activity_inferred = false;
        liveSnap.connection.activity_source = 'PROCESS_HEARTBEAT';
        liveSnap.connection.process_heartbeat_status = 'STALE';
        liveSnap.connection.process_heartbeat_utc = '2026-12-09T09:59:50Z';
        liveSnap.connection.market_data_freshness = 'LIVE_FEED_STALE';
        liveSnap.connection.feed_status = 'LIVE_FEED_STALE';
        liveSnap.connection.stream_state = 'RECONNECTING';
        liveSnap.connection.market_data_error = 'stream: MarketDataUnavailable';
        liveSnap.connection.last_market_tick_utc = '2026-12-09T09:59:40Z';
        liveSnap.connection.market_data_received_utc = '2026-12-09T09:59:41Z';
        liveSnap.connection.history_as_of_session = '2026-12-08';
        liveSnap.connection.history_received_utc = '2026-12-09T03:45:02Z';
        liveSnap.connection.session_open = true;
        liveSnap.connection.entry_enabled = false;
        liveSnap.connection.marks_fresh = false;
        liveSnap.connection.current_session = '2026-12-09';
        return new Response(JSON.stringify(liveSnap), { status: 200 });
      }

      return new Response(JSON.stringify(makeSnapshot(false)), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('mode-badge')).toHaveTextContent('PAPER TRADING • SYNTHETIC REPLAY');
    });

    // Switch explicitly to Real Market Paper Trading
    fireEvent.click(screen.getByRole('button', { name: 'Real Market' }));
    await waitFor(() => {
      expect(screen.getByTestId('mode-badge')).toHaveTextContent(
        'PAPER TRADING • DHAN MARKET DATA'
      );
    });
    expect(window.location.search).toContain('source=live');
    expect(screen.getByTestId('session-gate-badge')).toHaveTextContent('SESSION: OPEN');
    expect(screen.getByTestId('process-heartbeat-badge')).toHaveTextContent('PROC: STALE');
    expect(screen.getByTestId('market-data-freshness-badge')).toHaveTextContent('DATA: FEED STALE');
    expect(screen.getByTestId('market-data-error-banner')).toHaveTextContent(
      'stream: MarketDataUnavailable'
    );
    expect(screen.getByText('CACHED MARKS')).toBeInTheDocument();

    // Verify Logs & Connection tab shows exchange vs receipt UTC timestamps and runtime session info
    fireEvent.click(screen.getByRole('button', { name: 'Logs & Connection' }));
    expect(screen.getByTestId('live-session-status-card')).toHaveTextContent('RECONNECTING');
    expect(screen.getByTestId('exchange-tick-utc')).toHaveTextContent('2026-12-09T09:59:40Z');
    expect(screen.getByTestId('receipt-tick-utc')).toHaveTextContent('2026-12-09T09:59:41Z');

    // Switch back cleanly to SQLite Synthetic Replay and then Mock Preview
    fireEvent.click(screen.getByRole('button', { name: 'SQLite' }));
    await waitFor(() => {
      expect(screen.getByTestId('mode-badge')).toHaveTextContent('PAPER TRADING • SYNTHETIC REPLAY');
    });
    expect(window.location.search).toContain('source=sqlite');

    fireEvent.click(screen.getByRole('button', { name: 'Mock Preview' }));
    await waitFor(() => {
      expect(screen.getByTestId('mode-badge')).toHaveTextContent(
        'MOCK DATA PREVIEW • PAPER TRADING ONLY'
      );
    });
    expect(window.location.search).toContain('source=mock');
  });

  it('shows recorded prices as a replay with the engine stages, and never as live', async () => {
    const snap = makeSnapshot(false);
    snap.safety.execution_mode = 'RECORDED_MARKET_REPLAY';
    snap.safety.data_source = 'RECORDED_MARKET_RUNTIME';
    snap.safety.mode_label = 'RECORDED MARKET DATA • REPLAY • PAPER ONLY';
    snap.connection.activity_source = 'PROCESS_HEARTBEAT';
    snap.connection.process_heartbeat_status = 'ALIVE';
    snap.connection.market_data_freshness = 'RECORDED_PRICES';
    snap.connection.replay_cursor_index = 5;
    snap.connection.replay_total_bars = 60;
    snap.engine = {
      session: '2026-09-01',
      strategy_version: 'abc123',
      stages: [
        { key: 'prices', label: 'Prices', value: '10/10', detail: 'stocks with a fresh price', status: 'OK' },
        { key: 'risk', label: 'Risk check', value: '1 passed', detail: '1 blocked by limits', status: 'OK' },
      ],
      decisions: [
        { symbol: 'INFY', decision: 'ORDER_PLACED', reason: 'Buy 3 shares at ₹1,000.00, stop ₹980.00, target ₹1,050.00, score 7.0/7.' },
      ],
      recording: {
        source: 'test prices', price_path: 'daily open, high, low and close',
        first_session: '2026-08-25', last_session: '2026-11-20', sessions: 60, sessions_done: 5, finished: false,
      },
    };
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) =>
      new Response(JSON.stringify(String(input).includes('/api/charts/') ? makeChart() : snap), { status: 200 })));
    window.history.replaceState(null, '', '/?source=live');

    render(<App />);
    expect(await screen.findByTestId('recording-notice')).toHaveTextContent(/not live.*day 5 of 60/i);
    expect(screen.getByTestId('engine-stage-risk')).toHaveTextContent('1 passed');
    expect(screen.getByText(/stop ₹980.00, target ₹1,050.00/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Recorded Market' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Mock Preview' })).not.toBeInTheDocument();
    expect(screen.getByTestId('poll-toggle-button')).not.toHaveTextContent('LIVE');
    expect(screen.queryByTestId('live-session-status-card')).not.toBeInTheDocument();
  });

  it('never presents the previous source or a lost connection as live', async () => {
    let liveFails = true;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const live = url.includes('source=live');
      if (live && liveFails) {
        return new Response(JSON.stringify({ detail: 'Account unreadable' }), { status: 500 });
      }
      if (url.includes('/api/charts/')) {
        return new Response(JSON.stringify(makeChart(live ? undefined : 'mock-idx110', !live)), {
          status: 200,
        });
      }
      const snap = makeSnapshot(!live);
      if (live) {
        snap.safety.execution_mode = 'REAL_MARKET_PAPER';
        snap.connection.process_heartbeat_status = 'ALIVE';
        snap.connection.market_data_freshness = 'LIVE_FEED_FRESH';
        snap.connection.session_open = true;
        snap.connection.entry_enabled = true;
      }
      return new Response(JSON.stringify(snap), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState(null, '', '/?source=mock');

    render(<App />);
    await screen.findByTestId('chart-ohlcv-readout');
    fireEvent.click(screen.getByRole('button', { name: 'Real Market' }));
    expect(screen.getByTestId('stale-warning-banner')).toHaveTextContent('previous source');
    await waitFor(
      () =>
        expect(screen.getByTestId('stale-warning-banner')).toHaveTextContent('Account unreadable'),
      { timeout: 5000 }
    );

    liveFails = false;
    fireEvent.click(screen.getByTestId('refresh-button'));
    await waitFor(() =>
      expect(screen.getByTestId('process-heartbeat-badge')).toHaveTextContent('PROC: ALIVE')
    );
    expect(screen.queryByTestId('stale-warning-banner')).not.toBeInTheDocument();
    expect(screen.getByTestId('session-gate-badge')).toHaveTextContent('SESSION: OPEN');

    liveFails = true;
    fireEvent.click(screen.getByTestId('refresh-button'));
    await screen.findByTestId('stale-warning-banner', {}, { timeout: 5000 });
    expect(screen.getByTestId('process-heartbeat-badge')).toHaveTextContent('PROC: STALE');
    expect(screen.getByTestId('session-gate-badge')).toHaveTextContent('SESSION: UNKNOWN');
    expect(screen.getByTestId('market-data-freshness-badge')).toHaveTextContent('DATA: UNAVAILABLE');
  });
});
