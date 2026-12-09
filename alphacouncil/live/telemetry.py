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
    "data_source": "DHAN_MARKET_DATA",
    "is_mock": False,
    "is_synthetic_replay": False,
    "is_simulation": True,
    "mode_label": "PAPER TRADING • DHAN MARKET DATA",
}


def _timestamp(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def read_telemetry(path: Path, *, now: datetime | None = None) -> dict:
    """Read a single committed revision, including recent journal rows, without writes."""
    now = now if now is not None else datetime.now(timezone.utc)
    with closing(open_read_only(path)) as db:
        db.execute("BEGIN")
        version, revision, raw_config, raw_state = db.execute(
            "SELECT schema_version, revision, config, state FROM live_checkpoint WHERE id=1"
        ).fetchone()
        if version != SCHEMA_VERSION:
            raise ValueError("Unsupported live checkpoint version")
        trades = [json.loads(row[0]) for row in db.execute("SELECT payload FROM live_trades ORDER BY id DESC LIMIT 100")]
        orders = [json.loads(row[0]) for row in db.execute("SELECT payload FROM live_orders ORDER BY id DESC LIMIT 100")]
        trade_count = db.execute("SELECT count(*) FROM live_trades").fetchone()[0]

    config = LivePaperConfig.model_validate_json(raw_config)
    state = LiveState.model_validate_json(raw_state)
    ledger = PaperLedger(config)
    heartbeat_age = None if state.heartbeat_at is None else (now - state.heartbeat_at).total_seconds()
    alive = not state.stopped and heartbeat_age is not None and 0 <= heartbeat_age < HEARTBEAT_TIMEOUT_SECONDS
    all_fresh = len(state.quotes) == len(config.security_ids) and all(
        -2 <= (now - quote.trade_at).total_seconds() < config.stale_after_seconds for quote in state.quotes.values()
    )
    freshness = "UNAVAILABLE"
    if state.session_open and alive:
        freshness = "FRESH" if state.feed_status == "FRESH" and all_fresh else "STALE"
    equity, exposure = ledger.valuation(state)
    reserved = ledger.reserved(state)
    return {
        "telemetry_version": TELEMETRY_VERSION,
        "schema_version": version,
        "checkpoint_revision": str(revision),
        "safety": dict(SAFETY),
        "connection_status": "CONNECTED" if freshness == "FRESH" else (
            "DEGRADED" if alive and state.session_open else "DISCONNECTED"
        ),
        "runtime_heartbeat": ("ACTIVE" if state.session_open else "IDLE") if alive else "OFFLINE",
        "runtime_heartbeat_utc": _timestamp(state.heartbeat_at),
        "last_checked_utc": now.isoformat(),
        "market_data_provider": "DhanHQ V2",
        "market_data_freshness": freshness,
        "feed_status": state.feed_status,
        "market_data_exchange_utc": _timestamp(max((quote.trade_at for quote in state.quotes.values()), default=None)),
        "market_data_received_utc": _timestamp(max((quote.received_at for quote in state.quotes.values()), default=None)),
        "history_as_of_session": state.history_as_of.isoformat() if state.history_as_of else None,
        "history_received_utc": _timestamp(state.history_received_at),
        "last_strategy_evaluation_utc": _timestamp(state.last_strategy_evaluation_at),
        "current_session": state.session.isoformat() if state.session else None,
        "session_open": state.session_open and alive,
        "entry_enabled": freshness == "FRESH" and state.history_ready and not state.session_halted,
        "symbols": list(config.security_ids),
        "quotes": {symbol: quote.model_dump(mode="json") for symbol, quote in state.quotes.items()},
        "portfolio": {
            "starting_capital_inr": round(config.initial_capital, 2),
            "cash_inr": state.cash,
            "reserved_cash_inr": reserved,
            "available_cash_inr": round(state.cash - reserved, 2),
            "mark_to_market_equity_inr": equity,
            "peak_equity_inr": state.peak_equity,
            "current_market_exposure_inr": exposure,
            "marks_fresh": freshness == "FRESH",
            "open_positions_count": len(state.positions),
            "pending_orders_count": len(state.orders),
            "closed_trades_count": trade_count,
        },
        "risk": {
            "is_session_halted": state.session_halted,
            "is_strategy_frozen": state.monthly_frozen,
            "intraday_hwm_inr": state.intraday_hwm,
            "monthly_hwm_inr": state.monthly_hwm,
            "action_taken": state.risk_action,
        },
        "positions": {symbol: position.model_dump(mode="json") for symbol, position in state.positions.items()},
        "pending_orders": {symbol: order.model_dump(mode="json") for symbol, order in state.orders.items()},
        "recent_orders": orders,
        "recent_trades": trades,
        "last_error": state.last_error,
    }


def read_candles(path: Path, symbol: str, *, limit: int = 180) -> list[dict]:
    if not 1 <= limit <= 1000:
        raise ValueError("Candle limit must be between 1 and 1000")
    with closing(open_read_only(path)) as db:
        rows = db.execute(
            "SELECT payload FROM live_candles WHERE symbol=? ORDER BY session DESC LIMIT ?", (symbol, limit),
        ).fetchall()
    return [json.loads(payload) for (payload,) in reversed(rows)]
