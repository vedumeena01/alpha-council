import {
  ArrowDownRight,
  ArrowUpRight,
  IndianRupee,
  Layers,
  ShieldAlert,
  TrendingUp,
  Wallet,
} from 'lucide-react';
import type { ConnectionStatus, KillSwitchStatus, PortfolioOverview } from '../types/dashboard';
import { formatInr, formatPct, pnlColorClass } from '../utils/format';

interface PortfolioKpiGridProps {
  portfolio: PortfolioOverview;
  killSwitch: KillSwitchStatus;
  connection: ConnectionStatus;
  isMock: boolean;
}

export function PortfolioKpiGrid({
  portfolio,
  killSwitch,
  connection,
  isMock,
}: PortfolioKpiGridProps) {
  const totalPnl = portfolio.net_total_pnl_inr;
  const isTotalPositive = (totalPnl ?? 0) >= 0;
  const isKsNominal = killSwitch.status_label === 'NOMINAL';

  return (
    <section aria-label="Portfolio Overview and Virtual Capital">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
          Portfolio Overview &amp; Virtual Capital
        </h2>
        <span
          className={`rounded px-2 py-0.5 font-mono text-[11px] font-semibold ${
            isMock
              ? 'bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/40'
              : 'bg-slate-800/80 text-cyan-300 ring-1 ring-slate-700'
          }`}
        >
          {isMock ? 'MOCK CAPITAL DATA' : 'VIRTUAL PAPER CAPITAL (INR)'}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {/* Card 1: Mark-to-Market Equity */}
        <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Virtual MTM Equity</span>
            <Wallet className="h-4 w-4 text-cyan-400" />
          </div>
          <div className="mt-2 font-mono text-xl font-bold tabular-nums text-white">
            {formatInr(portfolio.mark_to_market_equity_inr)}
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-xs">
            <span className="text-slate-400">
              Start: {formatInr(portfolio.starting_capital_inr)}
            </span>
            <span className={`inline-flex items-center gap-0.5 font-semibold ${pnlColorClass(totalPnl)}`}>
              {isTotalPositive ? (
                <ArrowUpRight className="h-3.5 w-3.5" />
              ) : (
                <ArrowDownRight className="h-3.5 w-3.5" />
              )}
              {formatPct(portfolio.return_on_starting_capital_pct, true)}
            </span>
          </div>
        </div>

        {/* Card 2: Realized & Net P&L */}
        <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Net Realized P&amp;L</span>
            <IndianRupee className="h-4 w-4 text-emerald-400" />
          </div>
          <div
            className={`mt-2 font-mono text-xl font-bold tabular-nums ${pnlColorClass(
              portfolio.net_realized_pnl_inr
            )}`}
          >
            {formatInr(portfolio.net_realized_pnl_inr, true)}
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-slate-400">
            <span>Gross: {formatInr(portfolio.gross_realized_pnl_inr, true)}</span>
            <span className="text-amber-300">
              Fee: {formatInr(portfolio.total_friction_inr)}
            </span>
          </div>
        </div>

        {/* Card 3: Unrealized P&L & Cash */}
        <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Unrealized &amp; Cash
              {!isMock && portfolio.marks_fresh === false && (
                <span className="ml-1.5 rounded bg-amber-500/20 px-1 py-0.5 font-mono text-[9px] font-bold text-amber-300">
                  CACHED MARKS
                </span>
              )}
            </span>
            <Layers className="h-4 w-4 text-sky-400" />
          </div>
          <div
            className={`mt-2 font-mono text-xl font-bold tabular-nums ${pnlColorClass(
              portfolio.unrealized_pnl_inr
            )}`}
          >
            {formatInr(portfolio.unrealized_pnl_inr, true)}
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-slate-400">
            <span>Cash: {formatInr(portfolio.available_cash_inr)}</span>
            <span>Util: {formatPct(portfolio.cash_utilization_pct)}</span>
          </div>
        </div>

        {/* Card 4: Win Rate & Profit Factor */}
        <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Trade Performance</span>
            <TrendingUp className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-2 font-mono text-xl font-bold tabular-nums text-white">
            {formatPct(portfolio.win_rate_pct)}{' '}
            <span className="text-xs font-normal text-slate-400">
              ({portfolio.winning_trades_count}W / {portfolio.losing_trades_count}L)
            </span>
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-slate-400">
            <span>
              PF: <strong className="text-slate-200">{portfolio.profit_factor ?? '—'}</strong>
            </span>
            <span>
              Avg R:{' '}
              <strong className={pnlColorClass(portfolio.average_realized_rrr)}>
                {portfolio.average_realized_rrr.toFixed(2)}R
              </strong>
            </span>
          </div>
        </div>

        {/* Card 5: Drawdown & Peak Equity */}
        <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Peak &amp; Max Drawdown</span>
            <ShieldAlert className="h-4 w-4 text-amber-400" />
          </div>
          <div className="mt-2 font-mono text-xl font-bold tabular-nums text-rose-400">
            -{portfolio.max_drawdown_pct.toFixed(2)}%
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-slate-400">
            <span>Peak: {formatInr(portfolio.peak_equity_inr)}</span>
            <span>Gaps: {portfolio.gap_down_events_count}</span>
          </div>
        </div>

        {/* Card 6: Kill Switch & Replay State */}
        <div
          className={`rounded-xl border p-4 ${
            isKsNominal
              ? 'border-emerald-500/30 bg-[#0d131f]'
              : 'border-rose-500/50 bg-rose-950/20'
          }`}
        >
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Kill Switch &amp; Book</span>
            <span
              className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                isKsNominal
                  ? 'bg-emerald-500/15 text-emerald-300'
                  : 'bg-rose-500/20 text-rose-300'
              }`}
            >
              {killSwitch.status_label}
            </span>
          </div>
          <div className="mt-2 font-mono text-xl font-bold tabular-nums text-white">
            {portfolio.open_positions_count}{' '}
            <span className="text-xs font-normal text-slate-400">Open</span> /{' '}
            {portfolio.pending_orders_count}{' '}
            <span className="text-xs font-normal text-slate-400">Pending</span>
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-slate-400">
            <span>Closed: {portfolio.closed_trades_count}</span>
            <span>Halts: {connection.halted_sessions}</span>
          </div>
        </div>
      </div>
    </section>
  );
}
