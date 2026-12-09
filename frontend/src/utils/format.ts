export function formatInr(value: number | null | undefined, signed = false): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '—';
  }
  const absFormatted = new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(value));
  if (signed) {
    const sign = value > 0 ? '+' : value < 0 ? '-' : '';
    return `${sign}₹${absFormatted}`;
  }
  return value < 0 ? `-₹${absFormatted}` : `₹${absFormatted}`;
}

export function formatPct(value: number | null | undefined, signed = false): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return '—';
  }
  const prefix = signed && value > 0 ? '+' : '';
  return `${prefix}${value.toFixed(2)}%`;
}

export function formatCompactVolume(vol: number | null | undefined): string {
  if (vol === null || vol === undefined || Number.isNaN(vol)) {
    return '—';
  }
  if (vol >= 1_000_000) {
    return `${(vol / 1_000_000).toFixed(2)}M`;
  }
  if (vol >= 1_000) {
    return `${(vol / 1_000).toFixed(1)}K`;
  }
  return vol.toFixed(0);
}

export function pnlColorClass(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'text-slate-400';
  if (value > 0) return 'text-emerald-400';
  if (value < 0) return 'text-rose-400';
  return 'text-slate-300';
}
