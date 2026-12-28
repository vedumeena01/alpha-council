"""End-to-end offline integration tests combining live paper runtime, adapter, and FastAPI."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from alphacouncil.api.app import create_app
from alphacouncil.api.contracts import TelemetrySourceAdapter
from alphacouncil.api.live_adapter import LiveTelemetryAdapter
from alphacouncil.data.feed import MarketDataFeed
from alphacouncil.data.provider import DailyCandle, TradeTick
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live import runtime
from alphacouncil.live.calendar import NseCalendar
from alphacouncil.live.config import CalendarConfig, LivePaperConfig
from alphacouncil.live.runtime import FeedFailure, HistoryReady, LivePaperRuntime, TickReceived
from alphacouncil.live.store import LiveStore
from alphacouncil.live.strategy import prepare_history
from alphacouncil.paper_runtime import PaperReplayRuntime

DAY = date(2026, 12, 9)
PRIOR = date(2026, 12, 8)
NOW = datetime(2026, 12, 9, 4, 30, tzinfo=timezone.utc)


def _offline_calendar() -> NseCalendar:
    return NseCalendar()


def _offline_config() -> LivePaperConfig:
    return LivePaperConfig(
        security_ids={"INFY": 1594, "TCS": 11536},
        initial_capital=100_000.0,
        stale_after_seconds=5.0,
        calendar=CalendarConfig(
            start=date(2026, 1, 1),
            end=date(2026, 12, 31),
            holidays=frozenset(),
        ),
    )


def _offline_history_event(symbols: list[str], n_bars: int = 45) -> HistoryReady:
    """Builds clearly artificial completed daily candles mapped to real calendar dates."""
    raw = MarketDataFeed(seed=42).get_multi_symbol_universe(symbols, n_bars=n_bars)
    cal = _offline_calendar()
    sessions: list[date] = []
    probe = PRIOR - timedelta(days=n_bars * 2)
    while probe <= PRIOR:
        if cal.session(probe) is not None:
            sessions.append(probe)
        probe += timedelta(days=1)
    sessions = sessions[-n_bars:]
    candles: list[DailyCandle] = []
    history = {}
    for sym in symbols:
        sym_candles = [
            DailyCandle(
                symbol=sym,
                session=sessions[idx],
                open=round(float(bar.open), 2),
                high=round(float(bar.high), 2),
                low=round(float(bar.low), 2),
                close=round(float(bar.close), 2),
                volume=float(bar.volume),
            )
            for idx, bar in enumerate(raw[sym])
        ]
        candles.extend(sym_candles)
        history[sym] = prepare_history(sym_candles, sym, PRIOR)
    return HistoryReady(
        as_of=PRIOR,
        received_at=NOW,
        candles=candles,
        history=history,
    )


def _tick_event(symbol: str, price: float, elapsed_sec: int, *, venue_lag_sec: int = 1) -> TickReceived:
    received = NOW + timedelta(seconds=elapsed_sec)
    trade_at = received - timedelta(seconds=venue_lag_sec)
    return TickReceived(TradeTick(symbol=symbol, timestamp=trade_at, price=price), received)


def _offline_setup(symbol: str) -> PendingLimitOrder:
    return PendingLimitOrder(
        symbol=symbol,
        sector="NIFTY_IT",
        placed_date=DAY.isoformat(),
        limit_price=1500.0,
        stop_loss=1440.0,
        target_price=1650.0,
        shares=20,
        trade_score=7.0,
        freshness_score=3.0,
        strength_score=2.0,
        base_score=2.0,
        sector_support_active=True,
        allocated_risk_inr=1200.0,
        placed_bar_idx=44,
    )


def test_e2e_live_paper_full_lifecycle_portfolio_charts_signals_risk(tmp_path, monkeypatch):
    monkeypatch.setattr(
        runtime,
        "scan_entry",
        lambda sym, *_: _offline_setup(sym) if sym == "INFY" else None,
    )
    live_db = tmp_path / "live_paper.sqlite3"
    cfg = _offline_config()
    now_clock = [NOW]

    adapter = LiveTelemetryAdapter(live_db, clock=lambda: now_clock[0])
    assert isinstance(adapter, TelemetrySourceAdapter)
    app = create_app(telemetry_adapter=adapter)
    client = TestClient(app)

    with closing(LiveStore(live_db, cfg)) as store:
        # 1. Initialized DB before first runtime cycle/heartbeat -> explicit DISCONNECTED
        pre_dash = client.get("/api/dashboard?source=live")
        assert pre_dash.status_code == 200
        pre_body = pre_dash.json()
        assert pre_body["safety"]["execution_mode"] == "DISCONNECTED"
        assert pre_body["connection"]["sqlite_exists"] is True
        assert pre_body["connection"]["process_heartbeat_status"] == "OFFLINE"
        assert client.get("/api/charts/INFY?source=live").status_code == 404

        bot = LivePaperRuntime(store, cfg, _offline_calendar())

        # 2. HistoryReady + fresh ticks -> order staged
        now_clock[0] = NOW
        bot.cycle(
            NOW,
            [
                _offline_history_event(["INFY", "TCS"]),
                _tick_event("INFY", 1525.0, 0),
                _tick_event("TCS", 3600.0, 0),
            ],
        )

        dash = client.get("/api/dashboard?source=live").json()
        assert dash["safety"]["execution_mode"] == "REAL_MARKET_PAPER"
        assert dash["safety"]["data_source"] == "REAL_MARKET_PAPER_RUNTIME"
        assert dash["safety"]["read_only"] is True
        assert dash["safety"]["real_money_trading_enabled"] is False
        assert dash["safety"]["is_mock"] is False
        assert dash["safety"]["is_synthetic_replay"] is False

        conn = dash["connection"]
        rev1 = conn["checkpoint_revision"]
        assert conn["connection_status"] == "CONNECTED"
        assert conn["is_replay_mode"] is False
        assert conn["activity_source"] == "PROCESS_HEARTBEAT"
        assert conn["checkpoint_activity_inferred"] is False
        assert conn["process_heartbeat_status"] == "ALIVE"
        assert conn["process_heartbeat_utc"] == NOW.isoformat()
        assert conn["feed_status"] == "LIVE_FEED_FRESH"
        assert conn["market_data_freshness"] == "LIVE_FEED_FRESH"
        assert conn["session_open"] is True
        assert conn["entry_enabled"] is True
        assert conn["marks_fresh"] is True
        assert conn["last_market_tick_utc"] == (NOW - timedelta(seconds=1)).isoformat()
        assert conn["market_data_received_utc"] == NOW.isoformat()
        assert conn["history_as_of_session"] == PRIOR.isoformat()
        assert conn["history_received_utc"] == NOW.isoformat()

        assert len(dash["pending_orders"]) == 1
        assert dash["pending_orders"][0]["symbol"] == "INFY"
        assert dash["pending_orders"][0]["current_price"] == 1525.0
        assert dash["portfolio"]["reserved_cash_inr"] > 0
        assert dash["portfolio"]["available_cash_inr"] < 100_000.0
        assert len(dash["signals"]) >= 1

        # Chart matches exact pinned revision and omits unverified NSE circuit bands
        chart_res = client.get(f"/api/charts/INFY?source=live&revision={rev1}")
        assert chart_res.status_code == 200
        chart = chart_res.json()
        assert chart["checkpoint_revision"] == rev1
        assert chart["bars_count"] == 45
        assert chart["candles"][-1]["session"] == PRIOR.isoformat()
        assert chart["candles"][-1]["upper_circuit"] is None
        assert chart["candles"][-1]["lower_circuit"] is None
        assert chart["active_levels"]["kind"] == "PENDING_ORDER"

        # 3. Price drops below limit -> buy fill -> active position with live MTM
        now_clock[0] = NOW + timedelta(seconds=2)
        bot.cycle(
            now_clock[0],
            [_tick_event("INFY", 1490.0, 2), _tick_event("TCS", 3610.0, 2)],
        )
        pos_resp = client.get("/api/positions?source=live").json()
        assert len(pos_resp) == 1
        assert pos_resp[0]["symbol"] == "INFY"
        assert pos_resp[0]["current_price"] == 1490.0
        assert pos_resp[0]["unrealized_pnl_inr"] is not None

        risk_resp = client.get("/api/risk?source=live").json()
        assert risk_resp["circuit_checks"] == []
        assert len(risk_resp["symbol_exposures"]) == 1
        assert risk_resp["symbol_exposures"][0]["symbol"] == "INFY"

        # Old revision must trigger 409 CONFLICT
        mismatch = client.get(f"/api/charts/INFY?source=live&revision={rev1}")
        assert mismatch.status_code == 409
        assert mismatch.json()["error_type"] == "REVISION_MISMATCH"

        # 4. Target hit -> trade closed, equity curve updated, friction recorded
        now_clock[0] = NOW + timedelta(seconds=4)
        bot.cycle(
            now_clock[0],
            [_tick_event("INFY", 1665.0, 4), _tick_event("TCS", 3612.0, 4)],
        )
        trades_resp = client.get("/api/trades?source=live").json()
        assert trades_resp["total_count"] == 1
        assert trades_resp["trades"][0]["exit_reason"] == "TARGET_HIT"
        assert trades_resp["net_pnl_inr"] > 0
        assert trades_resp["total_friction_inr"] > 0

        final_dash = client.get("/api/dashboard?source=live").json()
        assert final_dash["portfolio"]["closed_trades_count"] == 1
        assert len(final_dash["portfolio"]["equity_curve"]) == 2
        assert any(log["category"] == "TRADE_EXIT" for log in final_dash["logs"])
        assert any(log["category"] == "ORDER_STATUS" for log in final_dash["logs"])


def test_e2e_stale_feed_disconnect_and_reconnect_recovery(tmp_path):
    live_db = tmp_path / "live_feed_states.sqlite3"
    cfg = _offline_config()
    now_clock = [NOW]
    app = create_app(telemetry_adapter=LiveTelemetryAdapter(live_db, clock=lambda: now_clock[0]))
    client = TestClient(app)

    with closing(LiveStore(live_db, cfg)) as store:
        bot = LivePaperRuntime(store, cfg, _offline_calendar())

        # Initial fresh feed
        bot.cycle(
            NOW,
            [
                _offline_history_event(["INFY", "TCS"], n_bars=35),
                _tick_event("INFY", 1500.0, 0),
                _tick_event("TCS", 3500.0, 0),
            ],
        )
        assert client.get("/api/connection?source=live").json()["feed_status"] == "LIVE_FEED_FRESH"

        # A quiet TCS leaves INFY live
        now_clock[0] = NOW + timedelta(seconds=7)
        bot.cycle(now_clock[0], [_tick_event("INFY", 1501.0, 7)])
        assert client.get("/api/connection?source=live").json()["feed_status"] == "LIVE_FEED_FRESH"

        # The feed is stale once no symbol has traded for the limit
        now_clock[0] = NOW + timedelta(seconds=13)
        bot.cycle(now_clock[0])
        stale_conn = client.get("/api/connection?source=live").json()
        assert stale_conn["connection_status"] == "CONNECTED"
        assert stale_conn["feed_status"] == "LIVE_FEED_STALE"
        assert stale_conn["market_data_freshness"] == "LIVE_FEED_STALE"
        assert stale_conn["marks_fresh"] is False
        assert stale_conn["entry_enabled"] is False

        # Stream failure disconnect + explicit error visibility
        now_clock[0] = NOW + timedelta(seconds=14)
        bot.cycle(now_clock[0], [FeedFailure("stream", "MarketDataUnavailable")])
        reconn = client.get("/api/connection?source=live").json()
        assert reconn["stream_state"] == "RECONNECTING"
        assert reconn["market_data_error"] == "stream: MarketDataUnavailable"
        assert reconn["feed_status"] == "LIVE_FEED_STALE"

        # Rate-limit/access errors propagate explicitly
        now_clock[0] = NOW + timedelta(seconds=15)
        bot.cycle(now_clock[0], [FeedFailure("stream", "MarketDataRateLimited")])
        limited = client.get("/api/connection?source=live").json()
        assert limited["feed_status"] == "RATE_LIMITED"
        assert limited["market_data_freshness"] == "FEED_UNAVAILABLE"
        assert "MarketDataRateLimited" in limited["market_data_error"]

        # Fresh trades recover the feed
        now_clock[0] = NOW + timedelta(seconds=16)
        bot.cycle(
            now_clock[0],
            [_tick_event("INFY", 1505.0, 16), _tick_event("TCS", 3510.0, 16)],
        )
        recovered = client.get("/api/connection?source=live").json()
        assert recovered["feed_status"] == "LIVE_FEED_FRESH"
        assert recovered["market_data_freshness"] == "LIVE_FEED_FRESH"
        assert recovered["marks_fresh"] is True
        assert recovered["entry_enabled"] is True
        assert recovered["market_data_error"] is None


def test_e2e_graceful_stop_heartbeat_stale_and_runtime_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(
        runtime,
        "scan_entry",
        lambda sym, *_: _offline_setup(sym) if sym == "INFY" else None,
    )
    live_db = tmp_path / "live_restart.sqlite3"
    cfg = _offline_config()
    now_clock = [NOW]
    app = create_app(telemetry_adapter=LiveTelemetryAdapter(live_db, clock=lambda: now_clock[0]))
    client = TestClient(app)

    with closing(LiveStore(live_db, cfg)) as store:
        bot1 = LivePaperRuntime(store, cfg, _offline_calendar())
        bot1.cycle(
            NOW,
            [
                _offline_history_event(["INFY", "TCS"]),
                _tick_event("INFY", 1495.0, 0),
                _tick_event("TCS", 3500.0, 0),
            ],
        )
        first_inst = client.get("/api/connection?source=live").json()["runtime_instance_id"]

        # Heartbeat ages past 10s without stopping -> STALE process heartbeat
        now_clock[0] = NOW + timedelta(seconds=15)
        stale_hb = client.get("/api/connection?source=live").json()
        assert stale_hb["process_heartbeat_status"] == "STALE"

        # Graceful stop -> OFFLINE process heartbeat, state intact
        now_clock[0] = NOW + timedelta(seconds=16)
        bot1.cycle(now_clock[0], stopping=True)
        offline = client.get("/api/connection?source=live").json()
        assert offline["process_heartbeat_status"] == "OFFLINE"
        assert offline["session_open"] is False
        assert offline["feed_status"] == "FEED_UNAVAILABLE"

    # Restart against same SQLite DB -> preserves pending order & swaps runtime_instance_id
    with closing(LiveStore(live_db, cfg)) as store:
        bot2 = LivePaperRuntime(store, cfg, _offline_calendar())
        restart_at = NOW + timedelta(seconds=20)
        now_clock[0] = restart_at
        bot2.cycle(restart_at)
        restarted = client.get("/api/dashboard?source=live").json()
        assert restarted["connection"]["process_heartbeat_status"] == "ALIVE"
        assert restarted["connection"]["runtime_instance_id"] != first_inst
        assert restarted["connection"]["marks_fresh"] is False
        assert len(restarted["pending_orders"]) == 1
        assert restarted["pending_orders"][0]["symbol"] == "INFY"
        # Persisted real quote kept without mock/synthetic substitution; marks marked non-fresh
        assert restarted["portfolio"]["marks_fresh"] is False


def test_e2e_strict_three_mode_separation_and_no_synthetic_candle_fallback(tmp_path):
    live_db = tmp_path / "live.sqlite3"
    replay_db = tmp_path / "replay.sqlite3"
    cfg = _offline_config()

    # Create BOTH live DB (empty candles intentionally) and synthetic replay DB
    with closing(LiveStore(live_db, cfg)) as store:
        bot = LivePaperRuntime(store, cfg, _offline_calendar())
        # Cycle only ticks, NO HistoryReady -> 0 historical candles committed
        bot.cycle(
            NOW,
            [
                _tick_event("INFY", 1500.0, 0),
                _tick_event("TCS", 3500.0, 0),
            ],
        )

    rt = PaperReplayRuntime(replay_db, equity=100_000.0, seed=42, bars=40)
    rt.step()
    rt.close()

    # Note: TestClient calls live endpoint at current wall-clock if no clock passed, which is fine
    # because safety mode & schema separation do not depend on clock freshness.
    app = create_app(
        db_path=str(replay_db),
        live_db_path=str(live_db),
        equity=100_000.0,
        seed=42,
        bars=40,
    )
    client = TestClient(app, raise_server_exceptions=False)

    # 1. Explicit live mode -> REAL_MARKET_PAPER, zero synthetic candle fallback
    live_dash = client.get("/api/dashboard?source=live").json()
    assert live_dash["safety"]["execution_mode"] == "REAL_MARKET_PAPER"
    assert live_dash["signals"] == []
    empty_chart = client.get("/api/charts/INFY?source=live").json()
    assert empty_chart["bars_count"] == 0
    assert empty_chart["candles"] == []

    # 2. Explicit sqlite mode -> SYNTHETIC_PAPER_REPLAY
    replay_dash = client.get("/api/dashboard?source=sqlite").json()
    assert replay_dash["safety"]["execution_mode"] == "SYNTHETIC_PAPER_REPLAY"
    assert replay_dash["connection"]["is_replay_mode"] is True

    # 3. Explicit mock mode -> MOCK_PREVIEW
    mock_dash = client.get("/api/dashboard?source=mock").json()
    assert mock_dash["safety"]["execution_mode"] == "PAPER_TRADING_MOCK_PREVIEW"
    assert mock_dash["safety"]["is_mock"] is True

    # 4. Auto selects live when both exist
    auto_dash = client.get("/api/dashboard?source=auto").json()
    assert auto_dash["safety"]["execution_mode"] == "REAL_MARKET_PAPER"

    # 5. Missing live DB requested explicitly never falls back to replay or mock
    missing_live_app = create_app(
        db_path=str(replay_db),
        live_db_path=str(tmp_path / "missing_live.sqlite3"),
        equity=100_000.0,
        seed=42,
        bars=40,
    )
    missing_client = TestClient(missing_live_app)
    assert (
        missing_client.get("/api/dashboard?source=live").json()["safety"]["execution_mode"]
        == "DISCONNECTED"
    )
    # Whereas auto cleanly falls back to the existing synthetic replay DB (still never mock)
    assert (
        missing_client.get("/api/dashboard?source=auto").json()["safety"]["execution_mode"]
        == "SYNTHETIC_PAPER_REPLAY"
    )

    # An unreadable live account shows an error, never the replay numbers
    corrupt = tmp_path / "corrupt.sqlite3"
    corrupt.write_bytes(b"not a database" * 200)
    corrupt_client = TestClient(create_app(db_path=str(replay_db), live_db_path=str(corrupt)))
    assert corrupt_client.get("/api/dashboard?source=auto").status_code == 500

    # 6. Passing replay DB as live DB raises validation error instead of mislabeling mode
    wrong_schema_app = create_app(live_db_path=str(replay_db), db_path=str(replay_db))
    wrong_client = TestClient(wrong_schema_app, raise_server_exceptions=False)
    wrong_resp = wrong_client.get("/api/dashboard?source=live")
    assert wrong_resp.status_code == 500
    assert wrong_resp.json()["error_type"] == "CHECKPOINT_VALIDATION_ERROR"


def test_powershell_launcher_script_syntax():
    from pathlib import Path

    launcher = (
        Path(__file__).resolve().parent.parent
        / "scripts"
        / "launch_paper_terminal.ps1"
    )
    text = launcher.read_text(encoding="utf-8")
    assert "DHAN_CLIENT_ID" in text
    assert "DHAN_ACCESS_TOKEN" in text
    assert "alphacouncil.live" in text
    assert "alphacouncil.paper_runtime" in text
    assert "alphacouncil.api" in text
    assert "--live-db" in text


def test_parse_iso_supports_python310_z_suffix():
    from alphacouncil.api.live_adapter import _parse_iso

    parsed = _parse_iso("2026-12-09T04:30:00Z")
    assert parsed == datetime(2026, 12, 9, 4, 30, tzinfo=timezone.utc)
