import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';
import App from '../App';
import type { DashboardSnapshot, SymbolChartPayload } from '../types/dashboard';

vi.mock('lightweight-charts', () => {
  const seriesStub = {
    setData: vi.fn(),
    createPriceLine: vi.fn(),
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

function makeChart(): SymbolChartPayload {
  return {
    symbol: 'RELIANCE',
    sector: 'NIFTY_ENERGY',
    session: 'SIM-D121',
    bars_count: 2,
    replay_cursor_index: 121,
    replay_total_bars: 150,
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
    safety: makeSnapshot(false).safety,
  };
}

describe('Alpha Council V2 Dashboard', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders live synthetic replay mode, filters trade history, and switches to clearly labeled mock preview', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/charts/')) {
        return new Response(JSON.stringify(makeChart()), { status: 200 });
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

    // Switch to Risk & Kill Switch tab and verify deep risk section renders
    fireEvent.click(screen.getByRole('button', { name: 'Risk & Kill Switch' }));
    expect(screen.getByText(/Kill Switch Cryptographic Audit Trail/i)).toBeInTheDocument();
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
});
