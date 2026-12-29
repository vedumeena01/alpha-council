export interface MethodView {
  idea: string;
  score: { name: string; points: number; detail: string }[];
  entry: string;
  limits: { name: string; value: string }[];
  data: { name: string; source: string; used: boolean; size: string; limit: string }[];
  result: { period: string; start: number; end: number; trades: number; wins: number; hold_percent: number };
}
