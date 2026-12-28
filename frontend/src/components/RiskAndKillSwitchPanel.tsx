import { AlertOctagon, CalendarClock, Gauge, ShieldCheck } from 'lucide-react';
import type { RiskPanelData } from '../types/dashboard';
import { formatInr } from '../utils/format';

interface RiskAndKillSwitchPanelProps {
  risk: RiskPanelData;
  compact?: boolean;
}

function MeterBar({
  label,
  current,
  limit,
  unit = '%',
  detail,
}: {
  label: string;
  current: number;
  limit: number;
  unit?: string;
  detail?: string;
}) {
  const ratio = limit > 0 ? Math.min(100, (current / limit) * 100) : 0;
  const barColor =
    ratio >= 95
      ? 'bg-rose-500'
      : ratio >= 70
        ? 'bg-amber-400'
        : 'bg-emerald-400';

  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className="text-slate-300">{label}</span>
        <span className="font-mono tabular-nums text-slate-200">
          <strong>
            {current.toFixed(2)}
            {unit}
          </strong>{' '}
          <span className="text-slate-500">
            / {limit.toFixed(1)}
            {unit}
          </span>
        </span>
      </div>
      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
        <div
          className={`h-full rounded-full transition-all ${barColor}`}
          style={{ width: `${ratio}%` }}
        />
      </div>
      {detail && <p className="font-mono text-[10px] text-slate-500">{detail}</p>}
    </div>
  );
}

export function RiskAndKillSwitchPanel({
  risk,
  compact = false,
}: RiskAndKillSwitchPanelProps) {
  const { kill_switch: ks, limits } = risk;
  const ksNominal = ks.status_label === 'NOMINAL';
  const ksFrozen = ks.status_label === 'STRATEGY_FROZEN';

  return (
    <section
      className="space-y-4"
      aria-label="Risk Management and Kill Switch Panel"
    >
      {/* Kill Switch Status Card */}
      <div
        className={`rounded-xl border p-4 ${
          ksFrozen
            ? 'border-rose-500/70 bg-rose-950/30'
            : !ksNominal
              ? 'border-amber-500/60 bg-amber-950/20'
              : 'border-emerald-500/30 bg-[#0d131f]'
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {ksNominal ? (
              <ShieldCheck className="h-5 w-5 text-emerald-400" />
            ) : (
              <AlertOctagon className="h-5 w-5 text-rose-400" />
            )}
            <div>
              <h2 className="text-sm font-bold text-white">Kill Switch Status</h2>
              <p className="font-mono text-[11px] text-slate-400">
                Sticky Peak-HWM Circuit Breakers (Read-Only)
              </p>
            </div>
          </div>

          <span
            data-testid="kill-switch-badge"
            className={`rounded-md px-2.5 py-1 font-mono text-xs font-bold ${
              ksFrozen
                ? 'bg-rose-500/25 text-rose-200 ring-1 ring-rose-500/50'
                : !ksNominal
                  ? 'bg-amber-500/25 text-amber-200 ring-1 ring-amber-500/50'
                  : 'bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/40'
            }`}
          >
            {ks.status_label}
          </span>
        </div>

        <p className="mt-3 rounded-lg border border-slate-800/80 bg-[#090e18] px-3 py-2 font-mono text-xs text-slate-300">
          {ks.action_taken}
        </p>

        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
          <MeterBar
            label="Intraday HWM Drawdown"
            current={ks.intraday_drawdown_pct}
            limit={ks.intraday_halt_threshold_pct}
            detail={`Intraday HWM: ${formatInr(ks.intraday_hwm)}`}
          />
          <MeterBar
            label="Monthly HWM Drawdown"
            current={ks.monthly_drawdown_pct}
            limit={ks.monthly_freeze_threshold_pct}
            detail={`Monthly HWM: ${formatInr(ks.monthly_hwm)}`}
          />
        </div>

        <div className="mt-3 flex flex-wrap justify-between gap-2 font-mono text-[11px] text-slate-400">
          <span>Session Halted: {ks.is_session_halted ? 'YES' : 'NO'}</span>
          <span>Strategy Frozen: {ks.is_strategy_frozen ? 'YES' : 'NO'}</span>
          <span>Halted Sessions: {ks.halted_sessions}</span>
        </div>
      </div>

      {/* Pre-Trade Risk Guardrails */}
      <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Gauge className="h-4 w-4 text-cyan-400" />
            <h3 className="text-sm font-bold text-white">Pre-Trade Risk Limits</h3>
          </div>
          <span className="font-mono text-[10px] text-slate-400">
            FAIL-CLOSED GATES
          </span>
        </div>

        <div className="space-y-3">
          <MeterBar
            label="Portfolio Open Risk"
            current={limits.current_open_risk_pct}
            limit={limits.max_total_open_risk_pct}
            detail={`Remaining open risk budget: ${limits.remaining_open_risk_pct.toFixed(2)}%`}
          />
          <MeterBar
            label="Max Single-Stock Concentration"
            current={limits.current_max_single_stock_pct}
            limit={limits.max_single_stock_pct}
            detail={
              limits.max_single_stock_symbol
                ? `Largest: ${limits.max_single_stock_symbol}`
                : 'No active stock concentration'
            }
          />
          <MeterBar
            label="Max Sector Concentration"
            current={limits.current_max_sector_pct}
            limit={limits.max_sector_pct}
            detail={
              limits.max_sector_name
                ? `Top sector: ${limits.max_sector_name}`
                : 'No active sector exposure'
            }
          />
          <MeterBar
            label="2x Gap-Down Stress Exposure"
            current={limits.current_worst_gap_stress_pct}
            limit={limits.max_gap_stress_pct}
            detail={`Min stop floor: ${limits.min_atr_stop_multiple}x ATR14 • Circuit guard: ${limits.circuit_proximity_threshold_pct}%`}
          />
        </div>

        {risk.sector_exposures.length > 0 && (
          <div className="mt-4 border-t border-slate-800 pt-3">
            <h4 className="mb-2 font-mono text-[11px] uppercase text-slate-400">
              Active Sector Exposure Breakdown
            </h4>
            <div className="space-y-1.5">
              {risk.sector_exposures.map((sec) => (
                <div
                  key={sec.sector}
                  className="flex items-center justify-between font-mono text-xs"
                >
                  <span className="text-slate-300">
                    {sec.sector} ({sec.position_count})
                  </span>
                  <span className={sec.breached ? 'text-rose-400' : 'text-cyan-300'}>
                    {formatInr(sec.notional_inr)} ({sec.pct_of_equity.toFixed(1)}%)
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Expanded view extras: Circuit Bands, Earnings Blackout, and Risk Audit Trail */}
      {!compact && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
            <div className="mb-3 flex items-center gap-2">
              <CalendarClock className="h-4 w-4 text-amber-400" />
              <h3 className="text-sm font-bold text-white">
                Circuit Bands &amp; SEBI LODR 29 Earnings Guard
              </h3>
            </div>
            {risk.circuit_checks.length === 0 ? (
              <p className="text-xs text-slate-500">
                Requires verified OHLCV bars to evaluate circuit bands.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 font-mono text-[10px] uppercase text-slate-400">
                      <th className="py-1.5 pr-2">Symbol</th>
                      <th className="py-1.5 px-2 text-right">Dist Upper</th>
                      <th className="py-1.5 px-2 text-right">Dist Lower</th>
                      <th className="py-1.5 px-2 text-center">Entry</th>
                      <th className="py-1.5 pl-2 text-right">Earnings 24h</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono text-[11px]">
                    {risk.circuit_checks.map((chk) => {
                      const earn = risk.earnings_windows.find(
                        (e) => e.symbol === chk.symbol
                      );
                      return (
                        <tr key={chk.symbol}>
                          <td className="py-2 pr-2 font-bold text-white">{chk.symbol}</td>
                          <td className="py-2 px-2 text-right text-emerald-300">
                            {chk.dist_upper_pct.toFixed(2)}%
                          </td>
                          <td className="py-2 px-2 text-right text-rose-300">
                            {chk.dist_lower_pct.toFixed(2)}%
                          </td>
                          <td className="py-2 px-2 text-center">
                            <span
                              className={
                                chk.can_enter ? 'text-emerald-400' : 'text-rose-400'
                              }
                            >
                              {chk.can_enter ? 'CLEAR' : 'BLOCK'}
                            </span>
                          </td>
                          <td className="py-2 pl-2 text-right">
                            {earn?.earnings_within_24h ? (
                              <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-rose-300">
                                LIQUIDATE
                              </span>
                            ) : (
                              <span className="text-slate-400">
                                {earn?.upcoming_earnings_date ?? 'CLEAR'}
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
            <h3 className="mb-3 text-sm font-bold text-white">
              Kill Switch Cryptographic Audit Trail ({ks.audit_log.length})
            </h3>
            {ks.audit_log.length === 0 ? (
              <p className="text-xs text-slate-500">
                No kill switch or monthly reset audit records recorded yet.
              </p>
            ) : (
              <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
                {ks.audit_log.map((entry, idx) => (
                  <div
                    key={`${entry.iso_time}-${idx}`}
                    className="rounded-lg border border-slate-800 bg-[#090e18] p-2.5 text-xs"
                  >
                    <div className="flex items-center justify-between font-mono text-[11px]">
                      <span className="font-bold text-cyan-300">{entry.action}</span>
                      <span className="text-slate-500">{entry.authorized_by}</span>
                    </div>
                    <p className="mt-1 text-slate-300">{entry.reason}</p>
                    <div className="mt-1 font-mono text-[10px] text-slate-500">
                      Equity: {formatInr(entry.current_equity)} • Intraday HWM:{' '}
                      {formatInr(entry.intraday_hwm)}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
