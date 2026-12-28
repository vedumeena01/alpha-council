import { useEffect, useState, type PointerEvent } from 'react';
import { fetchMomentum } from '../api/client';
import type { MomentumAccount, MomentumValue } from '../types/momentum';
import { formatInr, formatPct, pnlColorClass } from '../utils/format';

const REFRESH_MS = 15_000;
const CHECK_MS = 30 * 24 * 60 * 60 * 1000;
const ACCOUNT_COLOR = '#3987e5';
const BENCHMARK_COLOR = '#d95926';
const CARD = 'rounded-xl border border-slate-800 bg-[#0d131f] p-4';
const HEAD = 'px-3 py-2 text-left text-xs font-medium text-slate-400';
const HEAD_NUM = 'px-3 py-2 text-right text-xs font-medium text-slate-400';
const CELL = 'px-3 py-2 text-slate-200';
const CELL_NUM = 'px-3 py-2 text-right tabular-nums text-slate-200';

const STATUS: Record<string, string> = {
  STARTING: 'Starting',
  SURVEY: 'Measuring all shares',
  RANKING: 'Ranking',
  ORDERS_WAITING: 'Orders wait for the next open',
  IDLE: 'Waiting for the next rebalance',
  WAITING: 'Waiting for Dhan data',
  NO_ACCESS: 'Dhan refused the token',
  NO_CALENDAR: 'NSE calendar has ended',
  STOPPED: 'Stopped',
  OFFLINE: 'Not running',
};

function monthName(month: string): string {
  return new Date(`${month}-01T00:00:00`).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
}

function day(value: string): string {
  return new Date(`${value}T00:00:00`).toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

function ValueChart({ points }: { points: MomentumValue[] }) {
  const [active, setActive] = useState<number | null>(null);
  const width = 900;
  const height = 220;
  const right = width - 64;
  const values = points.flatMap((p) => [p.equity, p.benchmark]);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = Math.max(high - low, 1);
  const x = (i: number) => (points.length === 1 ? right / 2 : (i / (points.length - 1)) * right);
  const y = (v: number) => 14 + ((high - v) / span) * (height - 40);
  const path = (key: 'equity' | 'benchmark') =>
    points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p[key]).toFixed(1)}`).join('');
  const move = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width) return;
    const at = ((event.clientX - box.left) / box.width) * width;
    setActive(Math.min(points.length - 1, Math.max(0, Math.round((at / right) * (points.length - 1)))));
  };
  const shown = points[active ?? points.length - 1];

  return (
    <section className={CARD} aria-label="Account value over time">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-white">Value since the first purchase</h3>
        <span className="text-xs text-slate-400">{day(shown.session)}</span>
      </div>
      <ul className="mt-2 flex flex-wrap gap-5 text-sm text-slate-200">
        <li className="flex items-center gap-2">
          <span className="h-0.5 w-4" style={{ background: ACCOUNT_COLOR }} />
          This account <span className="tabular-nums">{formatInr(shown.equity)}</span>
        </li>
        <li className="flex items-center gap-2">
          <span className="h-0.5 w-4" style={{ background: BENCHMARK_COLOR }} />
          Nifty 50 fund <span className="tabular-nums">{formatInr(shown.benchmark)}</span>
        </li>
      </ul>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="mt-3 w-full touch-pan-y"
        role="img"
        aria-label={`This account ${formatInr(shown.equity)}, Nifty 50 fund ${formatInr(shown.benchmark)}`}
        onPointerMove={move}
        onPointerLeave={() => setActive(null)}
      >
        {[high, (high + low) / 2, low].map((v) => (
          <g key={v}>
            <line x1={0} x2={right} y1={y(v)} y2={y(v)} stroke="#1e293b" />
            <text x={right + 8} y={y(v) + 4} fontSize="12" fill="#94a3b8">
              {Math.round(v / 100) / 10}k
            </text>
          </g>
        ))}
        <path d={path('benchmark')} fill="none" stroke={BENCHMARK_COLOR} strokeWidth="2" strokeLinejoin="round" />
        <path d={path('equity')} fill="none" stroke={ACCOUNT_COLOR} strokeWidth="2" strokeLinejoin="round" />
        {(active !== null || points.length === 1) && (
          <g>
            <line x1={x(active ?? 0)} x2={x(active ?? 0)} y1={8} y2={height - 26} stroke="#475569" />
            <circle cx={x(active ?? 0)} cy={y(shown.benchmark)} r="4" fill={BENCHMARK_COLOR} stroke="#0d131f" strokeWidth="2" />
            <circle cx={x(active ?? 0)} cy={y(shown.equity)} r="4" fill={ACCOUNT_COLOR} stroke="#0d131f" strokeWidth="2" />
          </g>
        )}
        <text x={0} y={height - 6} fontSize="12" fill="#94a3b8">{day(points[0].session)}</text>
        {points.length > 1 && (
          <text x={right} y={height - 6} fontSize="12" fill="#94a3b8" textAnchor="end">
            {day(points[points.length - 1].session)}
          </text>
        )}
      </svg>
    </section>
  );
}

export function MomentumPanel() {
  const [account, setAccount] = useState<MomentumAccount | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const load = () =>
      fetchMomentum(controller.signal)
        .then((result) => {
          setAccount(result.data);
          setError(null);
        })
        .catch((reason: Error) => {
          if (reason.name !== 'AbortError') setError(reason.message);
        });
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, []);

  if (!account) {
    return (
      <p className={`${CARD} text-sm text-slate-300`}>
        {error ? `The momentum account could not be read. ${error}` : 'Loading the momentum account…'}
      </p>
    );
  }

  const { study, decision } = account;
  const curve = account.curve ?? [];
  const holdings = account.holdings ?? [];
  const trades = account.trades ?? [];
  const events = account.events ?? [];
  const latest = account.session ? Date.parse(account.session) : 0;
  const checks = events.filter(
    (event) => event.check && (!event.session || latest - Date.parse(event.session) <= CHECK_MS)
  );
  const change = ((account.equity_inr ?? account.starting_capital_inr) / account.starting_capital_inr - 1) * 100;
  const benchmarkChange = account.benchmark_inr
    ? (account.benchmark_inr / account.starting_capital_inr - 1) * 100
    : null;

  return (
    <div className="space-y-5" data-testid="momentum-panel">
      <section className={CARD}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">Momentum account</h2>
            <p className="mt-1 max-w-3xl text-sm leading-relaxed text-slate-300">
              A separate {formatInr(account.starting_capital_inr)} of virtual money. Once a month it buys the 10
              strongest of the 200 most traded NSE shares, and sells a share when it leaves the best 20. It has no
              stop loss.
            </p>
          </div>
          <span className="rounded-md bg-slate-800 px-2.5 py-1 text-xs text-slate-200" data-testid="momentum-status">
            {account.started ? (STATUS[account.status ?? ''] ?? account.status) : 'Not started'}
          </span>
        </div>
        {account.detail && <p className="mt-2 text-sm text-slate-400">{account.detail}</p>}
        <p
          className="mt-3 rounded-lg border border-amber-500/40 bg-amber-950/25 px-3 py-2 text-sm text-amber-100"
          data-testid="momentum-study"
        >
          <strong>On trial, not proven.</strong> On past prices from {study.period} this rule made{' '}
          {study.rule_year_pct}% a year against {study.benchmark_year_pct}% for the Nifty 50 fund, but its largest
          fall was {study.rule_largest_fall_pct}% against {study.benchmark_largest_fall_pct}%. It did not pass the
          test set for it in advance.
        </p>
        {error && <p className="mt-2 text-sm text-rose-300">Showing older numbers. {error}</p>}
      </section>

      {checks.length > 0 && (
        <section className="rounded-xl border border-amber-500/40 bg-[#0d131f] p-4" aria-label="Please check">
          <h3 className="text-sm font-semibold text-amber-200">Please check</h3>
          <ul className="mt-2 space-y-1 text-sm text-slate-200">
            {checks.slice(0, 5).map((event, i) => (
              <li key={i}>
                {event.session && `${day(event.session)}: `}
                {event.text}
              </li>
            ))}
          </ul>
        </section>
      )}

      {account.started && (
        <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className={CARD}>
            <dt className="text-xs text-slate-400">Account value</dt>
            <dd className="mt-1 text-xl font-semibold text-white">{formatInr(account.equity_inr)}</dd>
            <dd className={`text-sm ${pnlColorClass(change)}`}>{formatPct(change, true)} since the start</dd>
          </div>
          <div className={CARD}>
            <dt className="text-xs text-slate-400">Same money in a Nifty 50 fund</dt>
            <dd className="mt-1 text-xl font-semibold text-white">{formatInr(account.benchmark_inr)}</dd>
            <dd className="text-sm text-slate-400">
              {benchmarkChange === null ? 'Starts with the first purchase' : `${formatPct(benchmarkChange, true)} since the start`}
            </dd>
          </div>
          <div className={CARD}>
            <dt className="text-xs text-slate-400">Largest fall so far</dt>
            <dd className="mt-1 text-xl font-semibold text-white">{formatPct(account.largest_fall_pct)}</dd>
            <dd className="text-sm text-slate-400">From the highest daily value</dd>
          </div>
          <div className={CARD}>
            <dt className="text-xs text-slate-400">Closed trades</dt>
            <dd className="mt-1 text-xl font-semibold text-white">{account.closed_trades}</dd>
            <dd className="text-sm text-slate-400">
              {account.won_trades} won, {formatInr(account.realized_inr, true)} after charges
            </dd>
          </div>
        </dl>
      )}

      {curve.length > 0 && <ValueChart points={curve} />}

      {account.started && (
        <section className={CARD}>
          <h3 className="text-sm font-semibold text-white">Shares held: {holdings.length} of 10</h3>
          {holdings.length === 0 ? (
            <p className="mt-2 text-sm text-slate-400">
              The account holds only cash until its first purchase.
            </p>
          ) : (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr>
                    <th className={HEAD}>Share</th>
                    <th className={HEAD}>Bought</th>
                    <th className={HEAD_NUM}>Number</th>
                    <th className={HEAD_NUM}>Last close</th>
                    <th className={HEAD_NUM}>Value</th>
                    <th className={HEAD_NUM}>Gain or loss</th>
                  </tr>
                </thead>
                <tbody>
                  {holdings.map((h) => (
                    <tr key={h.symbol} className="border-t border-slate-800">
                      <td className={CELL}>
                        {h.symbol}
                        {h.leaving && <span className="ml-2 text-xs text-amber-300">to be sold</span>}
                      </td>
                      <td className={CELL}>{day(h.bought)}</td>
                      <td className={CELL_NUM}>{h.shares}</td>
                      <td className={CELL_NUM}>{formatInr(h.last_price)}</td>
                      <td className={CELL_NUM}>{formatInr(h.value_inr)}</td>
                      <td className={`px-3 py-2 text-right tabular-nums ${pnlColorClass(h.gain_inr)}`}>
                        {formatInr(h.gain_inr, true)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {decision && (
        <section className={CARD}>
          <h3 className="text-sm font-semibold text-white">Ranking for {monthName(decision.month)}</h3>
          <p className="mt-1 text-sm text-slate-400">
            From {decision.ranked} shares, on prices up to {day(decision.as_of)}.
            {decision.waiting && ' The orders wait for the next open.'}
            {decision.late && ' It was made after the first open of the month.'}
          </p>
          <ol className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-4">
            {decision.picks.map((pick, i) => (
              <li key={pick.symbol} className="flex justify-between gap-2 border-b border-slate-800 py-1.5">
                <span className={pick.held ? 'font-semibold text-white' : 'text-slate-300'}>
                  {i + 1}. {pick.symbol}
                  {pick.held && <span className="ml-1.5 text-xs font-normal text-slate-400">held</span>}
                </span>
                <span className="tabular-nums text-slate-400">{formatPct(pick.gain_pct, true)}</span>
              </li>
            ))}
          </ol>
          <p className="mt-2 text-xs text-slate-500">
            The percentage is the rise over 252 sessions, leaving out the latest 21. The order also depends on how
            steady the rise was.
          </p>
        </section>
      )}

      {trades.length > 0 && (
        <section className={CARD}>
          <h3 className="text-sm font-semibold text-white">Closed trades</h3>
          <div className="mt-2 max-h-96 overflow-auto">
            <table className="w-full text-sm">
              <thead>
                <tr>
                  <th className={HEAD}>Share</th>
                  <th className={HEAD}>Bought</th>
                  <th className={HEAD}>Sold</th>
                  <th className={HEAD_NUM}>Charges</th>
                  <th className={HEAD_NUM}>Result</th>
                </tr>
              </thead>
              <tbody>
                {trades.map((t) => (
                  <tr key={`${t.symbol}-${t.bought}-${t.sold}`} className="border-t border-slate-800">
                    <td className={CELL}>{t.symbol}</td>
                    <td className={CELL}>{day(t.bought)}</td>
                    <td className={CELL}>{day(t.sold)}</td>
                    <td className={CELL_NUM}>{formatInr(t.charges)}</td>
                    <td className={`px-3 py-2 text-right tabular-nums ${pnlColorClass(t.net_pnl)}`}>
                      {formatInr(t.net_pnl, true)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {events.length > 0 && (
        <section className={CARD}>
          <h3 className="text-sm font-semibold text-white">Diary</h3>
          <ul className="mt-2 max-h-72 space-y-1 overflow-auto text-sm text-slate-300">
            {events.map((event, i) => (
              <li key={i}>
                {event.session && <span className="text-slate-500">{day(event.session)} </span>}
                {event.text}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
