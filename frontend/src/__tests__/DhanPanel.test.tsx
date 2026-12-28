import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { DhanPanel } from '../components/DhanPanel';
import type { DhanView } from '../types/dhan';

const VIEW: DhanView = {
  endpoint: 'POST /v2/super/orders',
  sent: false,
  problem: null,
  orders: ['INFY', 'SBIN'].map((symbol, i) => ({
    symbol,
    status: i ? 'EXPIRED' : 'WAITING',
    placed_at: '2026-10-05T04:00:00Z',
    body: { correlationId: `AC-20261005-${i}`, securityId: `${i + 1}00`, quantity: 19 },
  })),
  limits: [{ name: 'Order requests in a second', dhan: '10', engine: '5' }],
  connections: [{ name: 'Real orders', state: 'NOT_BUILT', detail: 'Left out on purpose.' }],
  drills: {
    at: '2026-12-28T10:00:00Z', seconds: 2.1, passed: 1, total: 2,
    drills: [
      { id: 'a', group: 'Orders', name: "The broker's answer is lost", ok: true, detail: 'Sent nothing again' },
      { id: 'b', group: 'Orders', name: 'Only part of an order is filled', ok: false, detail: 'The share count is wrong' },
    ],
  },
};

const serve = (view: DhanView) =>
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(view), { status: 200 })));

afterEach(() => vi.unstubAllGlobals());

test('shows the unsent request of the chosen order and an honest drill result', async () => {
  serve(VIEW);
  render(<DhanPanel />);
  expect(await screen.findByText('Not sent')).toBeInTheDocument();
  expect(screen.getByText(/"securityId": "100"/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'SBIN' }));
  expect(screen.getByText(/"securityId": "200"/)).toBeInTheDocument();
  expect(screen.getByText('Expired')).toBeInTheDocument();
  expect(screen.getByText('1 of 2 drills passed')).toBeInTheDocument();
  expect(screen.getByLabelText('Failed')).toBeInTheDocument();
  expect(screen.getByText('Not built')).toBeInTheDocument();
});

test('explains an empty account and drills that have not run', async () => {
  serve({ ...VIEW, orders: [], drills: null });
  render(<DhanPanel />);
  expect(await screen.findByText(/first request appears/)).toBeInTheDocument();
  expect(screen.getByText(/Not run yet/)).toBeInTheDocument();
});
