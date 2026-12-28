import { render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { MomentumPanel } from '../components/MomentumPanel';
import type { MomentumAccount } from '../types/momentum';

const EMPTY: MomentumAccount = {
  started: false,
  starting_capital_inr: 100000,
  rule_version: 'abc',
  study: {
    period: 'January 2023 to October 2026',
    rule_year_pct: 29.8,
    benchmark_year_pct: 7.2,
    rule_largest_fall_pct: 36.1,
    benchmark_largest_fall_pct: 15.2,
    passed: false,
  },
};

const RUNNING: MomentumAccount = {
  ...EMPTY,
  started: true,
  status: 'ORDERS_WAITING',
  detail: 'The next rebalance is at the open of 01 February 2027.',
  session: '2027-01-04',
  equity_inr: 101000,
  cash_inr: 1000,
  benchmark_inr: 100500,
  largest_fall_pct: 1.25,
  curve: [
    { session: '2027-01-01', equity: 99800, cash: 1000, benchmark: 99900 },
    { session: '2027-01-04', equity: 101000, cash: 1000, benchmark: 100500 },
  ],
  holdings: [
    {
      symbol: 'LAURUSLABS', shares: 4, bought: '2027-01-01', paid_inr: 9600, last_price: 2500,
      price_date: '2027-01-04', value_inr: 10000, gain_inr: 388, leaving: true,
    },
  ],
  decision: {
    month: '2027-01', as_of: '2026-12-31', decided_at: '2027-01-01T03:00:00Z', late: false, ranked: 180,
    waiting: false, sells: ['LAURUSLABS'], picks: [{ symbol: 'LAURUSLABS', gain_pct: 120.5, held: true }],
  },
  trades: [],
  closed_trades: 0,
  won_trades: 0,
  realized_inr: 0,
  events: [{ session: '2027-01-04', text: 'CUPID: 31 shares became 155.', check: true }],
};

function answer(body: unknown, status = 200) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status })));
}

afterEach(() => vi.unstubAllGlobals());

test('says that the rule is unproven even before the account exists', async () => {
  answer(EMPTY);
  render(<MomentumPanel />);
  expect(await screen.findByTestId('momentum-status')).toHaveTextContent('Not started');
  expect(screen.getByTestId('momentum-study')).toHaveTextContent('36.1%');
  expect(screen.getByTestId('momentum-study')).toHaveTextContent('did not pass');
});

test('shows holdings, the ranking and items to check', async () => {
  answer(RUNNING);
  render(<MomentumPanel />);
  expect(await screen.findByText('Shares held: 1 of 10')).toBeInTheDocument();
  expect(screen.getByText('to be sold')).toBeInTheDocument();
  expect(screen.getByText('Ranking for January 2027')).toBeInTheDocument();
  expect(screen.getByRole('region', { name: 'Please check' })).toHaveTextContent('31 shares became 155');
  expect(screen.getByRole('img')).toHaveAccessibleName(/This account ₹1,01,000.00, Nifty 50 fund ₹1,00,500.00/);
});

test('reports an unreadable account', async () => {
  answer({ detail: 'Not found' }, 404);
  render(<MomentumPanel />);
  expect(await screen.findByText(/could not be read/)).toBeInTheDocument();
});
