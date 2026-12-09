import type {
  DashboardSnapshot,
  SourceQueryMode,
  SymbolChartPayload,
} from '../types/dashboard';

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '';

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_BASE}${url}`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    signal,
  });
  if (!response.ok) {
    const text = await response.text().catch(() => '');
    throw new Error(`API ${response.status}: ${text || response.statusText}`);
  }
  return (await response.json()) as T;
}

export function fetchDashboardSnapshot(
  source: SourceQueryMode,
  signal?: AbortSignal
): Promise<DashboardSnapshot> {
  return fetchJson<DashboardSnapshot>(
    `/api/dashboard?source=${encodeURIComponent(source)}`,
    signal
  );
}

export function fetchSymbolChart(
  symbol: string,
  source: SourceQueryMode,
  signal?: AbortSignal
): Promise<SymbolChartPayload> {
  return fetchJson<SymbolChartPayload>(
    `/api/charts/${encodeURIComponent(symbol)}?source=${encodeURIComponent(source)}`,
    signal
  );
}
