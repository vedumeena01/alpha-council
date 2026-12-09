import { Radio } from 'lucide-react';
import type { TradingSignal } from '../types/dashboard';
import { formatInr, formatPct } from '../utils/format';

interface SignalsTableProps {
  signals: TradingSignal[];
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  isMock: boolean;
}

const STATUS_BADGE: Record<TradingSignal['signal_status'], string> = {
  ACTIONABLE_SETUP: 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40',
  PENDING_ORDER: 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40',
  IN_POSITION: 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/40',
  BELOW_THRESHOLD: 'bg-slate-700/60 text-slate-300 ring-1 ring-slate-600',
  NO_FRESH_DEMAND: 'bg-slate-800/80 text-slate-500 ring-1 ring-slate-700',
};

export function SignalsTable({
  signals,
  selectedSymbol,
  onSelectSymbol,
  isMock,
}: SignalsTableProps) {
  return (
    <section
      className="rounded-xl border border-slate-800 bg-[#0d131f] p-4"
      aria-label="Trading Signals"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Radio className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-bold text-white">
            GTF Trading Signals &amp; Demand Zones
          </h2>
          <span
            className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
              isMock
                ? 'bg-amber-500/20 text-amber-300'
                : 'bg-slate-800 text-cyan-300'
            }`}
          >
            {isMock ? 'MOCK SCAN' : 'READ-ONLY BAR SCAN'}
          </span>
        </div>
        <span className="font-mono text-[11px] text-slate-400">
          Click any row to inspect candlestick chart
        </span>
      </div>

      {signals.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-800 py-8 text-center text-xs text-slate-500">
          No zone scan available without verified OHLCV bars.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 font-mono text-[11px] uppercase text-slate-400">
                <th className="py-2 pr-3">Symbol</th>
                <th className="py-2 px-3">Status</th>
                <th className="py-2 px-3 text-right">CMP</th>
                <th className="py-2 px-3 text-right">Proximal (Entry)</th>
                <th className="py-2 px-3 text-right">Stop Loss</th>
                <th className="py-2 px-3 text-right">Target (2.5R)</th>
                <th className="py-2 px-3 text-right">Dist %</th>
                <th className="py-2 px-3 text-center">Score</th>
                <th className="py-2 px-3 text-center">5d Sector</th>
                <th className="py-2 pl-3">Rationale</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {signals.map((sig) => {
                const isSelected = sig.symbol === selectedSymbol;
                return (
                  <tr
                    key={sig.symbol}
                    onClick={() => onSelectSymbol(sig.symbol)}
                    className={`cursor-pointer transition ${
                      isSelected
                        ? 'bg-cyan-500/10'
                        : 'hover:bg-slate-800/40'
                    }`}
                  >
                    <td className="py-2.5 pr-3">
                      <div className="font-mono font-bold text-white">{sig.symbol}</div>
                      <div className="font-mono text-[10px] text-slate-500">{sig.sector}</div>
                    </td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`inline-block rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                          STATUS_BADGE[sig.signal_status]
                        }`}
                      >
                        {sig.signal_status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-200">
                      {formatInr(sig.current_price)}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums text-cyan-300">
                      {formatInr(sig.proximal_line)}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums text-rose-300">
                      {formatInr(sig.stop_loss)}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums text-emerald-300">
                      {formatInr(sig.target_price)}
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-300">
                      {formatPct(sig.distance_to_entry_pct)}
                    </td>
                    <td className="py-2.5 px-3 text-center font-mono">
                      {sig.trade_score !== null ? (
                        <span
                          className={`rounded px-1.5 py-0.5 font-bold ${
                            sig.trade_score >= 6.5
                              ? 'bg-emerald-500/15 text-emerald-300'
                              : 'bg-slate-800 text-slate-400'
                          }`}
                        >
                          {sig.trade_score.toFixed(1)}/7
                        </span>
                      ) : (
                        <span className="text-slate-600">—</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-center font-mono text-[11px]">
                      <span
                        className={
                          sig.sector_support_active ? 'text-emerald-400' : 'text-slate-500'
                        }
                      >
                        {sig.sector_support_active ? 'PASS' : 'FLAT'}
                      </span>
                    </td>
                    <td className="py-2.5 pl-3 text-xs text-slate-300">{sig.rationale}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
