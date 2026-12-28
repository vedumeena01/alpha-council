export interface MomentumValue {
  session: string;
  equity: number;
  cash: number;
  benchmark: number;
}

export interface MomentumHolding {
  symbol: string;
  shares: number;
  bought: string;
  paid_inr: number;
  last_price: number;
  price_date: string;
  value_inr: number;
  gain_inr: number;
  leaving: boolean;
}

export interface MomentumDecision {
  month: string;
  as_of: string;
  decided_at: string;
  late: boolean;
  ranked: number;
  waiting: boolean;
  sells: string[];
  picks: { symbol: string; gain_pct: number; held: boolean }[];
}

export interface MomentumTrade {
  symbol: string;
  bought: string;
  sold: string;
  shares: number;
  paid: number;
  received: number;
  charges: number;
  net_pnl: number;
  reason: string;
}

export interface MomentumAccount {
  started: boolean;
  starting_capital_inr: number;
  rule_version: string;
  study: {
    period: string;
    rule_year_pct: number;
    benchmark_year_pct: number;
    rule_largest_fall_pct: number;
    benchmark_largest_fall_pct: number;
    passed: boolean;
  };
  status?: string;
  detail?: string;
  session?: string | null;
  equity_inr?: number;
  cash_inr?: number;
  benchmark_inr?: number | null;
  largest_fall_pct?: number;
  curve?: MomentumValue[];
  holdings?: MomentumHolding[];
  decision?: MomentumDecision | null;
  trades?: MomentumTrade[];
  closed_trades?: number;
  won_trades?: number;
  realized_inr?: number;
  events?: { session: string | null; text: string; check: boolean }[];
}
