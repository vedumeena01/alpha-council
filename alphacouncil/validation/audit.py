"""Data-quality, causal replay and controlled live-risk audits."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from alphacouncil.data.provider import TradeTick
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live.calendar import IST, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import PaperLedger, Quote, Trade
from alphacouncil.live.runtime import FeedFailure, LivePaperRuntime, TickReceived
from alphacouncil.live.store import LiveStore
from alphacouncil.live.strategy import StrategyHistory
from alphacouncil.validation.data import FIXTURE_MODE, Panel
from alphacouncil.validation.replay import COSTS, Replay, Study, Window


def audit_panel(panel: Panel, calendar: NseCalendar) -> dict:
    gaps = []
    discontinuities = []
    membership = []
    for symbol in panel.symbols:
        previous = None
        observed = []
        identifiers = set()
        for day in panel.sessions:
            bar = panel.bars[day].get(symbol)
            if bar is None:
                gaps.append({"session": day, "symbol": symbol})
                previous = None
                continue
            observed.append(day)
            identifiers.add(bar.isin)
            if previous is not None:
                prior_close = previous.candle.close
                reference = bar.previous_close
                open_gap = bar.candle.open / prior_close - 1
                reasons = []
                if previous.isin != bar.isin:
                    reasons.append("ISIN_CHANGE")
                if reference is not None and abs(reference - prior_close) > max(0.10, prior_close * 0.0002):
                    reasons.append("PREVIOUS_CLOSE_REFERENCE_CHANGE")
                if abs(open_gap) >= 0.20:
                    reasons.append("ABS_OPEN_GAP_GE_20_PCT")
                if reasons:
                    discontinuities.append({
                        "session": day, "symbol": symbol, "reasons": reasons,
                        "previous_observed_close_inr": prior_close, "exchange_previous_close_inr": reference,
                        "unadjusted_open_gap_pct": open_gap * 100,
                    })
            previous = bar
        membership.append({
            "symbol": symbol, "observed_sessions": len(observed),
            "first_observed_session": observed[0] if observed else None,
            "last_observed_session": observed[-1] if observed else None, "isins": sorted(identifiers),
        })
    return {
        "scheduled_sessions": len(panel.sessions),
        "verified_source_count": len(panel.sources),
        "observed_symbol_sessions": sum(len(rows) for rows in panel.bars.values()),
        "calendar_start": calendar.start, "calendar_end": calendar.end,
        "calendar_holidays": sorted(calendar.holidays),
        "calendar_overrides": {day.isoformat(): None if bounds is None else [bound.isoformat() for bound in bounds]
                               for day, bounds in sorted(calendar.overrides.items())},
        "missing_symbol_sessions": gaps,
        "membership": membership,
        "point_in_time_universe": False,
        "survivorship_audit": "Static symbol list. Delisted, renamed and historical constituents are not reconstructed.",
        "pre_study_selection_independence_verified": False,
        "discontinuity_flags": discontinuities,
        "corporate_actions_reconciled": False,
        "corporate_action_audit": (
            "ISIN, reference-close and gap checks are flags only. Split ratios, dividends, rights and delisting "
            "proceeds are not reconciled. Unadjusted NAV is a price-only scenario."
        ),
    }


def verify_prefix(study: Study, window: Window, replay: Replay) -> dict:
    cutoff = min(window.stop, window.start + max(1, (window.stop - window.start) // 2))
    panel = study.panel
    days = panel.sessions[:cutoff]
    truncated = Panel(panel.symbols, days, {day: panel.bars[day] for day in days}, panel.sources[:cutoff], panel.mode)
    prefix = Study(truncated, study.calendar, study.capital).run(Window(window.name, window.start, cutoff), COSTS[0])
    final_day = prefix.days[-1].session
    decisions = [row for row in replay.decisions if row[0] <= final_day]
    trades = [row for row in replay.trades if row.trade.exit_at.astimezone(IST).date() <= final_day]
    causal = all(prior < session for session, _, prior in replay.decisions)
    unchanged = prefix.days == replay.days[:len(prefix.days)] and prefix.decisions == decisions and prefix.trades == trades
    if not causal or not unchanged:
        raise ValueError(f"Lookahead check failed in {window.name}")
    return {
        "window": window.name, "cutoff_session": final_day, "decisions_checked": len(replay.decisions),
        "prior_session_only": causal, "prefix_invariant": unchanged,
    }


def _seed_position(store: LiveStore, config: LivePaperConfig, previous: datetime) -> None:
    ledger = PaperLedger(config)
    state = store.load()
    state.session = previous.astimezone(IST).date()
    setup = PendingLimitOrder("INFY", "NIFTY_IT", state.session.isoformat(), 100, 94, 115, 50,
                              7, 3, 2, 2, True, 300, 30)
    ledger.stage(state, setup, StrategyHistory((), 100_000, 0.02), previous)
    observed = previous + timedelta(seconds=1)
    quote = Quote(price=99, trade_at=observed, received_at=observed)
    state.quotes["INFY"] = quote
    result = ledger.fill(state, "INFY", quote)
    if result is None or result.status != "FILLED":
        raise RuntimeError("Unable to initialize the isolated risk fixture")
    store.commit(state, [result], [], [])


def audit_live_risk() -> dict:
    """Exercise the actual live runtime with controlled, explicitly artificial observations."""
    config = LivePaperConfig(security_ids={"INFY": 1594, "TCS": 11536}, stale_after_seconds=5)
    calendar = NseCalendar()
    now = datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)
    stale_after = now + timedelta(seconds=7)
    recovered = now + timedelta(seconds=8)
    previous = now - timedelta(days=1)
    stop = 94.0

    def tick(symbol: str, price: float, venue: datetime, received: datetime) -> TickReceived:
        return TickReceived(TradeTick(symbol, venue, price), received)

    def example(path: Path, *, restart: bool, outage: bool) -> tuple[dict, list[str]]:
        with closing(LiveStore(path, config)) as store:
            _seed_position(store, config, previous)
            runtime = LivePaperRuntime(store, config, calendar)
            stale_protected = True
            if outage:
                runtime.cycle(now, [FeedFailure("stream", "FIXTURE_OUTAGE"), tick("INFY", 85, now, now)])
                runtime.cycle(stale_after, [tick("TCS", 100, now, stale_after)])
                stale_protected = "INFY" in runtime.state.positions
            if not restart:
                timestamp = recovered if outage else now
                price = 89 if outage else 88
                runtime.cycle(timestamp, [tick("TCS", 100, timestamp, timestamp), tick("INFY", price, timestamp, timestamp)])

        with closing(LiveStore(path, config)) as store:
            runtime = LivePaperRuntime(store, config, calendar)
            if restart:
                runtime.cycle(recovered, [tick("INFY", 85, now, recovered), tick("TCS", 100, recovered, recovered)])
                stale_protected &= "INFY" in runtime.state.positions
                runtime.cycle(recovered, [tick("INFY", 89, recovered, recovered)])
                runtime.cycle(recovered, [tick("INFY", 89, recovered, recovered)])
            journal = store.db.execute("SELECT payload FROM live_trades ORDER BY id").fetchall()
            outcomes = [Trade.model_validate_json(row[0]) for row in journal]
            if len(outcomes) != 1:
                raise ValueError("Stop audit fixture failed to record precisely one exit")
            trade = outcomes[0]
            return {
                "position_held_during_stale_feed": stale_protected,
                "stop_inr": stop, "modeled_fill_inr": trade.exit_price,
                "observed_fixture_recovery_price_inr": 89 if outage else 88,
                "reason": trade.exit_reason, "closed_trades": len(outcomes),
            }, [row[0] for row in journal]

    with TemporaryDirectory(prefix="alpha-validation-") as temporary:
        directory = Path(temporary)
        overnight, _ = example(directory / "gap.sqlite3", restart=False, outage=False)
        disconnected, uninterrupted = example(directory / "outage.sqlite3", restart=False, outage=True)
        restarted, resumed = example(directory / "restart.sqlite3", restart=True, outage=True)
    passed = (overnight["modeled_fill_inr"] < 88 and restarted["modeled_fill_inr"] < 89
              and disconnected["position_held_during_stale_feed"] and restarted["position_held_during_stale_feed"]
              and uninterrupted == resumed and all(result["reason"] == "STOP_LOSS_HIT"
                                                    for result in (overnight, disconnected, restarted)))
    if not passed:
        raise ValueError("The live runtime did not satisfy the stop-loss and recovery fixture")
    return {
        "mode": FIXTURE_MODE, "passed": passed, "overnight_gap": overnight,
        "stale_symbol_and_feed_outage": disconnected, "restart": restarted,
        "restart_journal_matches_continuous": uninterrupted == resumed,
        "empirical_outage_frequency_measured": False,
    }
