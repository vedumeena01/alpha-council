"""Versioned read-only telemetry for dashboard consumers."""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path

from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import LiveState, PaperLedger
from alphacouncil.live.store import SCHEMA_VERSION, open_read_only

TELEMETRY_VERSION = 1
HEARTBEAT_TIMEOUT_SECONDS = 10
SAFETY = {
    "read_only": True,
    "real_money_trading_enabled": False,
    "execution_mode": "REAL_MARKET_PAPER",
    "data_source": "REAL_MARKET_PAPER_RUNTIME",
    "is_mock": False,
    "is_synthetic_replay": False,
    "is_simulation": True,
    "mode_label": "VIRTUAL ORDERS • DHAN MARKET DATA",
}


RECORDED = {
    "execution_mode": "RECORDED_MARKET_REPLAY",
    "data_source": "RECORDED_MARKET_RUNTIME",
    "mode_label": "RECORDED MARKET DATA • REPLAY • VIRTUAL ORDERS",
}


def _timestamp(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def read_telemetry(path: Path, *, now: datetime | None = None, candle_limit: int = 0) -> dict:
    """Read a single committed revision, including recent journal rows, without writes."""
    if not 0 <= candle_limit <= 1000:
        raise ValueError("Candle limit must be between 0 and 1000")
    now = now if now is not None else datetime.now(timezone.utc)
    candles_by_symbol: dict[str, list[dict]] = {}
    with closing(open_read_only(path)) as db:
        db.execute("BEGIN")
        version, revision, raw_config, raw_state = db.execute(
            "SELECT schema_version, revision, config, state FROM live_checkpoint WHERE id=1"
        ).fetchone()
        if version != SCHEMA_VERSION:
            raise ValueError("Unsupported live checkpoint version")
        trades = [json.loads(row[0]) for row in db.execute("SELECT payload FROM live_trades ORDER BY id DESC")]
        orders = [json.loads(row[0]) for row in db.execute("SELECT payload FROM live_orders ORDER BY id DESC LIMIT 100")]
        # Accounts created before daily valuations existed have no such table yet.
        has_equity = db.execute("SELECT 1 FROM sqlite_master WHERE name='live_equity'").fetchone()
        daily_equity = [
            {**json.loads(payload), "low": low} for low, payload in
            db.execute("SELECT low, payload FROM live_equity ORDER BY session")
        ] if has_equity else []
        if candle_limit:
            rows = db.execute("""
                SELECT symbol, payload FROM (
                    SELECT symbol, session, payload,
                           row_number() OVER (PARTITION BY symbol ORDER BY session DESC) AS row_index
                    FROM live_candles
                ) WHERE row_index <= ? ORDER BY symbol, session
            """, (candle_limit,))
            for symbol, payload in rows:
                candles_by_symbol.setdefault(symbol, []).append(json.loads(payload))

    config = LivePaperConfig.model_validate_json(raw_config)
    state = LiveState.model_validate_json(raw_state)
    if state.heartbeat_at is None or state.runtime_instance_id is None:
        raise ValueError("The live runtime has not recorded a process heartbeat")
    ledger = PaperLedger(config)
    recording = state.recording
    beat = state.heartbeat_at
    checked_at = now
    if recording is not None:
        # Prices carry the recorded clock. Only the process heartbeat follows the real one.
        beat = recording.wall_heartbeat_at or beat
    heartbeat_age = (now - beat).total_seconds()
    # The bot may commit a newer heartbeat between taking `now` and reading the account.
    alive = not state.stopped and -2 <= heartbeat_age < HEARTBEAT_TIMEOUT_SECONDS
    if recording is not None:
        now = state.heartbeat_at
    fresh_symbols = {
        symbol for symbol, quote in state.quotes.items()
        if -2 <= (now - quote.trade_at).total_seconds() < config.stale_after_seconds
    }
    feed_status = "FEED_UNAVAILABLE"
    if state.session_open and alive:
        if state.feed_status == "FRESH" and fresh_symbols:
            feed_status = "LIVE_FEED_FRESH"
        elif state.feed_status in ("ACCESS_ERROR", "RATE_LIMITED"):
            feed_status = state.feed_status
        elif state.feed_status in ("FRESH", "STALE", "RECONNECTING"):
            feed_status = "LIVE_FEED_STALE"
    fresh = feed_status == "LIVE_FEED_FRESH"
    marks_fresh = fresh and state.positions.keys() <= fresh_symbols
    freshness = feed_status if feed_status.startswith("LIVE_FEED_") else "FEED_UNAVAILABLE"
    process = "ALIVE" if alive else ("OFFLINE" if state.stopped else "STALE")
    safety = dict(SAFETY)
    if recording is not None:
        safety |= RECORDED
        # A recorded price must never carry a label that says live.
        feed_status = freshness = "RECORDED_PRICES" if alive else "FEED_UNAVAILABLE"
        if recording.finished:
            process = "COMPLETED"
            feed_status = freshness = "REPLAY_COMPLETED"
    equity, exposure = ledger.valuation(state)
    reserved = ledger.reserved(state)
    return {
        "contract_version": TELEMETRY_VERSION,
        "execution_mode": safety["execution_mode"],
        "read_only": True,
        "real_money_trading_enabled": False,
        "is_simulation": True,
        "schema_version": version,
        "checkpoint_revision": str(revision),
        "safety": safety,
        "recording": recording.model_dump(mode="json") if recording is not None else None,
        "connection_status": "CONNECTED" if fresh or recording is not None else "DISCONNECTED",
        "runtime_instance_id": state.runtime_instance_id,
        "activity_source": "PROCESS_HEARTBEAT",
        "process_heartbeat_status": process,
        "process_heartbeat_utc": _timestamp(beat),
        "last_checked_utc": checked_at.isoformat(),
        "market_data_provider": f"Recorded: {recording.source}" if recording is not None else "DhanHQ V2",
        "market_data_freshness": freshness,
        "feed_status": feed_status,
        "feed_error": state.last_error,
        "stream_state": state.feed_status,
        "last_market_tick_utc": _timestamp(max((quote.trade_at for quote in state.quotes.values()), default=None)),
        "market_data_received_utc": _timestamp(max((quote.received_at for quote in state.quotes.values()), default=None)),
        "history_as_of_session": state.history_as_of.isoformat() if state.history_as_of else None,
        "history_received_utc": _timestamp(state.history_received_at),
        "last_strategy_evaluation_utc": _timestamp(state.last_strategy_evaluation_at),
        "current_session": state.session.isoformat() if state.session else None,
        "session_open": state.session_open and alive,
        "entry_enabled": (
            fresh and state.history_ready and not state.session_halted and not state.operator_stop
            and state.positions.keys() - state.paused.keys() <= fresh_symbols
        ),
        "strategy_version": state.strategy_version,
        # A holding without usable history still trades its exits, so it is not paused.
        "paused_symbols": {s: why for s, why in state.skipped.items() if s not in state.positions} | state.paused,
        "stale_symbols": sorted(config.security_ids.keys() - fresh_symbols) if state.session_open and alive else [],
        "daily_equity": daily_equity,
        "engine": {
            "fresh_symbols": len(fresh_symbols),
            "history_symbols": (
                len(config.security_ids) - len(state.skipped) if state.history_ready or not state.session_open else 0
            ),
            "decisions": state.decisions,
            "orders_filled": len(trades) + len(state.positions),
        },
        "symbols": list(config.security_ids),
        "latest_ticks": {symbol: {
            "symbol": symbol, "price": quote.price, "timestamp_utc": _timestamp(quote.trade_at),
            "received_utc": _timestamp(quote.received_at),
        } for symbol, quote in state.quotes.items()},
        "candles_by_symbol": candles_by_symbol,
        "portfolio": {
            "starting_capital_inr": round(config.initial_capital, 2),
            "cash_inr": state.cash,
            "reserved_cash_inr": reserved,
            "available_cash_inr": round(state.cash - reserved, 2),
            "mark_to_market_equity_inr": equity,
            "peak_equity_inr": state.peak_equity,
            "current_market_exposure_inr": exposure,
            "marks_fresh": marks_fresh,
            "open_positions_count": len(state.positions),
            "pending_orders_count": len(state.orders),
            "closed_trades_count": len(trades),
        },
        "risk": {
            "is_session_halted": state.session_halted,
            "is_strategy_frozen": state.monthly_frozen,
            "intraday_hwm_inr": state.intraday_hwm,
            "monthly_hwm_inr": state.monthly_hwm,
            "action_taken": state.risk_action,
            "is_operator_stopped": state.operator_stop,
        },
        "positions": {symbol: position.model_dump(mode="json") for symbol, position in state.positions.items()},
        "pending_orders": {symbol: order.model_dump(mode="json") for symbol, order in state.orders.items()},
        "recent_orders": orders,
        "recent_trades": trades,
    }


def read_candles(path: Path, symbol: str, *, limit: int = 180) -> list[dict]:
    if not 1 <= limit <= 1000:
        raise ValueError("Candle limit must be between 1 and 1000")
    with closing(open_read_only(path)) as db:
        rows = db.execute(
            "SELECT payload FROM live_candles WHERE symbol=? ORDER BY session DESC LIMIT ?", (symbol, limit),
        ).fetchall()
    return [json.loads(payload) for (payload,) in reversed(rows)]
