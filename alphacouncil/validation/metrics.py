"""Risk statistics for daily NAV and empirical closed-trade sequences."""

from collections.abc import Sequence
from math import sqrt
from statistics import fmean, stdev

import numpy as np

TRADING_SESSIONS = 252
MIN_BOOTSTRAP_TRADES = 20


def trade_metrics(pnls: Sequence[float]) -> dict:
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    return {
        "closed_trades": len(pnls), "wins": len(wins), "losses": len(losses),
        "realized_net_pnl_inr": round(sum(pnls), 2),
        "expectancy_inr": fmean(pnls) if pnls else None,
        "win_rate_pct": 100 * len(wins) / len(pnls) if pnls else None,
        "profit_factor": sum(wins) / -sum(losses) if losses else None,
    }


def performance(equity: Sequence[float]) -> dict:
    if len(equity) < 2 or equity[0] <= 0:
        raise ValueError("Performance requires starting equity and at least one session")
    returns = [right / left - 1 for left, right in zip(equity, equity[1:])] if min(equity[:-1]) > 0 else []
    peak = equity[0]
    drawdown = 0.0
    for value in equity:
        peak = max(peak, value)
        drawdown = max(drawdown, 1 - value / peak)
    volatility = stdev(returns) if len(returns) >= 2 else 0.0
    downside = sqrt(fmean(min(0.0, value) ** 2 for value in returns)) if returns else 0.0
    ratio = equity[-1] / equity[0]
    return {
        "starting_equity_inr": equity[0], "ending_equity_inr": equity[-1], "sessions": len(equity) - 1,
        "total_return_pct": 100 * (ratio - 1),
        "annualized_return_pct": 100 * (ratio ** (TRADING_SESSIONS / len(returns)) - 1) if returns and ratio >= 0 else None,
        "annualized_volatility_pct": 100 * volatility * sqrt(TRADING_SESSIONS) if len(returns) >= 2 else None,
        "max_drawdown_pct": 100 * drawdown,
        "sharpe": sqrt(TRADING_SESSIONS) * fmean(returns) / volatility if volatility > 1e-12 else None,
        "sortino": sqrt(TRADING_SESSIONS) * fmean(returns) / downside if len(returns) >= 2 and downside > 1e-12 else None,
    }


def _drawdowns(wealth: np.ndarray) -> np.ndarray:
    peaks = np.maximum.accumulate(wealth, axis=1)
    return np.max(1 - wealth / peaks, axis=1)


def trade_sequence_stress(
    returns: Sequence[float], *, seed: int, paths: int, horizon: int, block_size: int, ruin_fraction: float,
) -> dict:
    """Sample circular blocks and also permute the observed trades without replacement."""
    params = {
        "seed": seed, "paths": paths, "trade_horizon": horizon, "block_size": block_size,
        "ruin_wealth_fraction": ruin_fraction, "observed_trades": len(returns),
        "minimum_observed_trades": MIN_BOOTSTRAP_TRADES,
    }
    if len(returns) < max(MIN_BOOTSTRAP_TRADES, block_size):
        return {**params, "status": "INSUFFICIENT_CLOSED_TRADES", "risk_of_ruin": None}
    rng = np.random.default_rng(seed)
    factors = np.maximum(0, 1 + np.asarray(returns, dtype=float))
    starts = rng.integers(len(factors), size=(paths, (horizon + block_size - 1) // block_size))
    indices = ((starts[:, :, None] + np.arange(block_size)) % len(factors)).reshape(paths, -1)[:, :horizon]
    wealth = np.column_stack((np.ones(paths), np.cumprod(factors[indices], axis=1)))
    permutation = np.empty((paths, len(factors) + 1))
    permutation[:, 0] = 1
    for i in range(paths):
        permutation[i, 1:] = np.cumprod(rng.permutation(factors))
    ruined = np.min(wealth, axis=1) <= ruin_fraction
    probability = float(np.mean(ruined))
    return {
        **params, "status": "EMPIRICAL_TRADE_STRESS", "risk_of_ruin": probability,
        "ruined_paths": int(np.count_nonzero(ruined)), "monte_carlo_standard_error": sqrt(probability * (1 - probability) / paths),
        "bootstrap_terminal_return_pct_p05": float(np.quantile(wealth[:, -1] - 1, 0.05) * 100),
        "bootstrap_terminal_return_pct_p50": float(np.quantile(wealth[:, -1] - 1, 0.50) * 100),
        "bootstrap_max_drawdown_pct_p95": float(np.quantile(_drawdowns(wealth), 0.95) * 100),
        "permutation_max_drawdown_pct_p95": float(np.quantile(_drawdowns(permutation), 0.95) * 100),
    }
