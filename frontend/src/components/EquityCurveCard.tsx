import type { EquityCurvePoint } from '../types/dashboard';
import { formatInr, pnlColorClass } from '../utils/format';

interface EquityCurveCardProps {
  points: EquityCurvePoint[];
  isMock: boolean;
  wide?: boolean;
}

export function EquityCurveCard({ points, isMock, wide = false }: EquityCurveCardProps) {
  if (!points.length) {
    return (
      <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
          Realized Equity Curve
        </h3>
        <p className="mt-6 text-center text-xs text-slate-500">
          No closed trade checkpoints yet.
        </p>
      </div>
    );
  }

  const isDaily = points.some((p) => p.trade_id.startsWith('DAY-'));
  const width = wide ? 1240 : 420;
  const height = 140;
  const padX = 10;
  const padY = 14;
  const equities = points.map((p) => p.equity_inr);
  const minEq = Math.min(...equities);
  const maxEq = Math.max(...equities);
  const span = Math.max(maxEq - minEq, 1);

  const coords = points.map((p, idx) => {
    const x =
      points.length === 1
        ? width / 2
        : padX + (idx / (points.length - 1)) * (width - padX * 2);
    const y = padY + ((maxEq - p.equity_inr) / span) * (height - padY * 2);
    return { x, y, point: p };
  });

  const linePath = coords
    .map((c, idx) => `${idx === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`)
    .join(' ');
  const areaPath = `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${
    height - padY
  } L ${coords[0].x.toFixed(1)} ${height - padY} Z`;

  const startEq = points[0].equity_inr;
  const endEq = points[points.length - 1].equity_inr;
  const delta = endEq - startEq;
  const stroke = delta >= 0 ? '#10b981' : '#f43f5e';
  const fill = delta >= 0 ? 'rgba(16, 185, 129, 0.14)' : 'rgba(244, 63, 94, 0.14)';

  return (
    <div className="rounded-xl border border-slate-800 bg-[#0d131f] p-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            {isDaily ? 'Daily Account Value' : 'Realized Equity Curve'}
          </h3>
          <p className={`mt-0.5 font-mono text-sm font-semibold ${pnlColorClass(delta)}`}>
            {formatInr(endEq)} ({formatInr(delta, true)})
          </p>
        </div>
        <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-300">
          {isMock ? 'MOCK' : `${points.length - 1} ${isDaily ? 'DAYS' : 'TRADES'}`}
        </span>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="mt-3 h-32 w-full overflow-visible"
        role="img"
        aria-label={isDaily ? 'Daily account value' : 'Realized equity curve'}
      >
        <path d={areaPath} fill={fill} />
        <path d={linePath} fill="none" stroke={stroke} strokeWidth="2.2" strokeLinecap="round" />
        {coords.map((c) => (
          <circle
            key={c.point.trade_id}
            cx={c.x}
            cy={c.y}
            r="3"
            fill={c.point.net_pnl_inr >= 0 ? '#34d399' : '#fb7185'}
          >
            <title>
              {`${c.point.session} (${c.point.trade_id}): ${formatInr(c.point.equity_inr)}`}
            </title>
          </circle>
        ))}
      </svg>

      <div className="mt-1 flex justify-between font-mono text-[10px] text-slate-500">
        <span>{points[0].session}</span>
        <span>Min {formatInr(minEq)} • Max {formatInr(maxEq)}</span>
        <span>{points[points.length - 1].session}</span>
      </div>
    </div>
  );
}
