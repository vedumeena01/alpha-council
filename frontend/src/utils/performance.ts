import type { EquityCurvePoint, TradeHistoryRecord } from '../types/dashboard';

export type Dimension = 'month' | 'sector' | 'symbol' | 'exit_reason';
export type Filters = Partial<Record<Dimension, string>>;

export interface DayResult {
  date: string;
  pnl: number;
  value: number;
  /** Percent below the highest day-end value so far. */
  fall: number;
}

export interface BreakdownRow {
  key: string;
  net: number;
  trades: number;
}

// The synthetic replay numbers its sessions (SIM-D121), so it has days but no months.
const dayOf = (session: string) => (/^\d{4}-\d{2}-\d{2}/.test(session) ? session.slice(0, 10) : session);
export const monthOf = (session: string) => session.match(/^\d{4}-\d{2}/)?.[0] ?? '';
const round = (value: number) => Math.round(value * 100) / 100;

export function dimensionOf(trade: TradeHistoryRecord, dimension: Dimension): string {
  return dimension === 'month' ? monthOf(trade.exit_date) : trade[dimension];
}

export function filterTrades(trades: TradeHistoryRecord[], filters: Filters, except?: Dimension) {
  return trades.filter((trade) =>
    (Object.keys(filters) as Dimension[]).every(
      (dimension) =>
        dimension === except ||
        !filters[dimension] ||
        dimensionOf(trade, dimension) === filters[dimension]
    )
  );
}

/** The saved daily value covers the whole account, so it cannot be split by stock, sector or exit. */
export function usesAccountValue(curve: EquityCurvePoint[], filters: Filters): boolean {
  return (
    curve.some((point) => point.trade_id.startsWith('DAY-')) &&
    !filters.sector &&
    !filters.symbol &&
    !filters.exit_reason
  );
}

/** One row per market day. Falls are measured from the start of the account, also when one month is chosen. */
export function dailyResults(
  trades: TradeHistoryRecord[],
  curve: EquityCurvePoint[],
  startingCapital: number,
  filters: Filters
): DayResult[] {
  const days = curve.filter((point) => point.trade_id.startsWith('DAY-'));
  const byDate = new Map(days.map((point) => [dayOf(point.session), 0]));
  if (usesAccountValue(curve, filters)) {
    for (const point of days) byDate.set(dayOf(point.session), point.net_pnl_inr);
  } else {
    for (const trade of filterTrades(trades, filters, 'month')) {
      const date = dayOf(trade.exit_date);
      byDate.set(date, (byDate.get(date) ?? 0) + trade.net_pnl_inr);
    }
  }

  let value = startingCapital;
  let peak = startingCapital;
  return [...byDate]
    .sort(([a], [b]) => a.localeCompare(b, 'en', { numeric: true }))
    .map(([date, pnl]) => {
      value = round(value + pnl);
      peak = Math.max(peak, value);
      return { date, pnl: round(pnl), value, fall: peak > 0 ? round((1 - value / peak) * 100) : 0 };
    })
    .filter((day) => !filters.month || monthOf(day.date) === filters.month);
}

/** Totals for one chart. Its own filter is left out, so the other bars stay visible and can be chosen. */
export function breakdown(
  trades: TradeHistoryRecord[],
  filters: Filters,
  dimension: Dimension
): BreakdownRow[] {
  const rows = new Map<string, BreakdownRow>();
  for (const trade of filterTrades(trades, filters, dimension)) {
    const key = dimensionOf(trade, dimension);
    const row = rows.get(key) ?? { key, net: 0, trades: 0 };
    rows.set(key, { key, net: round(row.net + trade.net_pnl_inr), trades: row.trades + 1 });
  }
  return [...rows.values()].sort((a, b) => b.net - a.net);
}

export function tradeStats(trades: TradeHistoryRecord[]) {
  const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
  const wins = trades.filter((trade) => trade.net_pnl_inr > 0);
  const lost = -sum(trades.filter((trade) => trade.net_pnl_inr < 0).map((trade) => trade.net_pnl_inr));
  return {
    count: trades.length,
    wins: wins.length,
    net: round(sum(trades.map((trade) => trade.net_pnl_inr))),
    charges: round(sum(trades.map((trade) => trade.total_friction_inr))),
    earnedPerRupeeLost: lost > 0 ? sum(wins.map((trade) => trade.net_pnl_inr)) / lost : null,
    averageR: trades.length ? sum(trades.map((trade) => trade.realized_rrr)) / trades.length : null,
  };
}

const EXIT_NAMES: Record<string, string> = {
  STOP_LOSS_HIT: 'Stop loss hit',
  TARGET_HIT: 'Target hit',
  GAP_DOWN_STOP_SLIP: 'Opened below stop',
  TRAILING_STOP_EXIT: 'Raised stop hit',
  EARNINGS_LIQUIDATION: 'Sold before results',
  MONTH_END_CIRCUIT_CLOSE: 'Closed at end of run',
};

/** NIFTY_BANK becomes Nifty Bank, and 2026-09 becomes September 2026. */
export function nameOf(dimension: Dimension, key: string): string {
  if (dimension === 'symbol') return key;
  if (dimension === 'exit_reason') return EXIT_NAMES[key] ?? key;
  if (dimension === 'month') {
    return new Date(`${key}-01T00:00:00Z`).toLocaleDateString('en-GB', {
      month: 'long',
      year: 'numeric',
      timeZone: 'UTC',
    });
  }
  return key
    .split('_')
    .map((word) => (/^(IT|FMCG|PSU)$/.test(word) ? word : word.charAt(0) + word.slice(1).toLowerCase()))
    .join(' ');
}
