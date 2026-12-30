import { fireEvent, render, screen, within } from '@testing-library/react';
import { PerformancePanel } from '../components/PerformancePanel';
import type { DashboardSnapshot, EquityCurvePoint, TradeHistoryRecord } from '../types/dashboard';
import { breakdown, dailyResults, nameOf, tradeStats } from '../utils/performance';

const trade = (
  id: string,
  symbol: string,
  sector: string,
  exit_date: string,
  net: number,
  exit_reason = net > 0 ? 'TARGET_HIT' : 'STOP_LOSS_HIT'
) =>
  ({
    trade_id: id,
    symbol,
    sector,
    entry_date: exit_date,
    exit_date,
    exit_reason,
    net_pnl_inr: net,
    total_friction_inr: 10,
    realized_rrr: net / 100,
    entry_price: 100,
    exit_price: 100,
    shares: 1,
    is_mock: false,
  }) as TradeHistoryRecord;

const TRADES = [
  trade('T1', 'INFY', 'NIFTY_IT', '2026-09-01', -200),
  trade('T2', 'SBIN', 'NIFTY_BANK', '2026-09-02', -100),
  trade('T3', 'INFY', 'NIFTY_IT', '2026-10-01', 150),
];

const point = (session: string, equity: number, pnl: number, id = `DAY-${session}`) =>
  ({ step_index: 0, session, trade_id: id, equity_inr: equity, net_pnl_inr: pnl, drawdown_pct: 0 }) as EquityCurvePoint;

// The saved days include an open trade, so September is not the sum of its closed trades.
const CURVE = [
  point('2026-09-01', 10000, 0, 'ACCOUNT-START'),
  point('2026-09-01', 9800, -200),
  point('2026-09-02', 9750, -50),
  point('2026-10-01', 9850, 100),
];

const snapshot = (trades = TRADES, curve = CURVE) =>
  ({
    portfolio: { starting_capital_inr: 10000, max_drawdown_pct: 2.75, equity_curve: curve },
    trade_history: trades,
    safety: { is_mock: false },
  }) as unknown as DashboardSnapshot;

const sentence = () => screen.getByTestId('result-sentence').textContent;

describe('performance figures', () => {
  it('uses the account value without filters and closed trades for one stock', () => {
    expect(dailyResults(TRADES, CURVE, 10000, {}).map((d) => [d.pnl, d.value, d.fall])).toEqual([
      [-200, 9800, 2],
      [-50, 9750, 2.5],
      [100, 9850, 1.5],
    ]);
    expect(dailyResults(TRADES, CURVE, 10000, { symbol: 'SBIN' }).map((d) => [d.pnl, d.value])).toEqual([
      [0, 10000],
      [-100, 9900],
      [0, 9900],
    ]);
  });

  it('measures the fall of one month from the earlier highest value', () => {
    expect(dailyResults(TRADES, CURVE, 10000, { month: '2026-10' })).toEqual([
      { date: '2026-10-01', pnl: 100, value: 9850, fall: 1.5 },
    ]);
  });

  it('keeps every bar of the chosen chart and narrows the others', () => {
    expect(breakdown(TRADES, { symbol: 'INFY' }, 'symbol').map((row) => row.key)).toEqual(['INFY', 'SBIN']);
    expect(breakdown(TRADES, { symbol: 'INFY' }, 'sector')).toEqual([{ key: 'NIFTY_IT', net: -50, trades: 2 }]);
  });

  it('has no ratio without a loss and no average without a trade', () => {
    expect(tradeStats([TRADES[2]]).earnedPerRupeeLost).toBeNull();
    expect(tradeStats([])).toMatchObject({ count: 0, averageR: null, earnedPerRupeeLost: null });
  });

  it('orders the numbered days of the synthetic replay', () => {
    const numbered = [trade('A', 'X', 'S', 'SIM-D100', 5), trade('B', 'X', 'S', 'SIM-D99', -5)];
    expect(dailyResults(numbered, [], 1000, {}).map((d) => d.date)).toEqual(['SIM-D99', 'SIM-D100']);
  });

  it('writes names in plain words', () => {
    expect(nameOf('sector', 'NIFTY_PSU_BANK')).toBe('Nifty PSU Bank');
    expect(nameOf('exit_reason', 'STOP_LOSS_HIT')).toBe('Stop loss hit');
    expect(nameOf('month', '2026-09')).toBe('September 2026');
  });
});

describe('performance page', () => {
  it('says the loss first, and one click filters every chart', () => {
    const onSelectSymbol = vi.fn();
    render(<PerformancePanel snapshot={snapshot()} onSelectSymbol={onSelectSymbol} />);
    expect(sentence()).toBe('The account lost ₹150.00 in 3 market days, 1.50% of its start.');
    expect(screen.getByText('2.75%')).toBeInTheDocument();

    fireEvent.click(within(screen.getByRole('region', { name: 'By stock' })).getByRole('button', { name: /INFY/ }));
    expect(sentence()).toBe('These 2 trades lost ₹50.00.');
    expect(screen.getByLabelText('Stock')).toHaveValue('INFY');
    expect(within(screen.getByRole('region', { name: 'By sector' })).queryByText(/Nifty Bank/)).toBeNull();
    expect(screen.getByText('Closed Virtual Trades (2/2)')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /October 2026/ }));
    expect(sentence()).toBe('This trade made ₹150.00 in October 2026.');

    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(sentence()).toContain('The account lost ₹150.00');
  });

  it('reads out each day with the arrow keys', () => {
    render(<PerformancePanel snapshot={snapshot()} onSelectSymbol={vi.fn()} />);
    const slider = screen.getByRole('slider', { name: 'Market day' });
    fireEvent.keyDown(slider, { key: 'ArrowLeft' });
    expect(slider).toHaveAttribute('aria-valuetext', expect.stringContaining('₹9,750.00, 2.50% below'));
  });

  it('explains an empty account and a replay without dates', () => {
    const { rerender } = render(
      <PerformancePanel snapshot={snapshot([], [CURVE[0]])} onSelectSymbol={vi.fn()} />
    );
    expect(sentence()).toBe('No trades have closed yet.');
    expect(screen.getByText('No finished market days yet.')).toBeInTheDocument();

    rerender(
      <PerformancePanel
        snapshot={snapshot([trade('A', 'X', 'S', 'SIM-D99', -5), trade('B', 'X', 'S', 'SIM-D100', 5)], [])}
        onSelectSymbol={vi.fn()}
      />
    );
    expect(sentence()).toBe('These 2 trades neither made nor lost money.');
    expect(screen.getByText(/there is no calendar/)).toBeInTheDocument();
    expect(screen.getByLabelText('Month')).toBeDisabled();
  });
});
