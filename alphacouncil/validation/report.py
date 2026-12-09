"""Execute a fixed validation study and export machine-readable evidence."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import csv
import json
from math import isfinite, prod
from pathlib import Path
import platform
from statistics import fmean
from tempfile import TemporaryDirectory

import numpy as np
import pydantic

from alphacouncil.live.calendar import IST, NseCalendar
from alphacouncil.validation.audit import audit_live_risk, audit_panel, verify_prefix
from alphacouncil.validation.data import DATA_MODE, Panel
from alphacouncil.validation.metrics import performance, trade_metrics, trade_sequence_stress
from alphacouncil.validation.replay import COSTS, Costs, Replay, ReplayLedger, Study, Window, walk_forward


@dataclass(frozen=True)
class StudyConfig:
    capital: float = 100_000
    warmup: int = 60
    step: int = 25
    holdout: int = 40
    seed: int = 20261209
    paths: int = 5000
    horizon: int = 100
    block_size: int = 5
    ruin_fraction: float = 0.50

    def __post_init__(self) -> None:
        if not isfinite(self.capital) or not 1 <= self.capital <= 1e12:
            raise ValueError("Virtual capital must be finite and between 1 and 1e12 INR")
        if not 1 <= self.paths <= 20_000 or not 1 <= self.block_size <= self.horizon <= 500:
            raise ValueError("Bound bootstrap paths to 1–20,000 and horizon to 1–500 with a valid block size")
        if not 0 < self.ruin_fraction < 1 or not 0 <= self.seed < 2**32:
            raise ValueError("Ruin fraction must be between zero and one and seed must be an unsigned 32-bit integer")


def _package_digest() -> str:
    package = Path(__file__).resolve().parents[1]
    digest = sha256()
    for module in sorted(package.rglob("*.py")):
        digest.update(module.relative_to(package).as_posix().encode() + b"\0")
        digest.update(module.read_text(encoding="utf-8").encode() + b"\0")
    return digest.hexdigest()


def _window_metadata(panel: Panel, window: Window) -> dict:
    days = panel.sessions
    return {
        "window": window.name, "prior_start": days[0], "prior_end": days[window.start - 1],
        "evaluation_start": days[window.start], "evaluation_end": days[window.stop - 1],
        "evaluation_sessions": window.stop - window.start, "model_fit": False, "parameter_selection": False,
    }


def _summary(metadata: dict, config: StudyConfig, result: Replay, costs: Costs) -> dict:
    capital = round(config.capital, 2)
    strategy = performance([capital, *(day.equity for day in result.days)])
    buy_and_hold = performance([capital, *(day.buy_and_hold for day in result.days)])
    cash = performance([capital, *(day.cash_benchmark for day in result.days)])
    return {
        **metadata, "scenario": costs.name, "slippage_bps": costs.slippage_bps, "fee_multiplier": costs.fee_multiplier,
        "strategy": {**strategy, **trade_metrics([row.trade.net_pnl for row in result.trades])},
        "buy_and_hold": buy_and_hold, "cash": cash,
        "excess_vs_buy_and_hold_pct_points": strategy["total_return_pct"] - buy_and_hold["total_return_pct"],
        "excess_vs_cash_pct_points": strategy["total_return_pct"] - cash["total_return_pct"],
        "sessions_with_missing_symbols": sum(bool(day.missing_symbols) for day in result.days),
        "risk_halt_sessions": sum(day.entry_halted for day in result.days),
        "open_positions_at_end": len(result.state.positions), "working_orders_at_end": len(result.state.orders),
        "opening_gap_stops": sum(row.exit_event == "OPEN" and "STOP" in row.trade.exit_reason for row in result.trades),
        "ambiguous_stop_first_exits": sum(row.simultaneous_barriers for row in result.trades),
    }


def _trade_rows(window: Window, costs: Costs, result: Replay) -> list[dict]:
    rows = []
    for row in result.trades:
        trade = row.trade
        position = trade.position
        order = position.order
        rows.append({
            "window": window.name, "scenario": costs.name, "order_id": order.order_id, "symbol": order.setup.symbol,
            "entry_session": position.entry_at.astimezone(IST).date(), "exit_session": trade.exit_at.astimezone(IST).date(),
            "exit_phase": row.exit_event, "exit_reason": trade.exit_reason, "shares": position.shares,
            "entry_price_inr": position.entry_price, "exit_price_inr": trade.exit_price,
            "entry_equity_inr": row.entry_equity, "initial_stop_inr": order.setup.stop_loss,
            "target_inr": order.setup.target_price, "gross_pnl_inr": trade.gross_pnl, "net_pnl_inr": trade.net_pnl,
            "fees_inr": round(position.entry_fee + trade.exit_fee, 2),
            "adverse_slippage_inr": round(position.entry_slippage + trade.exit_slippage, 2),
            "stop_shortfall_inr": round(row.stop_shortfall, 2), "both_barriers_touched": row.simultaneous_barriers,
        })
    return rows


def _symbol_rows(panel: Panel, window: Window, config: StudyConfig, result: Replay) -> list[dict]:
    ledger = ReplayLedger(panel.symbols, config.capital, COSTS[0])
    rows = []
    for symbol in panel.symbols:
        position = result.state.positions.get(symbol)
        notional = 0.0
        unrealized = 0.0
        if position:
            mark = result.state.quotes[symbol].price
            notional = mark * position.shares
            unrealized = (notional - position.entry_price * position.shares - position.entry_fee
                          - ledger.fee(position.shares, mark, buy=False))
        rows.append({
            "window": window.name, "symbol": symbol,
            **trade_metrics([row.trade.net_pnl for row in result.trades if row.trade.position.order.setup.symbol == symbol]),
            "end_exposure_inr": round(notional, 2), "end_net_unrealized_inr": round(unrealized, 2),
        })
    return rows


def _regime_rows(window: Window, capital: float, result: Replay) -> list[dict]:
    values = defaultdict(list)
    previous_equity = previous_benchmark = capital
    for day in result.days:
        if previous_equity > 0 and previous_benchmark > 0:
            values[day.regime].append((day.equity / previous_equity - 1, day.buy_and_hold / previous_benchmark - 1))
        previous_equity, previous_benchmark = day.equity, day.buy_and_hold
    return [{
        "window": window.name, "regime": regime, "sessions": len(returns),
        "mean_strategy_daily_return_pct": 100 * fmean(strategy for strategy, _ in returns),
        "mean_benchmark_daily_return_pct": 100 * fmean(bh for _, bh in returns),
        "sampled_strategy_compound_return_pct": 100 * (prod(1 + strategy for strategy, _ in returns) - 1),
    } for regime, returns in sorted(values.items())]


def _linked_curve(capital: float, runs: list[Replay], field: str) -> list[float]:
    equity = [capital]
    for run in runs:
        scale = equity[-1] / capital
        equity.extend(getattr(day, field) * scale for day in run.days)
    return equity


def collect(panel: Panel, calendar: NseCalendar, config: StudyConfig, revision: str | None = None) -> dict:
    windows = walk_forward(len(panel.sessions), config.warmup, config.step, config.holdout)
    study = Study(panel, calendar, config.capital)
    summaries, curves, trades, symbols, regimes, prefix_checks = [], [], [], [], [], []
    baseline: list[Replay] = []
    for window in windows:
        meta = _window_metadata(panel, window)
        for costs in COSTS:
            result = study.run(window, costs)
            summaries.append(_summary(meta, config, result, costs))
            curves.extend({"window": window.name, "scenario": costs.name, **asdict(day)} for day in result.days)
            trades.extend(_trade_rows(window, costs, result))
            if costs == COSTS[0]:
                baseline.append(result)
                symbols.extend(_symbol_rows(panel, window, config, result))
                regimes.extend(_regime_rows(window, round(config.capital, 2), result))
                prefix_checks.append(verify_prefix(study, window, result))

    capital = round(config.capital, 2)
    development, final = baseline[:-1], baseline[-1]

    def stress(runs: list[Replay]) -> dict:
        returns = [row.trade.net_pnl / row.entry_equity for run in runs for row in run.trades if row.entry_equity > 0]
        return trade_sequence_stress(returns, seed=config.seed, paths=config.paths, horizon=config.horizon,
                                     block_size=config.block_size, ruin_fraction=config.ruin_fraction)

    return {
        "report_version": 1, "data_mode": panel.mode, "is_exchange_data": panel.mode == DATA_MODE,
        "real_money_trading_enabled": False, "currency": "INR",
        "strategy": "Alpha Council V2 daily demand-zone scan and virtual paper ledger",
        "configuration": asdict(config),
        "reproducibility": {"git_revision": revision, "package_sha256": _package_digest(),
                            "python": platform.python_version(), "numpy": np.__version__, "pydantic": pydantic.__version__},
        "data": {"fingerprint": panel.fingerprint, "symbols": panel.symbols, "start": panel.sessions[0],
                 "end": panel.sessions[-1], "archives": [asdict(source) for source in panel.sources]},
        "assumptions": {
            "session_frequency": 252, "risk_free_rate": 0, "cash_benchmark_rate": 0,
            "prices": "Unadjusted exchange session OHLCV, no dividends or split adjustment",
            "strategy_tuning": "Fixed before the study. Sensitivity scenarios do not select parameters.",
            "window_reset": "Independent capital and flat inventory; prior candles supply warmup only",
            "execution": "Daily OHLC scenario; gap exits at the opening observation, adverse stops first",
            "benchmark": "Equal allocations bought at each evaluation's first open, uninvested sleeves stay in cash",
            "terminal_valuation": "Mark to observed closes net of estimated exit fees; open positions are not force closed",
            "inference": "Descriptive price-only study on a static universe, subject to survivorship and corporate-action bias",
            "bootstrap": "Circular blocks of closed-trade net P&L divided by capital at entry; gaps and regime dependence are incomplete",
        },
        "audit": {"data": audit_panel(panel, calendar), "lookahead": prefix_checks, "live_stop_and_restart": audit_live_risk()},
        "walk_forward_linked_baseline": {
            "strategy": performance(_linked_curve(capital, development, "equity")),
            "buy_and_hold": performance(_linked_curve(capital, development, "buy_and_hold")),
            "cash": performance(_linked_curve(capital, development, "cash_benchmark")),
            "trades": trade_metrics([row.trade.net_pnl for run in development for row in run.trades]),
        },
        "monte_carlo": {"walk_forward": stress(development), "final_holdout": stress([final])},
        "windows": summaries, "daily_equity": curves, "trades": trades, "symbols": symbols, "regimes": regimes,
    }


def _csv_cell(value):
    if isinstance(value, (date, tuple, list)):
        return value.isoformat() if isinstance(value, date) else json.dumps(value, separators=(",", ":"))
    return value


def _write_csv(path: Path, rows: list[dict], empty_fields: tuple[str, ...] = ()) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row)) or list(empty_fields)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: _csv_cell(value) for key, value in row.items()} for row in rows)


def write_report(report: dict, output: Path) -> None:
    if output.exists():
        raise ValueError("Choose a new report output directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    label = {"data_mode": report["data_mode"], "dataset_fingerprint": report["data"]["fingerprint"]}
    with TemporaryDirectory(prefix="alpha-report-", dir=output.parent) as temporary:
        staged = Path(temporary) / "report"
        staged.mkdir()
        (staged / "report.json").write_text(json.dumps(report, indent=2, default=str, allow_nan=False) + "\n",
                                           encoding="utf-8", newline="\n")
        rows = []
        for row in report["windows"]:
            nested = ("strategy", "buy_and_hold", "cash")
            flat = {key: value for key, value in row.items() if key not in nested}
            flat.update({f"{group}_{key}": value for group in nested for key, value in row[group].items()})
            rows.append({**label, **flat})
        _write_csv(staged / "windows.csv", rows)
        for table, fields in (("daily_equity", ()), ("trades", ("window", "scenario", "symbol", "net_pnl_inr")),
                              ("symbols", ()), ("regimes", ())):
            _write_csv(staged / f"{table}.csv", [{**label, **row} for row in report[table]], (*label, *fields))
        staged.rename(output)
