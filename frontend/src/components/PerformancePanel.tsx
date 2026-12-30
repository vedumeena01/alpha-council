import { useMemo, useState, type KeyboardEvent, type PointerEvent } from 'react';
import type { DashboardSnapshot } from '../types/dashboard';
import { formatInr, formatPct, pnlColorClass } from '../utils/format';
import {
  breakdown,
  dailyResults,
  filterTrades,
  monthOf,
  nameOf,
  tradeStats,
  usesAccountValue,
  type BreakdownRow,
  type DayResult,
  type Dimension,
  type Filters,
} from '../utils/performance';
import { TradeHistoryPanel } from './TradeHistoryPanel';

interface PerformancePanelProps {
  snapshot: DashboardSnapshot;
  onSelectSymbol: (symbol: string) => void;
}

const FILTERS: { dimension: Dimension; label: string; all: string }[] = [
  { dimension: 'month', label: 'Month', all: 'All months' },
  { dimension: 'sector', label: 'Sector', all: 'All sectors' },
  { dimension: 'symbol', label: 'Stock', all: 'All stocks' },
  { dimension: 'exit_reason', label: 'Exit', all: 'All exits' },
];
const CARD = 'rounded-xl border border-slate-800 bg-[#0d131f] p-5';
const TITLE = 'text-base font-semibold text-white';
const NOTE = 'mt-1 text-xs text-slate-400';
const MONTHS_SHOWN = 6;

const wholeRupees = (value: number) => {
  const text = Math.abs(value).toLocaleString('en-IN', { maximumFractionDigits: 0 });
  return text === '0' ? '0' : `${value > 0 ? '+' : '-'}${text}`;
};
const dayName = (date: string) =>
  monthOf(date)
    ? new Date(`${date}T00:00:00Z`).toLocaleDateString('en-GB', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      })
    : date;
const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;

export function PerformancePanel({ snapshot, onSelectSymbol }: PerformancePanelProps) {
  const [filters, setFilters] = useState<Filters>({});
  const { portfolio, trade_history: trades } = snapshot;
  const curve = portfolio.equity_curve;
  const capital = portfolio.starting_capital_inr ?? curve[0]?.equity_inr ?? 0;

  const view = useMemo(() => {
    const chosen = filterTrades(trades, filters);
    const allDays = dailyResults(trades, curve, capital, { ...filters, month: undefined });
    return {
      chosen,
      stats: tradeStats(chosen),
      allDays,
      days: dailyResults(trades, curve, capital, filters),
      wholeAccount: usesAccountValue(curve, filters),
      sectors: breakdown(trades, filters, 'sector'),
      symbols: breakdown(trades, filters, 'symbol'),
      exits: breakdown(trades, filters, 'exit_reason'),
    };
  }, [trades, curve, capital, filters]);

  const options = useMemo(() => {
    const unique = (keys: string[]) => [...new Set(keys)].filter(Boolean).sort();
    return {
      month: unique([...curve.slice(1).map((p) => p.session), ...trades.map((t) => t.exit_date)].map(monthOf)),
      sector: unique(trades.map((t) => t.sector)),
      symbol: unique(trades.map((t) => t.symbol)),
      exit_reason: unique(trades.map((t) => t.exit_reason)),
    } satisfies Record<Dimension, string[]>;
  }, [trades, curve]);

  const choose = (dimension: Dimension, key: string) =>
    setFilters((now) => ({ ...now, [dimension]: now[dimension] === key || !key ? undefined : key }));
  const active = FILTERS.filter(({ dimension }) => filters[dimension]);
  const { stats, days, wholeAccount } = view;
  const net = days.reduce((total, day) => total + day.pnl, 0);
  const savedFall = wholeAccount && !filters.month;
  const lowest = days.reduce((worst, day) => Math.max(worst, day.fall), 0);
  const result = net > 0 ? 'made' : net < 0 ? 'lost' : 'neither made nor lost money';
  const amount = net === 0 ? '' : ` ${formatInr(Math.abs(net))}`;
  const where = filters.month ? ` in ${nameOf('month', filters.month)}` : '';

  return (
    <div className="space-y-5" data-testid="performance-panel">
      <section aria-label="Result" className="pt-2">
        <h2 className="max-w-4xl text-2xl font-semibold leading-snug text-white sm:text-3xl" data-testid="result-sentence">
          {wholeAccount || stats.count > 0 ? (
            <>
              {wholeAccount ? 'The account' : stats.count === 1 ? 'This trade' : `These ${stats.count} trades`}{' '}
              <span className={pnlColorClass(net)}>
                {result}
                {amount}
              </span>
              {savedFall && capital > 0
                ? ` in ${plural(days.length, 'market day')}, ${formatPct(Math.abs(net / capital) * 100)} of its start.`
                : `${where}.`}
            </>
          ) : trades.length > 0 ? (
            'No closed trades match these filters.'
          ) : (
            'No trades have closed yet.'
          )}
        </h2>
        <p className="mt-2 max-w-3xl text-sm text-slate-400">
          {wholeAccount
            ? 'Virtual money. This is the account value at the end of each day, open trades included.'
            : 'Virtual money. This counts closed trades only, on the day each one closed.'}
        </p>
        <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 border-y border-slate-800 py-4 sm:grid-cols-3 lg:grid-cols-5">
          <Figure label="Trades with a profit" value={stats.count ? `${stats.wins} of ${stats.count}` : '—'} />
          <Figure
            label="Earned per ₹1 lost"
            value={stats.earnedPerRupeeLost === null ? '—' : formatInr(stats.earnedPerRupeeLost)}
          />
          <Figure
            label="Average result, in planned risk"
            value={stats.averageR === null ? '—' : `${stats.averageR.toFixed(2)}×`}
          />
          <Figure label="Charges and slippage" value={formatInr(stats.charges)} />
          <Figure
            label={savedFall ? 'Largest fall, within a day' : 'Largest fall at day end'}
            value={formatPct(savedFall ? portfolio.max_drawdown_pct : lowest)}
          />
        </dl>
      </section>

      <section aria-label="Filters" className="flex flex-wrap items-end gap-3">
        {FILTERS.map(({ dimension, label, all }) => (
          <label key={dimension} className="text-xs text-slate-400">
            {label}
            <select
              value={filters[dimension] ?? ''}
              onChange={(event) => setFilters((now) => ({ ...now, [dimension]: event.target.value || undefined }))}
              disabled={options[dimension].length === 0}
              className={`mt-1 block min-w-[9.5rem] rounded-lg border bg-[#0d131f] px-3 py-2 text-sm text-slate-100 focus:border-cyan-400 focus:outline-none disabled:opacity-50 ${
                filters[dimension] ? 'border-cyan-500' : 'border-slate-700'
              }`}
            >
              <option value="">{all}</option>
              {options[dimension].map((key) => (
                <option key={key} value={key}>
                  {nameOf(dimension, key)}
                </option>
              ))}
            </select>
          </label>
        ))}
        {active.length > 0 ? (
          <button
            type="button"
            onClick={() => setFilters({})}
            className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-200 hover:border-cyan-500 hover:text-white"
          >
            Clear filters
          </button>
        ) : (
          <p className="pb-2 text-sm text-slate-400">Or select a month or a bar below. Every chart follows.</p>
        )}
      </section>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <div className="space-y-5 xl:col-span-8">
          <ValueChart days={days} capital={capital} wholeAccount={wholeAccount} />
          <MonthMap
            days={view.allDays}
            selected={filters.month}
            wholeAccount={wholeAccount}
            onChoose={(month) => choose('month', month)}
          />
        </div>
        <div className="space-y-5 xl:col-span-4">
          <Bars title="By exit" dimension="exit_reason" rows={view.exits} filters={filters} onChoose={choose} />
          <Bars title="By sector" dimension="sector" rows={view.sectors} filters={filters} onChoose={choose} />
          <Bars title="By stock" dimension="symbol" rows={view.symbols} filters={filters} onChoose={choose} />
        </div>
      </div>

      <TradeHistoryPanel trades={view.chosen} onSelectSymbol={onSelectSymbol} isMock={snapshot.safety.is_mock} />
    </div>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-slate-400">{label}</dt>
      <dd className="mt-1 text-xl font-semibold tabular-nums text-white">{value}</dd>
    </div>
  );
}

function ValueChart({ days, capital, wholeAccount }: { days: DayResult[]; capital: number; wholeAccount: boolean }) {
  const [hovered, setHovered] = useState<number | null>(null);
  if (days.length < 2) {
    return (
      <section className={CARD} aria-label="Value and fall">
        <h3 className={TITLE}>Value and fall from the highest point</h3>
        <p className="py-10 text-center text-sm text-slate-400">The chart starts after two market days.</p>
      </section>
    );
  }

  const last = days.length - 1;
  const index = Math.min(hovered ?? last, last);
  const day = days[index];
  const high = Math.max(capital, ...days.map((d) => d.value));
  const low = Math.min(capital, ...days.map((d) => d.value));
  const worst = Math.max(...days.map((d) => d.fall));
  const x = (i: number) => (i / last) * 100;
  const valueY = (value: number) => 14 + ((high - value) / Math.max(high - low, 1)) * 72;
  const fallY = (fall: number) => (fall / Math.max(worst, 0.01)) * 92;
  const line = (y: (d: DayResult) => number) => days.map((d, i) => `${i ? 'L' : 'M'}${x(i)} ${y(d)}`).join('');
  const fallLine = line((d) => fallY(d.fall));

  const point = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width > 0) {
      setHovered(Math.max(0, Math.min(last, Math.round(((event.clientX - box.left) / box.width) * last))));
    }
  };
  const step = (event: KeyboardEvent) => {
    const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: last }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setHovered(Math.max(0, Math.min(last, next)));
  };

  return (
    <section className={CARD} aria-label="Value and fall">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div>
          <h3 className={TITLE}>Value and fall from the highest point</h3>
          <p className={NOTE}>
            {wholeAccount ? 'Account value at day end.' : 'The starting money plus the chosen closed trades.'}
          </p>
        </div>
        <p className="text-sm tabular-nums text-slate-300 sm:text-right" data-testid="chart-readout">
          <span className="text-slate-400">{dayName(day.date)}</span>
          <br />
          <strong className="text-white">{formatInr(day.value)}</strong>, {formatPct(day.fall)} below the highest
        </p>
      </div>

      <div
        role="slider"
        tabIndex={0}
        aria-label="Market day"
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={index}
        aria-valuetext={`${dayName(day.date)}: ${formatInr(day.value)}, ${formatPct(day.fall)} below the highest`}
        onPointerMove={point}
        onPointerDown={point}
        onPointerLeave={() => setHovered(null)}
        onKeyDown={step}
        className="relative mt-4 touch-pan-y rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
      >
        <div className="relative h-48">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="h-full w-full" aria-hidden="true">
            <line x1="0" x2="100" y1={valueY(capital)} y2={valueY(capital)} stroke="#64748b" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />
            <path d={line((d) => valueY(d.value))} fill="none" stroke="#38bdf8" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          </svg>
          <span
            className="absolute right-0 text-xs tabular-nums text-slate-300"
            // On the side of the start line that the last value is not on.
            style={days[last].value > capital ? { top: `${valueY(capital) + 1}%` } : { bottom: `${101 - valueY(capital)}%` }}
          >
            Start {formatInr(capital)}
          </span>
          <Dot left={x(index)} top={valueY(day.value)} color="#38bdf8" />
        </div>
        <div className="relative mt-3 h-28 border-t border-slate-600">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="h-full w-full" aria-hidden="true">
            <path d={`${fallLine}L100 0L0 0Z`} fill="#fb7185" fillOpacity="0.22" />
            <path d={fallLine} fill="none" stroke="#fb7185" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          </svg>
          <Dot left={x(index)} top={fallY(day.fall)} color="#fb7185" />
        </div>
        {hovered !== null && (
          <div className="pointer-events-none absolute inset-y-0 w-px bg-slate-400/60" style={{ left: `${x(index)}%` }} />
        )}
      </div>
      <div className="mt-2 flex justify-between gap-3 text-center text-xs text-slate-400">
        <span>{dayName(days[0].date)}</span>
        <span className="tabular-nums text-slate-300">Largest fall at day end {formatPct(worst)}</span>
        <span>{dayName(days[last].date)}</span>
      </div>
    </section>
  );
}

function Dot({ left, top, color }: { left: number; top: number; color: string }) {
  return (
    <span
      className="pointer-events-none absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-[#0d131f]"
      style={{ left: `${left}%`, top: `${top}%`, backgroundColor: color }}
    />
  );
}

function MonthMap({
  days,
  selected,
  wholeAccount,
  onChoose,
}: {
  days: DayResult[];
  selected?: string;
  wholeAccount: boolean;
  onChoose: (month: string) => void;
}) {
  const months = [...new Set(days.map((day) => monthOf(day.date)))].filter(Boolean);
  const shown = months.slice(-MONTHS_SHOWN);
  if (selected && months.includes(selected) && !shown.includes(selected)) shown.unshift(selected);
  const largest = Math.max(...days.map((day) => Math.abs(day.pnl)), 1);
  const shade = (pnl: number) => {
    if (pnl === 0) return '#172033';
    const alpha = 0.16 + 0.44 * (Math.abs(pnl) / largest);
    return pnl > 0 ? `rgba(16, 185, 129, ${alpha})` : `rgba(244, 63, 94, ${alpha})`;
  };

  return (
    <section className={CARD} aria-label="Profit and loss by month and day">
      <h3 className={TITLE}>Profit and loss by month and day</h3>
      <p className={NOTE}>
        In rupees. Green is a profit and red is a loss. A stronger colour is a larger amount.
        {months.length > shown.length && ` The latest ${MONTHS_SHOWN} months are shown. Choose an older one in the Month filter.`}
      </p>
      {shown.length === 0 ? (
        <p className="py-10 text-center text-sm text-slate-400">
          {days.length ? 'This replay numbers its days, so there is no calendar.' : 'No finished market days yet.'}
        </p>
      ) : (
        <div className="mt-4 grid grid-cols-1 gap-x-8 gap-y-6 md:grid-cols-2">
          {shown.map((month) => {
            const inMonth = days.filter((day) => monthOf(day.date) === month);
            const total = inMonth.reduce((sum, day) => sum + day.pnl, 0);
            const weekday = (date: string) => (new Date(`${date}T00:00:00Z`).getUTCDay() + 6) % 7;
            // NSE sometimes opens at a weekend, for example for the Diwali session.
            const columns = Math.max(5, ...inMonth.map((day) => weekday(day.date) + 1));
            const first = weekday(`${month}-01`);
            return (
              <div key={month} className={selected && selected !== month ? 'opacity-40' : ''}>
                <button
                  type="button"
                  aria-pressed={selected === month}
                  onClick={() => onChoose(month)}
                  className={`flex w-full items-baseline justify-between rounded-lg border px-3 py-2 text-left text-sm hover:border-cyan-500 ${
                    selected === month ? 'border-cyan-500' : 'border-transparent'
                  }`}
                  style={{ backgroundColor: '#172033' }}
                >
                  <span className="font-semibold text-white">{nameOf('month', month)}</span>
                  <span className={`tabular-nums font-semibold ${pnlColorClass(total)}`}>{formatInr(total, true)}</span>
                </button>
                <div className="mt-2 grid gap-1" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
                  {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].slice(0, columns).map((name) => (
                    <span key={name} className="text-center text-xs text-slate-400">
                      {name}
                    </span>
                  ))}
                  {inMonth.map((day) => {
                    const slot = first + Number(day.date.slice(8)) - 1;
                    return (
                      <div
                        key={day.date}
                        title={`${dayName(day.date)}: ${formatInr(day.pnl, true)}`}
                        className="rounded px-1 py-1 text-center text-xs tabular-nums text-slate-100"
                        style={{
                          backgroundColor: shade(day.pnl),
                          gridColumn: (slot % 7) + 1,
                          gridRow: Math.floor(slot / 7) + 2,
                        }}
                      >
                        <span className="block text-[11px] leading-4 text-slate-300">{Number(day.date.slice(8))}</span>
                        {wholeAccount || day.pnl !== 0 ? wholeRupees(day.pnl) : '\u00a0'}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

function Bars({
  title,
  dimension,
  rows,
  filters,
  onChoose,
}: {
  title: string;
  dimension: Dimension;
  rows: BreakdownRow[];
  filters: Filters;
  onChoose: (dimension: Dimension, key: string) => void;
}) {
  const gain = Math.max(0, ...rows.map((row) => row.net));
  const loss = Math.max(0, ...rows.map((row) => -row.net));
  const span = Math.max(gain + loss, 1);
  const zero = (loss / span) * 100;
  return (
    <section className={CARD} aria-label={title}>
      <h3 className={TITLE}>{title}</h3>
      <p className={NOTE}>Closed trades, after charges.</p>
      {rows.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-400">No closed trades.</p>
      ) : (
        <ul className="mt-3 space-y-1">
          {rows.map((row) => {
            const chosen = filters[dimension] === row.key;
            return (
              <li key={row.key}>
                <button
                  type="button"
                  aria-pressed={chosen}
                  onClick={() => onChoose(dimension, row.key)}
                  className={`block w-full rounded-lg border px-2 py-1.5 text-left hover:border-cyan-500 ${
                    chosen ? 'border-cyan-500 bg-slate-800/50' : 'border-transparent'
                  } ${filters[dimension] && !chosen ? 'opacity-40' : ''}`}
                >
                  <span className="flex items-baseline justify-between gap-3 text-sm">
                    <span className="truncate text-slate-100">
                      {nameOf(dimension, row.key)}{' '}
                      <span className="text-xs text-slate-400">{plural(row.trades, 'trade')}</span>
                    </span>
                    <span className={`tabular-nums ${pnlColorClass(row.net)}`}>{formatInr(row.net, true)}</span>
                  </span>
                  <span className="relative mt-1 block h-2">
                    <span className="absolute inset-y-0 w-px bg-slate-500" style={{ left: `${zero}%` }} />
                    <span
                      className={`absolute inset-y-0 ${row.net < 0 ? 'rounded-l bg-rose-400' : 'rounded-r bg-emerald-400'}`}
                      style={{
                        left: `${row.net < 0 ? zero + (row.net / span) * 100 : zero}%`,
                        width: `${(Math.abs(row.net) / span) * 100}%`,
                      }}
                    />
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
