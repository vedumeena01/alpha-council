import { useEffect, useState } from 'react';
import { fetchMethod } from '../api/client';
import type { MethodView } from '../types/method';

const CARD = 'rounded-xl border border-slate-800 bg-[#0d131f] p-4';
const RETRY_MS = 5_000;
const rupees = (value: number) => `₹${value.toLocaleString('en-IN')}`;

export function MethodPanel() {
  const [view, setView] = useState<MethodView | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (view) return;
    const controller = new AbortController();
    const load = () =>
      fetchMethod(controller.signal)
        .then((result) => setView(result.data))
        .catch(() => {
          if (!controller.signal.aborted) setFailed(true);
        });
    void load();
    const timer = window.setInterval(load, RETRY_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [view]);

  if (!view) {
    return <p className={`${CARD} text-sm text-slate-300`}>{failed ? 'This page could not be loaded. Trying again.' : 'Loading'}</p>;
  }
  const { result } = view;
  const total = view.score.reduce((sum, part) => sum + part.points, 0);
  const change = (result.end / result.start - 1) * 100;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <section className={CARD} aria-label="How the engine decides">
          <h2 className="text-sm font-bold text-white">How the engine decides</h2>
          <p className="mt-2 max-w-prose text-sm leading-relaxed text-slate-300">{view.idea}</p>
          <table className="mt-4 w-full text-left text-sm">
            <caption className="sr-only">Parts of the score</caption>
            <tbody className="divide-y divide-slate-800/70">
              {view.score.map((part) => (
                <tr key={part.name} className="align-top">
                  <th className="py-2 pr-4 font-medium text-slate-100">{part.name}</th>
                  <td className="py-2 pr-4 text-slate-400">{part.detail}</td>
                  <td className="whitespace-nowrap py-2 text-right tabular-nums text-slate-200">up to {part.points}</td>
                </tr>
              ))}
              <tr>
                <th className="py-2 pr-4 font-semibold text-white">Score</th>
                <td className="py-2 pr-4 text-slate-300">{view.entry}</td>
                <td className="whitespace-nowrap py-2 text-right font-semibold tabular-nums text-white">out of {total}</td>
              </tr>
            </tbody>
          </table>
        </section>
        <section className={CARD} aria-label="Risk limits">
          <h2 className="text-sm font-bold text-white">Limits on every order</h2>
          <dl className="mt-2 divide-y divide-slate-800/70 text-sm">
            {view.limits.map((limit) => (
              <div key={limit.name} className="flex justify-between gap-4 py-1.5">
                <dt className="text-slate-300">{limit.name}</dt>
                <dd className="text-right tabular-nums text-white">{limit.value}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>
      <section className={CARD} aria-label="Price sources">
        <h2 className="text-sm font-bold text-white">Which prices it uses</h2>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead className="text-xs text-slate-400">
              <tr>
                <th className="py-2 pr-4 font-medium">Use</th>
                <th className="py-2 pr-4 font-medium">Source</th>
                <th className="py-2 pr-4 font-medium">Size</th>
                <th className="py-2 font-medium">What to know</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {view.data.map((row) => (
                <tr key={row.name} className="align-top">
                  <td className="py-2 pr-4 font-medium text-slate-100">{row.name}</td>
                  <td className="py-2 pr-4 text-slate-300">{row.source}</td>
                  <td className={`py-2 pr-4 ${row.used ? 'text-slate-300' : 'text-amber-300'}`}>{row.size}</td>
                  <td className="py-2 text-slate-400">{row.limit}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className={CARD} aria-label="Result on past prices">
        <h2 className="text-sm font-bold text-white">Result on past prices: the rules lost money</h2>
        <p className="mt-2 max-w-prose text-sm leading-relaxed text-slate-300">
          {rupees(result.start)} became {rupees(result.end)} ({change.toFixed(1)}%) after charges, over {result.period}. {result.wins} of{' '}
          {result.trades} trades made a profit. Holding the same stocks gained {result.hold_percent}% before charges. The engine runs any
          rules in the same way, so better rules can replace these.
        </p>
      </section>
    </div>
  );
}
