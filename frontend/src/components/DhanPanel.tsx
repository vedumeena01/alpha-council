import { useEffect, useState } from 'react';
import { Check, CircleDashed, KeyRound, X } from 'lucide-react';
import { fetchDhan } from '../api/client';
import type { DhanConnection, DhanOrder, DhanView, SafetyDrill } from '../types/dhan';

const REFRESH_MS = 5_000;
const CARD = 'rounded-xl border border-slate-800 bg-[#0d131f] p-4';

const ORDER_STATUS: Record<string, string> = {
  WAITING: 'Virtual order waiting',
  FILLED: 'Virtual order filled',
  EXPIRED: 'Expired',
  RISK_HALT: 'Cancelled by a risk halt',
  OPERATOR_STOP: 'Cancelled by the owner',
  STOP_INVALIDATION: 'Cancelled, price fell to the stop',
  RISK_REJECTED: 'Refused by the risk check',
  PRICE_GAP: 'Cancelled after a price jump',
  CORPORATE_ACTION: 'Cancelled for a bonus or split',
};

const CONNECTION: Record<DhanConnection['state'], { label: string; color: string; Icon: typeof Check }> = {
  BUILT: { label: 'Built', color: 'text-emerald-300', Icon: Check },
  NEEDS_ACCESS: { label: 'Built, needs Dhan access', color: 'text-amber-300', Icon: KeyRound },
  NOT_BUILT: { label: 'Not built', color: 'text-slate-400', Icon: CircleDashed },
};

function OrderRequests({ orders, endpoint, problem }: Pick<DhanView, 'orders' | 'endpoint' | 'problem'>) {
  const [chosen, setChosen] = useState<string | null>(null);
  const key = (order: DhanOrder) => String(order.body.correlationId);
  const order = orders.find((item) => key(item) === chosen) ?? orders[0];

  return (
    <section className={CARD} aria-label="Dhan order request">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-white">The order as DhanHQ would receive it</h2>
        <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-xs font-medium text-emerald-300">Not sent</span>
      </div>
      <p className="mt-1 text-xs text-slate-400">
        Entry, target and stop in one Super Order, so the stop would stay with Dhan even if this computer is off.
      </p>
      {!order ? (
        <p className="mt-6 text-sm text-slate-400">{problem ?? 'The first request appears when the engine places a virtual order.'}</p>
      ) : (
        <>
          <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Choose an order">
            {orders.map((item) => (
              <button
                key={key(item)}
                type="button"
                aria-pressed={item === order}
                onClick={() => setChosen(key(item))}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                  item === order
                    ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
                    : 'bg-slate-800/60 text-slate-300 hover:text-white'
                }`}
              >
                {item.symbol}
              </button>
            ))}
          </div>
          <p className="mt-3 text-xs text-slate-300">
            {ORDER_STATUS[order.status] ?? order.status}
            <span className="ml-2 font-mono text-slate-500">{endpoint}</span>
          </p>
          <pre className="mt-2 overflow-x-auto rounded-lg bg-[#090e18] p-3 text-xs leading-relaxed text-slate-200">
            {JSON.stringify(order.body, null, 2)}
          </pre>
        </>
      )}
    </section>
  );
}

function Drills({ drills }: Pick<DhanView, 'drills'>) {
  if (!drills) {
    return (
      <section className={CARD} aria-label="Safety drills">
        <h2 className="text-sm font-bold text-white">Safety drills</h2>
        <p className="mt-2 text-sm text-slate-400">Not run yet. Double-click scripts\run_safety_drills.cmd to run them.</p>
      </section>
    );
  }
  const groups = drills.drills.reduce<Record<string, SafetyDrill[]>>((all, drill) => {
    (all[drill.group] ??= []).push(drill);
    return all;
  }, {});
  const good = drills.passed === drills.total;

  return (
    <section className={CARD} aria-label="Safety drills">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-bold text-white">What happens when something breaks</h2>
        <span className={`text-sm font-semibold ${good ? 'text-emerald-300' : 'text-rose-300'}`}>
          {drills.passed} of {drills.total} drills passed
        </span>
      </div>
      <p className="mt-1 text-xs text-slate-400">
        The real engine code, with a simulated Dhan. Run on this computer on{' '}
        {new Date(drills.at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}, in {drills.seconds} seconds.
      </p>
      <div className="mt-4 grid grid-cols-1 gap-x-8 gap-y-5 lg:grid-cols-2">
        {Object.entries(groups).map(([group, rows]) => (
          <div key={group}>
            <h3 className="border-b border-slate-800 pb-1.5 text-xs font-semibold text-cyan-300">{group}</h3>
            <ul>
              {rows.map((drill) => (
                <li key={drill.id} className="flex gap-2.5 py-2">
                  {drill.ok ? (
                    <Check className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" aria-label="Passed" />
                  ) : (
                    <X className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-label="Failed" />
                  )}
                  <div>
                    <p className="text-sm font-medium text-slate-100">{drill.name}</p>
                    <p className="text-xs leading-relaxed text-slate-400">{drill.detail}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}

function Rehearsal({ rehearsal }: Pick<DhanView, 'rehearsal'>) {
  if (!rehearsal) return null;
  const count = (value: number) => value.toLocaleString('en-IN');
  const { sessions_done: done, sessions } = rehearsal;
  const facts = [
    { value: count(rehearsal.prices), label: 'prices read from the WebSocket' },
    { value: `${rehearsal.fills} of ${rehearsal.orders}`, label: 'orders filled at the copy' },
    { value: `${rehearsal.updates} of ${rehearsal.orders}`, label: 'fills reported by an order update' },
    { value: `${rehearsal.days_matched} of ${rehearsal.days_matched + rehearsal.days_different}`, label: 'days with equal shares on both sides' },
    { value: String(rehearsal.cuts), label: 'price connection cut on purpose, and restored by the engine' },
  ];
  return (
    <section className={CARD} aria-label="Local copy of Dhan">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-bold text-white">The full path, through a local copy of Dhan</h2>
        <span className="text-xs text-slate-400">
          {rehearsal.finished ? `Finished, ${sessions} days` : `Day ${done} of ${sessions}`}
        </span>
      </div>
      <p className="mt-1 text-xs text-slate-400">
        This demo runs through it. The copy follows Dhan&apos;s public documents and stays on this computer. It tests our side of
        the connection, not Dhan&apos;s systems.
      </p>
      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-4 lg:grid-cols-5">
        {facts.map((fact) => (
          <div key={fact.label} className="flex flex-col-reverse justify-end">
            <dt className="text-xs leading-snug text-slate-400">{fact.label}</dt>
            <dd className="text-lg font-semibold tabular-nums text-white">{fact.value}</dd>
          </div>
        ))}
      </dl>
      {rehearsal.stops.length > 0 && (
        <ul className="mt-4 grid grid-cols-1 gap-x-8 border-t border-slate-800 pt-2 lg:grid-cols-2">
          {rehearsal.stops.map((stop) => (
            <li key={stop.name} className="flex gap-2.5 py-2">
              {stop.ok ? (
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" aria-label="Worked" />
              ) : (
                <X className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-label="Did not work" />
              )}
              <div>
                <p className="text-sm font-medium text-slate-100">{stop.name}</p>
                <p className="text-xs leading-relaxed text-slate-400">{stop.detail}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function DhanPanel() {
  const [view, setView] = useState<DhanView | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const load = () =>
      fetchDhan(controller.signal)
        .then((result) => {
          setView(result.data);
          setFailed(false);
        })
        .catch(() => {
          if (!controller.signal.aborted) setFailed(true);
        });
    void load();
    const timer = window.setInterval(load, REFRESH_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  if (!view) {
    return <p className={`${CARD} text-sm text-slate-300`}>{failed ? 'This page could not be loaded. Trying again.' : 'Loading'}</p>;
  }

  return (
    <div className="space-y-4">
      {failed && (
        <p role="alert" className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-200">
          The connection was lost. This is the last state received.
        </p>
      )}
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <OrderRequests orders={view.orders} endpoint={view.endpoint} problem={view.problem} />
        <div className="space-y-4">
          <section className={CARD} aria-label="DhanHQ connections">
            <h2 className="text-sm font-bold text-white">What is ready for DhanHQ</h2>
            <ul className="mt-2 divide-y divide-slate-800/70">
              {view.connections.map((item) => {
                const { label, color, Icon } = CONNECTION[item.state];
                return (
                  <li key={item.name} className="py-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-sm font-medium text-slate-100">{item.name}</span>
                      <span className={`inline-flex items-center gap-1.5 text-xs font-medium ${color}`}>
                        <Icon className="h-3.5 w-3.5" />
                        {label}
                      </span>
                    </div>
                    <p className="text-xs leading-relaxed text-slate-400">{item.detail}</p>
                  </li>
                );
              })}
            </ul>
          </section>
          <section className={CARD} aria-label="DhanHQ limits">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400">
                <tr>
                  <th className="pb-2 pr-3 text-sm font-bold text-white">Staying inside the limits</th>
                  <th className="pb-2 pr-3 font-medium">Dhan</th>
                  <th className="pb-2 font-medium">This engine</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 text-slate-200">
                {view.limits.map((row) => (
                  <tr key={row.name}>
                    <td className="py-1.5 pr-3 text-slate-300">{row.name}</td>
                    <td className="py-1.5 pr-3 tabular-nums">{row.dhan}</td>
                    <td className="py-1.5 tabular-nums">{row.engine}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      </div>
      <Rehearsal rehearsal={view.rehearsal} />
      <Drills drills={view.drills} />
    </div>
  );
}
