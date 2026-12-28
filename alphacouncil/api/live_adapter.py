"""Read-only telemetry adapter for Codex's real-market paper trading runtime."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from statistics import fmean
import time
from typing import Callable, Dict, List, Optional

from pydantic import ValidationError

from alphacouncil.alpha.sector_engine import trading_sector
from alphacouncil.api.contracts import RealMarketRuntimeTelemetryContract
from alphacouncil.api.errors import (
    CheckpointReadError,
    CheckpointValidationError,
    RevisionMismatchError,
    build_disconnected_snapshot,
    sqlite_has_table,
)
from alphacouncil.api.mock_data import build_symbol_chart_payload, scan_signals_for_universe
from alphacouncil.api.engine_view import build_engine
from alphacouncil.api.schemas import (
    ActivePositionItem,
    BotActivityLogItem,
    CheckpointActivity,
    ConnectionStatusResponse,
    DashboardSnapshotResponse,
    EquityCurvePoint,
    ExposureItem,
    HealthResponse,
    KillSwitchStatus,
    PendingOrderItem,
    PortfolioOverviewResponse,
    RiskLimitsSummary,
    RiskPanelResponse,
    SafetyMetadata,
    SectorExposureItem,
    SymbolChartResponse,
    TradeHistoryItem,
)
from alphacouncil.data.feed import Bar
from alphacouncil.live.calendar import IST
from alphacouncil.live.strategy import WARMUP_BARS
from alphacouncil.live.telemetry import read_telemetry

_READ_RETRY_ATTEMPTS = 3
_DEFAULT_CANDLE_LIMIT = 500


def _parse_iso(ts: str) -> datetime:
    normalized = f"{ts[:-1]}+00:00" if ts.endswith("Z") else ts
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _to_ist_date(iso_ts: str):
    return _parse_iso(iso_ts).astimezone(IST).date()


def _daily_candles_to_bars(raw_candles: List[dict]) -> List[Bar]:
    """Converts real DailyCandle payloads to Bar records using strategy ATR/ADV math."""
    ranges: List[float] = []
    bars: List[Bar] = []
    for idx, candle in enumerate(raw_candles):
        high = float(candle["high"])
        low = float(candle["low"])
        open_px = float(candle["open"])
        close_px = float(candle["close"])
        volume = float(candle["volume"])
        if idx == 0:
            ranges.append(high - low)
        else:
            prev_close = float(raw_candles[idx - 1]["close"])
            ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
        atr14 = fmean(ranges[idx - 13 : idx + 1]) if idx >= 14 else (high - low)
        vol_slice = [float(c["volume"]) for c in raw_candles[max(0, idx - 19) : idx + 1]]
        adv20 = fmean(vol_slice) if vol_slice else volume
        bars.append(
            Bar(
                symbol=str(candle["symbol"]).upper(),
                timestamp=str(candle["session"]),
                open=round(open_px, 4),
                high=round(high, 4),
                low=round(low, 4),
                close=round(close_px, 4),
                volume=volume,
                atr14=round(float(atr14), 4),
                adv20=round(float(adv20), 2),
                upper_circuit=0.0,
                lower_circuit=0.0,
            )
        )
    return bars


class LiveTelemetryAdapter:
    """Reads committed real-market paper telemetry via alphacouncil.live.telemetry."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        candle_limit: int = _DEFAULT_CANDLE_LIMIT,
        clock: Optional[Callable[[], datetime]] = None,
    ):
        self.db_path = Path(db_path)
        self.candle_limit = candle_limit
        self._clock = clock

    def _current_utc(self) -> Optional[datetime]:
        return self._clock() if self._clock is not None else None

    def _read_live_payload(self) -> tuple[Optional[dict], Optional[str], Optional[float], List[str]]:
        """Reads a single atomic revision using read_telemetry() with transient lock retries."""
        if not self.db_path.exists():
            return (
                None,
                None,
                None,
                [
                    f"Real-market paper database '{self.db_path}' was not found. "
                    "Start `python -m alphacouncil.live run --config <config.json> --db "
                    f"{self.db_path}` to begin streaming live NSE market data."
                ],
            )

        stat = self.db_path.stat()
        mtime_dt = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        now_dt = self._current_utc() or datetime.now(timezone.utc)
        mtime_iso = mtime_dt.isoformat()
        age_seconds = max(0.0, round((now_dt - mtime_dt).total_seconds(), 2))

        last_err: Optional[Exception] = None
        for attempt in range(_READ_RETRY_ATTEMPTS):
            try:
                tel = read_telemetry(
                    self.db_path,
                    now=self._current_utc(),
                    candle_limit=self.candle_limit,
                )
                return tel, mtime_iso, age_seconds, []
            except sqlite3.OperationalError as exc:
                msg = str(exc).lower()
                if "no such table: live_checkpoint" in msg:
                    if sqlite_has_table(self.db_path, "checkpoint"):
                        raise CheckpointValidationError(
                            f"Database '{self.db_path}' uses synthetic replay schema ('checkpoint'), "
                            "not real-market live telemetry ('live_checkpoint')."
                        ) from exc
                    return (
                        None,
                        mtime_iso,
                        age_seconds,
                        [
                            f"SQLite file '{self.db_path}' exists but does not contain 'live_checkpoint' yet."
                        ],
                    )
                last_err = exc
                if ("locked" in msg or "busy" in msg) and attempt < _READ_RETRY_ATTEMPTS - 1:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise CheckpointReadError(
                    f"Unable to read live SQLite telemetry '{self.db_path}': {exc}",
                    status_code=503,
                ) from exc
            except sqlite3.DatabaseError as exc:
                raise CheckpointValidationError(
                    f"Corrupt or unreadable live SQLite database '{self.db_path}': {exc}",
                ) from exc
            except ValueError as exc:
                if "has not recorded a process heartbeat" in str(exc):
                    return (
                        None,
                        mtime_iso,
                        age_seconds,
                        [
                            f"Live SQLite database '{self.db_path}' is initialized and waiting for "
                            "the first committed runtime heartbeat."
                        ],
                    )
                raise CheckpointValidationError(
                    f"Invalid real-market telemetry in '{self.db_path}': {exc}",
                ) from exc
            except (json.JSONDecodeError, ValidationError, TypeError, KeyError) as exc:
                raise CheckpointValidationError(
                    f"Corrupt or invalid real-market telemetry payload: {exc}",
                ) from exc

        raise CheckpointReadError(
            f"Unable to read live SQLite telemetry after retries: {last_err}",
            status_code=503,
        )

    def _validate_and_unpack(self, tel: dict) -> RealMarketRuntimeTelemetryContract:
        try:
            contract = RealMarketRuntimeTelemetryContract.model_validate(tel)
        except ValidationError as exc:
            raise CheckpointValidationError(
                f"Real-market telemetry failed contract validation: {exc}",
            ) from exc
        if contract.read_only is not True or contract.real_money_trading_enabled is not False:
            raise CheckpointValidationError(
                "Safety boundary violated: live telemetry must enforce read_only=True and "
                "real_money_trading_enabled=False.",
            )
        return contract

    def _build_universe_bars(self, tel: dict) -> Dict[str, List[Bar]]:
        candles_by_symbol = tel.get("candles_by_symbol", {})
        result: Dict[str, List[Bar]] = {}
        for sym in tel.get("symbols", []):
            raw_list = candles_by_symbol.get(sym, [])
            result[sym] = _daily_candles_to_bars(raw_list) if raw_list else []
        return result

    def _assemble_snapshot(
        self,
        tel: dict,
        contract: RealMarketRuntimeTelemetryContract,
        mtime_iso: Optional[str],
        age_seconds: Optional[float],
    ) -> DashboardSnapshotResponse:
        now_iso = str(tel["last_checked_utc"])
        safety_raw = dict(tel["safety"])
        recording = tel.get("recording")
        prefix = "REC" if recording else "LIVE"
        safety = SafetyMetadata(
            read_only=True,
            real_money_trading_enabled=False,
            execution_mode=contract.execution_mode,
            data_source="RECORDED_MARKET_RUNTIME" if recording else "REAL_MARKET_PAPER_RUNTIME",
            is_mock=False,
            is_synthetic_replay=False,
            is_simulation=True,
            mode_label=str(safety_raw.get("mode_label") or "PAPER TRADING • DHAN MARKET DATA"),
            safety_notice=(
                "RECORDED NSE PRICES REPLAYED ON A SIMULATED CLOCK • NOT LIVE • "
                "REAL-MONEY EXECUTION PERMANENTLY DISABLED"
            ) if recording else (
                "REAL-MARKET PAPER RUNTIME TELEMETRY (DhanHQ V2) • "
                "READ-ONLY SQLITE READER • REAL-MONEY EXECUTION PERMANENTLY DISABLED"
            ),
        )

        tel_port = tel["portfolio"]
        starting_capital = float(tel_port["starting_capital_inr"])
        cash_inr = float(tel_port["cash_inr"])
        reserved_cash = float(tel_port["reserved_cash_inr"])
        available_cash = float(tel_port["available_cash_inr"])
        mtm_equity = float(tel_port["mark_to_market_equity_inr"])
        peak_equity = float(tel_port["peak_equity_inr"])
        market_exposure = float(tel_port["current_market_exposure_inr"])
        marks_fresh = bool(tel_port["marks_fresh"])
        latest_ticks: Dict[str, dict] = tel.get("latest_ticks", {})

        active_positions: List[ActivePositionItem] = []
        open_entry_fees = 0.0
        for sym, pos in tel.get("positions", {}).items():
            order = pos["order"]
            setup = order["setup"]
            shares = int(pos["shares"])
            entry_price = float(pos["entry_price"])
            entry_fee = float(pos["entry_fee"])
            open_entry_fees += entry_fee
            stop_now = float(pos["stop"])
            initial_stop = float(setup["stop_loss"])
            target_px = float(setup["target_price"])
            entry_dt_ist = _to_ist_date(str(pos["entry_at"]))
            tick_info = latest_ticks.get(sym)
            current_price = float(tick_info["price"]) if tick_info is not None else None
            market_value = round(current_price * shares, 2) if current_price is not None else None
            unrealized_pnl = (
                round((current_price - entry_price) * shares, 2)
                if current_price is not None
                else None
            )
            unrealized_pct = (
                round(((current_price - entry_price) / entry_price) * 100.0, 2)
                if current_price is not None and entry_price > 0
                else None
            )
            is_trailed = stop_now > initial_stop
            open_risk_inr = round(shares * max(0.0, (current_price or entry_price) - stop_now), 2)
            active_positions.append(
                ActivePositionItem(
                    trade_id=f"{prefix}-POS-{int(order['order_id']):03d}",
                    symbol=sym,
                    sector=str(setup["sector"]),
                    entry_date=entry_dt_ist.isoformat(),
                    entry_price=entry_price,
                    current_price=current_price,
                    current_stop_loss=stop_now,
                    initial_stop_loss=initial_stop,
                    target_price=target_px,
                    shares=shares,
                    entry_notional_inr=round(entry_price * shares, 2),
                    market_value_inr=market_value,
                    unrealized_pnl_inr=unrealized_pnl,
                    unrealized_pnl_pct=unrealized_pct,
                    allocated_risk_inr=float(setup["allocated_risk_inr"]),
                    current_open_risk_inr=open_risk_inr,
                    trade_score=float(setup["trade_score"]),
                    freshness_score=float(setup["freshness_score"]),
                    strength_score=float(setup["strength_score"]),
                    base_score=float(setup["base_score"]),
                    sector_support_active=bool(setup["sector_support_active"]),
                    entry_bar_index=int(setup.get("placed_bar_idx", 0)),
                    holding_sessions=None,
                    is_risk_free_trailed=is_trailed,
                    is_mock=False,
                    is_simulation=True,
                )
            )

        pending_orders: List[PendingOrderItem] = []
        for sym, ord_item in tel.get("pending_orders", {}).items():
            setup = ord_item["setup"]
            shares = int(ord_item["shares"])
            limit_px = float(setup["limit_price"])
            sl_px = float(setup["stop_loss"])
            tgt_px = float(setup["target_price"])
            risk_per_share = abs(limit_px - sl_px)
            planned_rrr = round(abs(tgt_px - limit_px) / risk_per_share, 2) if risk_per_share > 0 else 0.0
            placed_dt_ist = _to_ist_date(str(ord_item["placed_at"]))
            tick_info = latest_ticks.get(sym)
            current_price = float(tick_info["price"]) if tick_info is not None else None
            dist_pct = (
                round(((current_price - limit_px) / current_price) * 100.0, 2)
                if current_price is not None and current_price > 0
                else None
            )
            pending_orders.append(
                PendingOrderItem(
                    symbol=sym,
                    sector=str(setup["sector"]),
                    placed_date=placed_dt_ist.isoformat(),
                    limit_price=limit_px,
                    current_price=current_price,
                    distance_to_limit_pct=dist_pct,
                    stop_loss=sl_px,
                    target_price=tgt_px,
                    planned_rrr=planned_rrr,
                    shares=shares,
                    order_notional_inr=round(limit_px * shares, 2),
                    trade_score=float(setup["trade_score"]),
                    freshness_score=float(setup["freshness_score"]),
                    strength_score=float(setup["strength_score"]),
                    base_score=float(setup["base_score"]),
                    sector_support_active=bool(setup["sector_support_active"]),
                    allocated_risk_inr=float(setup["allocated_risk_inr"]),
                    placed_bar_idx=int(setup.get("placed_bar_idx", 0)),
                    expiry_bars=int(setup.get("expiry_bars", 15)),
                    sessions_remaining=None,
                    is_mock=False,
                    is_simulation=True,
                )
            )

        # The journal is in entry order. Process closed trades in exit order for the curve.
        raw_trades_chronological = sorted(
            tel.get("recent_trades", []), key=lambda tr: _parse_iso(str(tr["exit_at"]))
        )
        trades: List[TradeHistoryItem] = []
        for tr in raw_trades_chronological:
            pos = tr["position"]
            order = pos["order"]
            setup = order["setup"]
            shares = int(pos["shares"])
            entry_price = float(pos["entry_price"])
            entry_fee = float(pos["entry_fee"])
            exit_fee = float(tr["exit_fee"])
            stop_loss = float(setup["stop_loss"])
            target_price = float(setup["target_price"])
            entry_dt_ist = _to_ist_date(str(pos["entry_at"]))
            exit_dt_ist = _to_ist_date(str(tr["exit_at"]))
            alloc_risk = float(setup["allocated_risk_inr"])
            net_pnl = float(tr["net_pnl"])
            risk_per_share = abs(entry_price - stop_loss)
            planned_rrr = round(abs(target_price - entry_price) / risk_per_share, 2) if risk_per_share > 0 else 0.0
            realized_rrr = round(net_pnl / alloc_risk, 2) if alloc_risk > 0 else 0.0
            trades.append(
                TradeHistoryItem(
                    trade_id=f"{prefix}-TRD-{int(order['order_id']):03d}",
                    symbol=str(setup["symbol"]),
                    sector=str(setup["sector"]),
                    entry_date=entry_dt_ist.isoformat(),
                    entry_price=entry_price,
                    nominal_stop_loss=stop_loss,
                    target_price=target_price,
                    planned_rrr=planned_rrr,
                    trade_score=float(setup["trade_score"]),
                    freshness_score=float(setup["freshness_score"]),
                    strength_score=float(setup["strength_score"]),
                    base_score=float(setup["base_score"]),
                    sector_support_active=bool(setup["sector_support_active"]),
                    shares=shares,
                    allocated_notional=round(shares * entry_price, 2),
                    allocated_risk_inr=alloc_risk,
                    allocated_risk_pct=(
                        round((alloc_risk / starting_capital) * 100.0, 2)
                        if starting_capital > 0
                        else 0.0
                    ),
                    exit_date=exit_dt_ist.isoformat(),
                    exit_price=float(tr["exit_price"]),
                    exit_reason=str(tr["exit_reason"]),
                    gross_pnl_inr=float(tr["gross_pnl"]),
                    total_friction_inr=round(entry_fee + exit_fee, 2),
                    net_pnl_inr=net_pnl,
                    realized_rrr=realized_rrr,
                    gap_slippage_inr=0.0,
                    holding_period_days=max(0, (exit_dt_ist - entry_dt_ist).days),
                    is_simulation=True,
                    simulation_environment=contract.execution_mode,
                    is_closed=True,
                    is_mock=False,
                )
            )

        deployed_notional = round(sum(p.entry_notional_inr for p in active_positions), 2)
        realized_equity = round(cash_inr + deployed_notional + open_entry_fees, 2)
        unrealized_pnl = round(mtm_equity - realized_equity, 2)
        closed_count_total = int(tel_port["closed_trades_count"])
        gross_realized = round(sum(t.gross_pnl_inr for t in trades), 2)
        total_friction = round(sum(t.total_friction_inr for t in trades), 2)
        net_realized = round(sum(t.net_pnl_inr for t in trades), 2)
        wins = [t for t in trades if t.net_pnl_inr > 0]
        losses = [t for t in trades if t.net_pnl_inr <= 0]
        win_rate = round((len(wins) / len(trades)) * 100.0, 2) if trades else 0.0
        net_losses = abs(sum(t.net_pnl_inr for t in losses))
        profit_factor = round(sum(t.net_pnl_inr for t in wins) / net_losses, 2) if net_losses > 0 else None
        avg_rrr = round(sum(t.realized_rrr for t in trades) / len(trades), 2) if trades else 0.0

        start_session = (
            str(tel.get("history_as_of_session") or tel.get("current_session") or "START")
        )
        equity_curve: List[EquityCurvePoint] = [
            EquityCurvePoint(
                step_index=0,
                session=start_session,
                trade_id="ACCOUNT-START",
                equity_inr=round(starting_capital, 2),
                net_pnl_inr=0.0,
                drawdown_pct=0.0,
            )
        ]
        running_eq = starting_capital
        running_peak = starting_capital
        max_dd_pct = 0.0
        for idx, t in enumerate(trades, start=1):
            running_eq = round(running_eq + t.net_pnl_inr, 2)
            running_peak = max(running_peak, running_eq)
            dd = round(((running_peak - running_eq) / running_peak) * 100.0, 2) if running_peak > 0 else 0.0
            max_dd_pct = max(max_dd_pct, dd)
            equity_curve.append(
                EquityCurvePoint(
                    step_index=idx,
                    session=t.exit_date,
                    trade_id=t.trade_id,
                    equity_inr=running_eq,
                    net_pnl_inr=t.net_pnl_inr,
                    drawdown_pct=dd,
                )
            )

        # Daily valuations include open positions, so they replace the closed-trade curve.
        if tel.get("daily_equity"):
            equity_curve = [equity_curve[0].model_copy(update={
                "equity_inr": round(starting_capital, 2), "session": tel["daily_equity"][0]["session"],
            })]
            running_peak = previous_equity = starting_capital
            max_dd_pct = 0.0
            for idx, day in enumerate(tel["daily_equity"], start=1):
                # The low may precede this session's gains, so compare it with the earlier peak.
                max_dd_pct = max(max_dd_pct, round((1 - day["low"] / running_peak) * 100.0, 2))
                running_peak = max(running_peak, day["equity"])
                equity_curve.append(
                    EquityCurvePoint(
                        step_index=idx,
                        session=day["session"],
                        trade_id=f"DAY-{day['session']}",
                        equity_inr=day["equity"],
                        net_pnl_inr=round(day["equity"] - previous_equity, 2),
                        drawdown_pct=round((1 - day["equity"] / running_peak) * 100.0, 2),
                    )
                )
                previous_equity = day["equity"]

        committed_capital = deployed_notional + reserved_cash
        cash_util = (
            round((committed_capital / mtm_equity) * 100.0, 2)
            if mtm_equity > 0
            else 0.0
        )
        net_total_pnl = round(mtm_equity - starting_capital, 2)
        return_pct = (
            round((net_total_pnl / starting_capital) * 100.0, 2)
            if starting_capital > 0
            else 0.0
        )

        portfolio = PortfolioOverviewResponse(
            starting_capital_inr=starting_capital,
            realized_equity_inr=realized_equity,
            unrealized_pnl_inr=unrealized_pnl,
            mark_to_market_equity_inr=mtm_equity,
            peak_equity_inr=peak_equity,
            deployed_notional_inr=deployed_notional,
            current_market_exposure_inr=market_exposure,
            available_cash_inr=available_cash,
            reserved_cash_inr=reserved_cash,
            marks_fresh=marks_fresh,
            cash_utilization_pct=cash_util,
            gross_realized_pnl_inr=gross_realized,
            total_friction_inr=total_friction,
            net_realized_pnl_inr=net_realized,
            net_total_pnl_inr=net_total_pnl,
            return_on_starting_capital_pct=return_pct,
            open_positions_count=int(tel_port["open_positions_count"]),
            pending_orders_count=int(tel_port["pending_orders_count"]),
            closed_trades_count=closed_count_total,
            winning_trades_count=len(wins),
            losing_trades_count=len(losses),
            win_rate_pct=win_rate,
            profit_factor=profit_factor,
            average_realized_rrr=avg_rrr,
            max_drawdown_pct=max_dd_pct,
            gap_down_events_count=0,
            total_gap_slippage_inr=0.0,
            equity_curve=equity_curve,
            safety=safety,
        )

        # Risk & Kill Switch
        tel_risk = tel["risk"]
        is_halted = bool(tel_risk["is_session_halted"])
        is_frozen = bool(tel_risk["is_strategy_frozen"])
        intra_hwm = float(tel_risk["intraday_hwm_inr"])
        month_hwm = float(tel_risk["monthly_hwm_inr"])
        dd_intra = (
            round(max(0.0, (intra_hwm - mtm_equity) / intra_hwm) * 100.0, 2)
            if intra_hwm > 0
            else 0.0
        )
        dd_month = (
            round(max(0.0, (month_hwm - mtm_equity) / month_hwm) * 100.0, 2)
            if month_hwm > 0
            else 0.0
        )
        if is_frozen:
            ks_label = "STRATEGY_FROZEN"
        elif is_halted:
            ks_label = "SESSION_HALTED"
        else:
            ks_label = "NOMINAL"
        ks_action = str(tel_risk.get("action_taken") or "NONE")
        if ks_action == "NONE":
            ks_action = "NOMINAL: Drawdown within 2.0% intraday / 6.0% monthly bounds."
        if tel_risk["is_operator_stopped"]:
            ks_label = "OPERATOR_STOPPED"
            ks_action = "The operator stopped new entries. Holdings keep their stops and targets."

        kill_switch = KillSwitchStatus(
            status_label=ks_label,
            is_session_halted=is_halted,
            is_strategy_frozen=is_frozen,
            intraday_hwm=round(intra_hwm, 2),
            monthly_hwm=round(month_hwm, 2),
            current_equity=round(mtm_equity, 2),
            intraday_drawdown_pct=dd_intra,
            monthly_drawdown_pct=dd_month,
            halted_sessions=1 if is_halted else 0,
            action_taken=ks_action,
            audit_log=[],
            safety=safety,
        )

        eq_basis = mtm_equity if mtm_equity > 0 else (realized_equity if realized_equity > 0 else 1.0)
        symbol_exposures: List[ExposureItem] = []
        sector_totals: Dict[str, float] = {}
        sector_counts: Dict[str, int] = {}
        open_risk_inr = 0.0
        worst_gap_stress_pct = 0.0
        for pos in active_positions:
            notional = pos.market_value_inr if pos.market_value_inr is not None else pos.entry_notional_inr
            pct = round((notional / eq_basis) * 100.0, 2)
            symbol_exposures.append(
                ExposureItem(
                    symbol=pos.symbol,
                    sector=pos.sector,
                    notional_inr=notional,
                    pct_of_equity=pct,
                    limit_pct=20.0,
                    breached=pct > 20.0,
                )
            )
            sector_totals[pos.sector] = sector_totals.get(pos.sector, 0.0) + notional
            sector_counts[pos.sector] = sector_counts.get(pos.sector, 0) + 1
            open_risk_inr += pos.current_open_risk_inr
            mark_px = pos.current_price if pos.current_price is not None else pos.entry_price
            stress_pct = ((pos.shares * abs(mark_px - pos.current_stop_loss) * 2.0) / eq_basis) * 100.0
            worst_gap_stress_pct = max(worst_gap_stress_pct, round(stress_pct, 2))

        sector_exposures = [
            SectorExposureItem(
                sector=sec,
                notional_inr=round(tot, 2),
                pct_of_equity=round((tot / eq_basis) * 100.0, 2),
                limit_pct=30.0,
                position_count=sector_counts[sec],
                breached=((tot / eq_basis) * 100.0) > 30.0,
            )
            for sec, tot in sorted(sector_totals.items())
        ]
        max_sym = max(symbol_exposures, key=lambda x: x.pct_of_equity, default=None)
        max_sec = max(sector_exposures, key=lambda x: x.pct_of_equity, default=None)
        current_open_risk_pct = round((open_risk_inr / eq_basis) * 100.0, 2)
        risk_panel = RiskPanelResponse(
            kill_switch=kill_switch,
            limits=RiskLimitsSummary(
                current_max_single_stock_pct=max_sym.pct_of_equity if max_sym else 0.0,
                max_single_stock_symbol=max_sym.symbol if max_sym else None,
                current_max_sector_pct=max_sec.pct_of_equity if max_sec else 0.0,
                max_sector_name=max_sec.sector if max_sec else None,
                current_open_risk_pct=current_open_risk_pct,
                remaining_open_risk_pct=round(max(0.0, 3.0 - current_open_risk_pct), 2),
                current_worst_gap_stress_pct=worst_gap_stress_pct,
            ),
            symbol_exposures=symbol_exposures,
            sector_exposures=sector_exposures,
            circuit_checks=[],
            earnings_windows=[],
            safety=safety,
        )

        # Build historical candles & demand zone signals strictly from committed real candles.
        universe_bars = self._build_universe_bars(tel)
        symbols_list = list(tel.get("symbols", []))
        live_price_map: Dict[str, Optional[float]] = {
            sym: (float(latest_ticks[sym]["price"]) if sym in latest_ticks else None)
            for sym in symbols_list
        }
        bars_ready = {
            sym: bars for sym, bars in universe_bars.items() if len(bars) >= 20
        }
        max_cursor = max((len(b) for b in bars_ready.values()), default=0)
        signals = (
            scan_signals_for_universe(
                universe_data=bars_ready,
                cursor_idx=max_cursor,
                active_symbols={p.symbol for p in active_positions},
                pending_symbols={o.symbol for o in pending_orders},
                is_mock=False,
                live_prices=live_price_map,
            )
            if bars_ready
            else []
        )

        # A held or waiting stock follows the plan it was bought on, not the zone found today.
        plans = {o.symbol: (o.limit_price, o.stop_loss, o) for o in pending_orders}
        plans |= {p.symbol: (p.entry_price, p.current_stop_loss, p) for p in active_positions}
        for index, signal in enumerate(signals):
            if signal.symbol not in plans:
                continue
            entry, stop, item = plans[signal.symbol]
            price = signal.current_price
            held = isinstance(item, ActivePositionItem)
            signals[index] = signal.model_copy(update={
                "signal_status": "IN_POSITION" if held else "PENDING_ORDER",
                "proximal_line": round(entry, 2), "stop_loss": round(stop, 2), "target_price": item.target_price,
                "trade_score": item.trade_score, "freshness_score": item.freshness_score,
                "strength_score": item.strength_score, "base_score": item.base_score,
                "sector_support_active": item.sector_support_active,
                "distance_to_entry_pct": round((price - entry) / price * 100, 2) if price else None,
                "rationale": (
                    f"Holding {item.shares} shares since {item.entry_date}." if held
                    else f"Limit order for {item.shares} shares waiting since {item.placed_date}."
                ),
            })

        hb_status = contract.process_heartbeat_status
        feed_status = contract.feed_status
        session_open = bool(tel.get("session_open", False))
        checkpoint_activity: CheckpointActivity = (
            "RECENTLY_UPDATED"
            if hb_status == "ALIVE" and session_open and feed_status in ("LIVE_FEED_FRESH", "RECORDED_PRICES")
            else {"ALIVE": "IDLE_OR_PAUSED", "COMPLETED": "COMPLETED"}.get(hb_status, "UNAVAILABLE")
        )
        warnings: List[str] = []
        if not marks_fresh and active_positions and recording is None:
            warnings.append(
                "Market marks are not currently fresh; open positions show last committed Dhan quote."
            )
        for paused_symbol, reason in sorted((tel.get("paused_symbols") or {}).items()):
            warnings.append(f"{paused_symbol} is not trading: {reason}.")
        if not bars_ready:
            warnings.append(
                "Completed historical NSE candles pending or below 20 sessions; synthetic/mock charts are never substituted."
            )

        market_error = tel.get("feed_error")
        if market_error is None and feed_status in ("ACCESS_ERROR", "RATE_LIMITED"):
            market_error = f"DhanHQ feed reported {feed_status}"

        last_tick_utc = tel.get("last_market_tick_utc")
        recv_utc = tel.get("market_data_received_utc")
        current_session = str(tel.get("current_session") or "CLOSED")

        connection = ConnectionStatusResponse(
            connection_status="CONNECTED",
            sqlite_path=str(self.db_path),
            sqlite_exists=True,
            sqlite_read_only_mode=True,
            schema_version=int(tel["schema_version"]),
            fingerprint_db=contract.runtime_instance_id,
            fingerprint_expected=contract.runtime_instance_id,
            fingerprint_verified=True,
            replay_cursor_index=recording["sessions_done"] if recording else 0,
            replay_total_bars=recording["sessions"] if recording else 0,
            replay_warmup_bars=WARMUP_BARS,
            replay_completed=bool(recording and recording["finished"]),
            is_replay_mode=recording is not None,
            checkpoint_revision=contract.checkpoint_revision,
            checkpoint_activity=checkpoint_activity,
            checkpoint_activity_inferred=False,
            activity_source="PROCESS_HEARTBEAT",
            process_heartbeat_status=hb_status,
            process_heartbeat_utc=contract.process_heartbeat_utc.isoformat(),
            market_data_freshness=tel["market_data_freshness"],
            market_data_error=market_error,
            last_market_tick_utc=last_tick_utc,
            checkpoint_mtime_utc=mtime_iso,
            checkpoint_age_seconds=age_seconds,
            runtime_instance_id=contract.runtime_instance_id,
            feed_status=feed_status,
            stream_state=tel.get("stream_state"),
            market_data_received_utc=recv_utc,
            history_as_of_session=tel.get("history_as_of_session"),
            history_received_utc=tel.get("history_received_utc"),
            last_strategy_evaluation_utc=tel.get("last_strategy_evaluation_utc"),
            session_open=session_open,
            entry_enabled=bool(tel.get("entry_enabled", False)),
            marks_fresh=marks_fresh,
            current_session=current_session,
            halted_sessions=1 if is_halted else 0,
            symbols=symbols_list,
            market_data_provider=contract.market_data_provider,
            broker_adapter_status="DISABLED (Paper engine: orders are virtual and stay in SQLite)",
            last_checked_utc=now_iso,
            warnings=warnings,
            safety=safety,
        )

        logs = self._build_logs(
            tel=tel,
            contract=contract,
            current_session=current_session,
            active_positions=active_positions,
            pending_orders=pending_orders,
            trades=trades,
            kill_switch=kill_switch,
            market_error=market_error,
        )

        default_sym = (
            active_positions[0].symbol
            if active_positions
            else (
                pending_orders[0].symbol
                if pending_orders
                else (symbols_list[0] if symbols_list else None)
            )
        )

        return DashboardSnapshotResponse(
            safety=safety,
            connection=connection,
            portfolio=portfolio,
            active_positions=active_positions,
            pending_orders=pending_orders,
            trade_history=list(reversed(trades)),
            signals=signals,
            risk=risk_panel,
            logs=logs,
            engine=build_engine(tel, active_positions, pending_orders, trades),
            default_chart_symbol=default_sym,
            charts_available=symbols_list,
        )

    @staticmethod
    def _build_logs(
        *,
        tel: dict,
        contract: RealMarketRuntimeTelemetryContract,
        current_session: str,
        active_positions: List[ActivePositionItem],
        pending_orders: List[PendingOrderItem],
        trades: List[TradeHistoryItem],
        kill_switch: KillSwitchStatus,
        market_error: Optional[str],
    ) -> List[BotActivityLogItem]:
        source = tel["safety"]["data_source"]
        hb_iso = contract.process_heartbeat_utc.isoformat()
        events: List[BotActivityLogItem] = [
            BotActivityLogItem(
                id=f"LIVE-HB-{contract.checkpoint_revision}",
                session=current_session,
                timestamp_iso=hb_iso,
                category="RUNTIME",
                severity=(
                    "INFO"
                    if contract.process_heartbeat_status == "ALIVE"
                    else ("WARN" if contract.process_heartbeat_status == "STALE" else "CRITICAL")
                ),
                symbol=None,
                title=f"Runtime Heartbeat {contract.process_heartbeat_status}",
                message=(
                    f"Instance {contract.runtime_instance_id[:12]} | Rev {contract.checkpoint_revision} | "
                    f"Session {'OPEN' if tel.get('session_open') else 'CLOSED'} | "
                    f"Feed {contract.feed_status} | ExchangeTick={tel.get('last_market_tick_utc') or '—'} | "
                    f"Receipt={tel.get('market_data_received_utc') or '—'}"
                ),
                source=source,
                is_mock=False,
            )
        ]

        if market_error or contract.feed_status not in ("LIVE_FEED_FRESH", "RECORDED_PRICES", "REPLAY_COMPLETED"):
            events.append(
                BotActivityLogItem(
                    id=f"LIVE-FEED-{contract.checkpoint_revision}",
                    session=current_session,
                    timestamp_iso=hb_iso,
                    category="MARKET_DATA",
                    severity=(
                        "CRITICAL"
                        if contract.feed_status in ("ACCESS_ERROR", "RATE_LIMITED")
                        else "WARN"
                    ),
                    symbol=None,
                    title=f"Market Data Status: {contract.feed_status}",
                    message=market_error or f"Stream state: {tel.get('stream_state')}",
                    source=source,
                    is_mock=False,
                )
            )

        if kill_switch.status_label != "NOMINAL":
            events.append(
                BotActivityLogItem(
                    id=f"LIVE-KS-{kill_switch.status_label}",
                    session=current_session,
                    timestamp_iso=hb_iso,
                    category="KILL_SWITCH",
                    severity="CRITICAL" if kill_switch.is_strategy_frozen else "WARN",
                    symbol=None,
                    title=f"Kill Switch {kill_switch.status_label}",
                    message=kill_switch.action_taken,
                    source=source,
                    is_mock=False,
                )
            )

        for p in active_positions:
            events.append(
                BotActivityLogItem(
                    id=f"LIVE-POS-{p.trade_id}",
                    session=p.entry_date,
                    timestamp_iso=hb_iso,
                    category="TRADE_FILL",
                    severity="SUCCESS",
                    symbol=p.symbol,
                    title=f"Open Position ({p.trade_id})",
                    message=(
                        f"{p.symbol} {p.shares} sh @ ₹{p.entry_price:,.2f} | "
                        f"SL ₹{p.current_stop_loss:,.2f} | Tgt ₹{p.target_price:,.2f}"
                    ),
                    source=source,
                    is_mock=False,
                )
            )

        for o in pending_orders:
            events.append(
                BotActivityLogItem(
                    id=f"LIVE-ORD-{o.symbol}-{o.placed_date}",
                    session=o.placed_date,
                    timestamp_iso=hb_iso,
                    category="PENDING_ORDER",
                    severity="INFO",
                    symbol=o.symbol,
                    title=f"Working Limit Order ({o.symbol})",
                    message=(
                        f"BUY LIMIT {o.shares} sh @ ₹{o.limit_price:,.2f} | "
                        f"SL ₹{o.stop_loss:,.2f} | Tgt ₹{o.target_price:,.2f}"
                    ),
                    source=source,
                    is_mock=False,
                )
            )

        for ord_res in tel.get("recent_orders", []):
            ord_obj = ord_res["order"]
            setup = ord_obj["setup"]
            sym = str(setup["symbol"])
            status = str(ord_res["status"])
            ts = str(ord_res["timestamp"])
            events.append(
                BotActivityLogItem(
                    id=f"LIVE-ORDEVT-{ord_obj['order_id']}-{status}",
                    session=_to_ist_date(ts).isoformat(),
                    timestamp_iso=ts,
                    category="ORDER_STATUS",
                    severity="SUCCESS" if status == "FILLED" else ("WARN" if "HALT" in status else "INFO"),
                    symbol=sym,
                    title=f"Order {status} ({sym})",
                    message=(
                        f"Order #{ord_obj['order_id']} {status} | {int(ord_obj['shares'])} sh @ "
                        f"Limit ₹{float(setup['limit_price']):,.2f}"
                    ),
                    source=source,
                    is_mock=False,
                )
            )

        for t in reversed(trades):
            events.append(
                BotActivityLogItem(
                    id=f"LIVE-EXIT-{t.trade_id}",
                    session=t.exit_date,
                    timestamp_iso=hb_iso,
                    category="TRADE_EXIT",
                    severity="SUCCESS" if t.net_pnl_inr > 0 else "INFO",
                    symbol=t.symbol,
                    title=f"{t.exit_reason} ({t.trade_id})",
                    message=(
                        f"{t.symbol} {t.shares} sh: ₹{t.entry_price:,.2f} -> ₹{t.exit_price:,.2f} | "
                        f"Net P&L ₹{t.net_pnl_inr:+,.2f} (Friction ₹{t.total_friction_inr:,.2f})"
                    ),
                    source=source,
                    is_mock=False,
                )
            )

        return events

    def get_dashboard(self, source: str = "auto") -> DashboardSnapshotResponse:
        tel, mtime_iso, age_seconds, warnings = self._read_live_payload()
        if tel is None:
            return build_disconnected_snapshot(
                str(self.db_path),
                warnings,
                sqlite_exists=self.db_path.exists(),
                target_mode="live",
            )
        contract = self._validate_and_unpack(tel)
        return self._assemble_snapshot(tel, contract, mtime_iso, age_seconds)

    def get_health(self, source: str = "auto") -> HealthResponse:
        try:
            snap = self.get_dashboard(source=source)
            return HealthResponse(
                status="ok" if snap.connection.connection_status == "CONNECTED" else "degraded",
                safety=snap.safety,
                sqlite_connected=snap.connection.sqlite_exists
                and snap.connection.connection_status != "DISCONNECTED",
                fingerprint_verified=snap.connection.fingerprint_verified,
                timestamp_utc=snap.connection.last_checked_utc,
            )
        except (CheckpointReadError, CheckpointValidationError):
            safety = SafetyMetadata(
                execution_mode="DISCONNECTED",
                data_source="NONE",
                is_mock=False,
                is_synthetic_replay=False,
                is_simulation=True,
                mode_label="CHECKPOINT ERROR / UNREADABLE • PAPER TRADING ONLY",
            )
            return HealthResponse(
                status="degraded",
                safety=safety,
                sqlite_connected=False,
                fingerprint_verified=False,
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
            )

    def get_symbol_chart(
        self,
        symbol: str,
        source: str = "auto",
        revision: Optional[str] = None,
    ) -> Optional[SymbolChartResponse]:
        tel, mtime_iso, age_seconds, _ = self._read_live_payload()
        if tel is None:
            return None
        contract = self._validate_and_unpack(tel)
        if revision is not None and contract.checkpoint_revision != revision:
            raise RevisionMismatchError(
                expected=revision,
                actual=contract.checkpoint_revision,
            )

        sym = symbol.upper()
        symbols_list = list(tel.get("symbols", []))
        if sym not in symbols_list:
            return None

        snapshot = self._assemble_snapshot(tel, contract, mtime_iso, age_seconds)
        bars = self._build_universe_bars(tel).get(sym, [])
        if not bars:
            return SymbolChartResponse(
                symbol=sym,
                sector=trading_sector(sym).value,
                session=snapshot.connection.current_session,
                bars_count=0,
                replay_cursor_index=0,
                replay_total_bars=0,
                replay_completed=False,
                checkpoint_revision=contract.checkpoint_revision,
                fingerprint_verified=True,
                candles=[],
                zones=[],
                active_levels=None,
                markers=[],
                warnings=[
                    f"No completed NSE daily candles committed yet for {sym}. "
                    "Synthetic or mock bars are never substituted."
                ],
                safety=snapshot.safety,
            )

        return build_symbol_chart_payload(
            symbol=sym,
            bars=bars,
            cursor_idx=len(bars),
            total_bars=len(bars),
            fingerprint_verified=True,
            active_positions=snapshot.active_positions,
            pending_orders=snapshot.pending_orders,
            trades=snapshot.trade_history,
            safety=snapshot.safety,
            warnings=[],
            checkpoint_revision=contract.checkpoint_revision,
            replay_completed=False,
            include_circuits=False,
        )
