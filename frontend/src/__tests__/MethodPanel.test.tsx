import { render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { MethodPanel } from '../components/MethodPanel';
import type { MethodView } from '../types/method';

const VIEW: MethodView = {
  idea: 'Fixed rules.',
  score: [{ name: 'Freshness', points: 3, detail: 'a' }, { name: 'Departure', points: 2, detail: 'b' }],
  entry: 'An order needs 6.5 points.',
  limits: [{ name: 'One stock', value: '20% of the account' }],
  data: [{ name: 'Live trades', source: 'DhanHQ', used: false, size: 'Not used yet', limit: 'Built' }],
  result: { period: '464 sessions', start: 100000, end: 93483, trades: 60, wins: 11, hold_percent: 5.8 },
};

afterEach(() => vi.unstubAllGlobals());

test('states the rules, the unused data and the loss', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(VIEW), { status: 200 })));
  render(<MethodPanel />);
  expect(await screen.findByText('out of 5')).toBeInTheDocument();
  expect(screen.getByText('Not used yet')).toBeInTheDocument();
  expect(screen.getByText(/₹1,00,000 became ₹93,483 \(-6\.5%\)/)).toBeInTheDocument();
  expect(screen.getByText(/11 of 60 trades/)).toBeInTheDocument();
});
