import { Fragment, useMemo, useState } from 'react';
import { History, Search } from 'lucide-react';
import type { TradeHistoryRecord } from '../types/dashboard';
import { formatInr, pnlColorClass } from '../utils/format';
import { TradeStory } from './TradeStory';

interface TradeHistoryPanelProps {
  trades: TradeHistoryRecord[];
  onSelectSymbol: (symbol: string) => void;
  isMock: boolean;
}

export function TradeHistoryPanel({
  trades,
  onSelectSymbol,
  isMock,
}: TradeHistoryPanelProps) {
  const [symbolFilter, setSymbolFilter] = useState('ALL');
  const [outcomeFilter, setOutcomeFilter] = useState<'ALL' | 'WIN' | 'LOSS'>('ALL');
  const [searchTerm, setSearchTerm] = useState('');
  const [openTrade, setOpenTrade] = useState<string | null>(null);

  const uniqueSymbols = useMemo(
    () => ['ALL', ...Array.from(new Set(trades.map((t) => t.symbol))).sort()],
    [trades]
  );

  const filtered = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return trades.filter((t) => {
      if (symbolFilter !== 'ALL' && t.symbol !== symbolFilter) return false;
      if (outcomeFilter === 'WIN' && t.net_pnl_inr <= 0) return false;
      if (outcomeFilter === 'LOSS' && t.net_pnl_inr > 0) return false;
      if (
        q &&
        !t.symbol.toLowerCase().includes(q) &&
        !t.trade_id.toLowerCase().includes(q) &&
        !t.exit_reason.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [trades, symbolFilter, outcomeFilter, searchTerm]);

  const filteredNet = filtered.reduce((acc, t) => acc + t.net_pnl_inr, 0);
  const filteredFriction = filtered.reduce((acc, t) => acc + t.total_friction_inr, 0);

  return (
    <section
      className="rounded-xl border border-slate-800 bg-[#0d131f] p-4"
      aria-label="Trade History"
    >
      <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <History className="h-4 w-4 text-sky-400" />
          <h2 className="text-sm font-bold text-white">
            Closed Paper Trade Journal ({filtered.length}/{trades.length})
          </h2>
          <span
            className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
              isMock
                ? 'bg-amber-500/20 text-amber-300'
                : 'bg-slate-800 text-cyan-300'
            }`}
          >
            {isMock ? 'MOCK TRADES' : 'SIMULATION LEDGER'}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Filter ID, symbol, exit..."
              aria-label="Search trade history"
              className="rounded-lg border border-slate-800 bg-[#090e18] py-1.5 pl-8 pr-3 font-mono text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500/60 focus:outline-none"
            />
          </div>

          <select
            value={symbolFilter}
            onChange={(e) => setSymbolFilter(e.target.value)}
            aria-label="Filter by symbol"
            className="rounded-lg border border-slate-800 bg-[#090e18] px-2.5 py-1.5 font-mono text-xs text-slate-200 focus:border-cyan-500/60 focus:outline-none"
          >
            {uniqueSymbols.map((sym) => (
              <option key={sym} value={sym}>
                {sym === 'ALL' ? 'All Symbols' : sym}
              </option>
            ))}
          </select>

          <div className="inline-flex rounded-lg border border-slate-800 bg-[#090e18] p-0.5 font-mono text-[11px]">
            {(['ALL', 'WIN', 'LOSS'] as const).map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setOutcomeFilter(opt)}
                className={`rounded px-2 py-1 transition ${
                  outcomeFilter === opt
                    ? 'bg-cyan-500/20 text-cyan-300'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {opt}
              </button>
            ))}
          </div>
        </div>
      </div>

      <p className="mb-2 text-xs text-slate-400">Select a trade to see how it went, from signal to result.</p>

      {/* Summary strip */}
      <div className="mb-3 flex flex-wrap gap-4 rounded-lg border border-slate-800/70 bg-[#090e18] px-3 py-2 font-mono text-xs">
        <span className="text-slate-400">
          Filtered Net P&amp;L:{' '}
          <strong className={pnlColorClass(filteredNet)}>
            {formatInr(filteredNet, true)}
          </strong>
        </span>
        <span className="text-slate-400">
          Charges and slippage:{' '}
          <strong className="text-amber-300">{formatInr(filteredFriction)}</strong>
        </span>
      </div>

      {filtered.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-800 py-8 text-center text-xs text-slate-500">
          No closed paper trades match the current filters.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[860px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 font-mono text-[11px] uppercase text-slate-400">
                <th className="py-2 pr-3">Trade ID</th>
                <th className="py-2 px-2">Symbol</th>
                <th className="py-2 px-2">Entry → Exit</th>
                <th className="py-2 px-2 text-right">Qty</th>
                <th className="py-2 px-2 text-right">Entry ₹</th>
                <th className="py-2 px-2 text-right">Exit ₹</th>
                <th className="py-2 px-2">Exit Reason</th>
                <th className="py-2 px-2 text-right">Friction</th>
                <th className="py-2 px-2 text-right">Net P&amp;L</th>
                <th className="py-2 pl-2 text-right">RRR</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {filtered.map((t) => (
                <Fragment key={t.trade_id}>
                <tr
                  onClick={() => {
                    onSelectSymbol(t.symbol);
                    setOpenTrade(openTrade === t.trade_id ? null : t.trade_id);
                  }}
                  className="cursor-pointer transition hover:bg-slate-800/40"
                >
                  <td className="py-2.5 pr-3 font-mono text-cyan-300">
                    <button type="button" aria-expanded={openTrade === t.trade_id} className="hover:underline">
                      {t.trade_id}
                    </button>
                    {t.is_mock && (
                      <span className="ml-1.5 rounded bg-amber-500/20 px-1 text-[9px] font-bold text-amber-300">
                        MOCK
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 px-2 font-mono font-bold text-white">
                    {t.symbol}
                  </td>
                  <td className="py-2.5 px-2 font-mono text-[11px] text-slate-400">
                    {t.entry_date} → {t.exit_date}
                  </td>
                  <td className="py-2.5 px-2 text-right font-mono tabular-nums text-slate-200">
                    {t.shares}
                  </td>
                  <td className="py-2.5 px-2 text-right font-mono tabular-nums text-slate-300">
                    {formatInr(t.entry_price)}
                  </td>
                  <td className="py-2.5 px-2 text-right font-mono tabular-nums text-slate-200">
                    {formatInr(t.exit_price)}
                  </td>
                  <td className="py-2.5 px-2">
                    <span
                      className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                        t.exit_reason === 'TARGET_HIT'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : t.exit_reason === 'GAP_DOWN_STOP_SLIP'
                            ? 'bg-rose-500/20 text-rose-300'
                            : 'bg-slate-800 text-slate-300'
                      }`}
                    >
                      {t.exit_reason}
                    </span>
                  </td>
                  <td className="py-2.5 px-2 text-right font-mono tabular-nums text-amber-300">
                    {formatInr(t.total_friction_inr)}
                  </td>
                  <td
                    className={`py-2.5 px-2 text-right font-mono tabular-nums font-semibold ${pnlColorClass(
                      t.net_pnl_inr
                    )}`}
                  >
                    {formatInr(t.net_pnl_inr, true)}
                  </td>
                  <td
                    className={`py-2.5 pl-2 text-right font-mono tabular-nums ${pnlColorClass(
                      t.realized_rrr
                    )}`}
                  >
                    {t.realized_rrr >= 0 ? `+${t.realized_rrr.toFixed(2)}R` : `${t.realized_rrr.toFixed(2)}R`}
                  </td>
                </tr>
                {openTrade === t.trade_id && (
                  <tr>
                    <td colSpan={10} className="bg-[#090e18] px-4 py-4">
                      <TradeStory trade={t} />
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
