import { Briefcase, Clock } from 'lucide-react';
import type { ActivePosition, PendingOrder } from '../types/dashboard';
import { formatInr, formatPct, pnlColorClass } from '../utils/format';

interface PositionsAndOrdersPanelProps {
  positions: ActivePosition[];
  orders: PendingOrder[];
  onSelectSymbol: (symbol: string) => void;
  isMock: boolean;
}

export function PositionsAndOrdersPanel({
  positions,
  orders,
  onSelectSymbol,
  isMock,
}: PositionsAndOrdersPanelProps) {
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Active Positions */}
      <section
        className="rounded-xl border border-slate-800 bg-[#0d131f] p-4 xl:col-span-7"
        aria-label="Active Positions"
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Briefcase className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-bold text-white">
              Active Paper Positions ({positions.length})
            </h2>
          </div>
          <span
            className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
              isMock
                ? 'bg-amber-500/20 text-amber-300'
                : 'bg-emerald-500/15 text-emerald-300'
            }`}
          >
            {isMock ? 'MOCK POSITIONS' : 'SIMULATED HOLDINGS'}
          </span>
        </div>

        {positions.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-800 py-8 text-center text-xs text-slate-500">
            No open paper positions at the current replay cursor.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 font-mono text-[11px] uppercase text-slate-400">
                  <th className="py-2 pr-3">Trade / Symbol</th>
                  <th className="py-2 px-2 text-right">Qty</th>
                  <th className="py-2 px-2 text-right">Entry</th>
                  <th className="py-2 px-2 text-right">CMP</th>
                  <th className="py-2 px-2 text-right">Stop Loss</th>
                  <th className="py-2 px-2 text-right">Target</th>
                  <th className="py-2 px-2 text-right">Unrealized P&amp;L</th>
                  <th className="py-2 pl-2 text-center">Score / Trail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {positions.map((pos) => (
                  <tr
                    key={pos.trade_id}
                    onClick={() => onSelectSymbol(pos.symbol)}
                    className="cursor-pointer transition hover:bg-slate-800/40"
                  >
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono font-bold text-white">{pos.symbol}</span>
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
                          {pos.trade_id}
                        </span>
                      </div>
                      <div className="font-mono text-[10px] text-slate-500">
                        {pos.entry_date} • {pos.sector}
                      </div>
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums text-slate-200">
                      {pos.shares}
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums text-slate-200">
                      {formatInr(pos.entry_price)}
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums text-white">
                      {formatInr(pos.current_price)}
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums text-rose-300">
                      {formatInr(pos.current_stop_loss)}
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums text-emerald-300">
                      {formatInr(pos.target_price)}
                    </td>
                    <td
                      className={`py-2.5 px-2 text-right font-mono tabular-nums font-semibold ${pnlColorClass(
                        pos.unrealized_pnl_inr
                      )}`}
                    >
                      <div>{formatInr(pos.unrealized_pnl_inr, true)}</div>
                      <div className="text-[10px] font-normal">
                        {formatPct(pos.unrealized_pnl_pct, true)}
                      </div>
                    </td>
                    <td className="py-2.5 pl-2 text-center font-mono text-[10px]">
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-slate-200">
                        {pos.trade_score.toFixed(1)}
                      </span>
                      {pos.is_risk_free_trailed && (
                        <span className="ml-1 rounded bg-emerald-500/20 px-1.5 py-0.5 font-bold text-emerald-300">
                          TRAIL
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Pending Limit Orders */}
      <section
        className="rounded-xl border border-slate-800 bg-[#0d131f] p-4 xl:col-span-5"
        aria-label="Pending Orders"
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-amber-400" />
            <h2 className="text-sm font-bold text-white">
              Pending Limit Orders ({orders.length})
            </h2>
          </div>
          <span
            className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
              isMock
                ? 'bg-amber-500/20 text-amber-300'
                : 'bg-slate-800 text-amber-300'
            }`}
          >
            {isMock ? 'MOCK ORDERS' : 'PAPER PROXIMAL LIMIT'}
          </span>
        </div>

        {orders.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-800 py-8 text-center text-xs text-slate-500">
            No unfilled limit orders staged at this session.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[460px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 font-mono text-[11px] uppercase text-slate-400">
                  <th className="py-2 pr-2">Symbol</th>
                  <th className="py-2 px-2 text-right">Qty</th>
                  <th className="py-2 px-2 text-right">Limit</th>
                  <th className="py-2 px-2 text-right">SL / Tgt</th>
                  <th className="py-2 pl-2 text-right">Expiry</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {orders.map((ord) => (
                  <tr
                    key={`${ord.symbol}-${ord.placed_date}`}
                    onClick={() => onSelectSymbol(ord.symbol)}
                    className="cursor-pointer transition hover:bg-slate-800/40"
                  >
                    <td className="py-2.5 pr-2">
                      <div className="font-mono font-bold text-white">{ord.symbol}</div>
                      <div className="font-mono text-[10px] text-slate-500">
                        {ord.placed_date} • Score {ord.trade_score.toFixed(1)}
                      </div>
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums text-slate-200">
                      {ord.shares}
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums">
                      <div className="text-amber-300">{formatInr(ord.limit_price)}</div>
                      <div className="text-[10px] text-slate-500">
                        {ord.distance_to_limit_pct !== null
                          ? `${ord.distance_to_limit_pct.toFixed(1)}% away`
                          : '—'}
                      </div>
                    </td>
                    <td className="py-2.5 px-2 text-right font-mono tabular-nums text-[11px]">
                      <div className="text-rose-300">{formatInr(ord.stop_loss)}</div>
                      <div className="text-emerald-300">{formatInr(ord.target_price)}</div>
                    </td>
                    <td className="py-2.5 pl-2 text-right font-mono text-[11px] text-slate-300">
                      {ord.sessions_remaining !== null
                        ? `${ord.sessions_remaining}s left`
                        : `${ord.expiry_bars}s`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
