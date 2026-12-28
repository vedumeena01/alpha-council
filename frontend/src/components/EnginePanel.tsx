import { ChevronRight, Cpu } from 'lucide-react';
import type { EngineRun, EngineStage } from '../types/dashboard';

interface EnginePanelProps {
  engine: EngineRun;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
}

const STAGE_STYLE: Record<EngineStage['status'], string> = {
  OK: 'border-cyan-500/40 bg-cyan-500/5',
  WAITING: 'border-slate-800 bg-[#0a101b]',
  BLOCKED: 'border-rose-500/50 bg-rose-950/30',
};

const DECISION_LABEL: Record<string, { label: string; style: string }> = {
  ORDER_PLACED: { label: 'Order placed', style: 'bg-emerald-500/20 text-emerald-300' },
  RISK_LIMIT: { label: 'Blocked by risk', style: 'bg-rose-500/15 text-rose-300' },
  PRICE_BELOW_STOP: { label: 'Zone failed', style: 'bg-rose-500/15 text-rose-300' },
  ORDER_WAITING: { label: 'Order waiting', style: 'bg-amber-500/15 text-amber-300' },
  IN_POSITION: { label: 'Holding', style: 'bg-cyan-500/20 text-cyan-300' },
  NO_SETUP: { label: 'No signal', style: 'bg-slate-800 text-slate-400' },
  PAUSED: { label: 'Paused', style: 'bg-amber-500/15 text-amber-300' },
};

export function EnginePanel({ engine, selectedSymbol, onSelectSymbol }: EnginePanelProps) {
  const { recording } = engine;
  return (
    <section
      className="rounded-xl border border-slate-800 bg-[#0d131f] p-4"
      aria-label="Trading Engine"
      data-testid="engine-panel"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-bold text-white">
            Trading engine: session {engine.session ?? 'not started'}
          </h2>
        </div>
        <span className="font-mono text-[11px] text-slate-400">
          Rules version {engine.strategy_version ?? 'unknown'}
        </span>
      </div>

      {recording && (
        <div
          className="mb-3 rounded-lg border border-sky-500/40 bg-sky-950/25 px-3 py-2 text-xs text-sky-100"
          data-testid="recording-notice"
        >
          <strong className="text-sky-300">Recorded market, not live.</strong> Real NSE prices from{' '}
          {recording.first_session} to {recording.last_session}, day {recording.sessions_done} of{' '}
          {recording.sessions}. Source: {recording.source}, using {recording.price_path}. Prices
          between recorded points are assumed to move continuously.
        </div>
      )}

      <ol className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-7">
        {engine.stages.map((stage, index) => (
          <li
            key={stage.key}
            data-testid={`engine-stage-${stage.key}`}
            className={`relative rounded-lg border p-3 ${STAGE_STYLE[stage.status]}`}
          >
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>{stage.label}</span>
              {index < engine.stages.length - 1 && (
                <ChevronRight className="h-3.5 w-3.5 text-slate-600" />
              )}
            </div>
            <div className="mt-1 font-mono text-lg font-bold tabular-nums text-white">
              {stage.value}
            </div>
            <div className="mt-0.5 text-[11px] text-slate-400">{stage.detail}</div>
          </li>
        ))}
      </ol>

      <h3 className="mb-2 mt-4 text-xs font-semibold text-slate-300">
        What the engine decided for each stock at this session&apos;s scan
      </h3>
      {engine.decisions.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-800 py-4 text-center text-xs text-slate-500">
          No scan yet. Each stock is checked once per session, after its history and a fresh price arrive.
        </p>
      ) : (
        <ul className="grid max-h-64 grid-cols-1 gap-1.5 overflow-y-auto md:grid-cols-2">
          {engine.decisions.map((item) => {
            const shown = DECISION_LABEL[item.decision] ?? {
              label: item.decision,
              style: 'bg-slate-800 text-slate-300',
            };
            return (
              <li key={item.symbol}>
                <button
                  type="button"
                  onClick={() => onSelectSymbol(item.symbol)}
                  className={`flex w-full items-start gap-2 rounded-lg border px-2.5 py-1.5 text-left text-xs transition hover:bg-slate-800/40 ${
                    item.symbol === selectedSymbol ? 'border-cyan-500/40' : 'border-slate-800'
                  }`}
                >
                  <span className="w-24 shrink-0 font-mono font-bold text-white">{item.symbol}</span>
                  <span className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold ${shown.style}`}>
                    {shown.label}
                  </span>
                  <span className="text-slate-400">{item.reason}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
