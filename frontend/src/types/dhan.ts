export interface DhanOrder {
  symbol: string;
  status: string;
  placed_at: string;
  body: Record<string, string | number>;
}

export interface DhanConnection {
  name: string;
  state: 'BUILT' | 'NEEDS_ACCESS' | 'NOT_BUILT';
  detail: string;
}

export interface SafetyDrill {
  id: string;
  group: string;
  name: string;
  ok: boolean;
  detail: string;
}

export interface DhanView {
  endpoint: string;
  sent: false;
  orders: DhanOrder[];
  problem: string | null;
  limits: { name: string; dhan: string; engine: string }[];
  connections: DhanConnection[];
  drills: { at: string; seconds: number; passed: number; total: number; drills: SafetyDrill[] } | null;
}
