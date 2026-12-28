import type { TradeHistoryRecord } from '../types/dashboard';
import { formatInr, pnlColorClass } from '../utils/format';

const EXIT: Record<string, string> = {
  TARGET_HIT: 'The price reached the target.',
  STOP_LOSS_HIT: 'The price fell to the stop.',
  TRAILING_STOP_EXIT: 'The price fell back to the raised stop.',
};

/** One closed trade in the order in which it happened. */
export function TradeStory({ trade }: { trade: TradeHistoryRecord }) {
  const steps = [
    {
      title: 'Signal',
      value: `${trade.trade_score.toFixed(1)} of 7`,
      detail: `Freshness ${trade.freshness_score.toFixed(1)}, strength ${trade.strength_score.toFixed(1)}, base ${trade.base_score.toFixed(1)}.${
        trade.sector_support_active ? ' Its sector was rising, which adds 2.' : ''
      }`,
    },
    {
      title: 'Risk set first',
      value: formatInr(trade.shares * (trade.entry_price - trade.nominal_stop_loss)),
      detail: `Planned loss at the first stop of ${formatInr(trade.nominal_stop_loss)}, before charges.`,
    },
    {
      title: 'Bought',
      value: formatInr(trade.entry_price),
      detail: `${trade.shares} shares on ${trade.entry_date}. Target ${formatInr(trade.target_price)}.`,
    },
    {
      title: 'Sold',
      value: formatInr(trade.exit_price),
      detail: `${trade.exit_date}. ${EXIT[trade.exit_reason] ?? trade.exit_reason}`,
    },
    {
      title: 'Result',
      value: formatInr(trade.net_pnl_inr, true),
      color: pnlColorClass(trade.net_pnl_inr),
      detail: `${formatInr(trade.gross_pnl_inr, true)} from the price, less ${formatInr(trade.total_friction_inr)} in charges.`,
    },
  ];
  return (
    <ol className="grid grid-cols-1 gap-4 sm:grid-cols-5" aria-label={`How the ${trade.symbol} trade went`}>
      {steps.map((step) => (
        <li key={step.title} className="border-t-2 border-cyan-500/40 pt-2">
          <p className="text-xs text-slate-400">{step.title}</p>
          <p className={`mt-0.5 text-base font-semibold tabular-nums ${step.color ?? 'text-white'}`}>{step.value}</p>
          <p className="mt-1 text-xs leading-relaxed text-slate-300">{step.detail}</p>
        </li>
      ))}
    </ol>
  );
}
