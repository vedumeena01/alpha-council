"""Integration tests for Alpha Council V2 read-only FastAPI dashboard endpoints."""

import hashlib
import json
import sqlite3
from fastapi.testclient import TestClient

from alphacouncil.api.app import create_app
from alphacouncil.paper_runtime import PaperReplayRuntime


def _file_sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_all_api_routes_are_strictly_read_only():
    app = create_app(db_path="nonexistent_test.sqlite3")
    for route in app.routes:
        if getattr(route, "path", "").startswith("/api"):
            methods = set(getattr(route, "methods", set()))
            assert methods.issubset({"GET", "HEAD"}), (
                f"Route {route.path} exposes non-read-only methods: {methods}"
            )


def test_live_sqlite_checkpoint_integration_and_immutability(tmp_path):
    db = tmp_path / "paper_replay.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    try:
        for _ in range(91):
            rt.step()
        open_count, pending_count, closed_count = (
            len(rt.engine.active_positions), len(rt.engine.pending_orders), len(rt.engine.completed_trades),
        )
        assert min(open_count, pending_count, closed_count) > 0
    finally:
        rt.close()

    before_hash = _file_sha256(db)
    app = create_app(db_path=str(db), equity=100_000.0, seed=42, bars=150)
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    h_json = health.json()
    assert h_json["status"] == "ok"
    assert h_json["sqlite_connected"] is True
    assert h_json["fingerprint_verified"] is True
    assert h_json["safety"]["read_only"] is True
    assert h_json["safety"]["real_money_trading_enabled"] is False
    assert h_json["safety"]["is_mock"] is False

    dash = client.get("/api/dashboard?source=sqlite")
    assert dash.status_code == 200
    d = dash.json()
    assert d["safety"]["execution_mode"] == "SYNTHETIC_PAPER_REPLAY"
    assert d["safety"]["data_source"] == "SQLITE_CHECKPOINT"
    assert d["safety"]["is_mock"] is False
    assert d["connection"]["connection_status"] == "CONNECTED"
    assert d["connection"]["fingerprint_verified"] is True
    assert d["connection"]["replay_cursor_index"] == 121
    assert d["connection"]["replay_total_bars"] == 150
    assert d["portfolio"]["starting_capital_inr"] == 100_000.0
    assert d["portfolio"]["open_positions_count"] == open_count
    assert d["portfolio"]["pending_orders_count"] == pending_count
    assert d["portfolio"]["closed_trades_count"] == closed_count
    assert len(d["signals"]) == 5
    assert len(d["logs"]) >= 5

    # Active positions have mark-to-market unrealized P&L
    positions = client.get("/api/positions?source=sqlite").json()
    assert len(positions) == open_count
    for pos in positions:
        assert pos["current_price"] is not None
        assert pos["unrealized_pnl_inr"] is not None
        assert pos["is_mock"] is False

    # Pending orders include distance to limit and expiry countdown
    orders = client.get("/api/orders?source=sqlite").json()
    assert len(orders) == pending_count
    assert orders[0]["sessions_remaining"] is not None
    assert orders[0]["is_mock"] is False

    # Trade filtering works
    all_trades = client.get("/api/trades?source=sqlite").json()
    assert all_trades["total_count"] == closed_count
    win_trades = client.get("/api/trades?source=sqlite&outcome=win").json()
    loss_trades = client.get("/api/trades?source=sqlite&outcome=loss").json()
    assert win_trades["filtered_count"] + loss_trades["filtered_count"] == closed_count

    # Chart respects zero-lookahead cursor (121 bars, not 150)
    chart = client.get("/api/charts/RELIANCE?source=sqlite")
    assert chart.status_code == 200
    c = chart.json()
    assert c["fingerprint_verified"] is True
    assert c["bars_count"] == 121
    assert c["candles"][-1]["session"] == "SIM-D121"

    missing_chart = client.get("/api/charts/UNKNOWN_TICKER?source=sqlite")
    assert missing_chart.status_code == 404

    # Verify SQLite file was never modified by any API read
    assert _file_sha256(db) == before_hash


def test_runtime_advances_visible_to_read_only_api(tmp_path):
    db = tmp_path / "live_step.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    app = create_app(db_path=str(db), equity=100_000.0, seed=42, bars=150)
    client = TestClient(app)
    try:
        r1 = client.get("/api/connection?source=sqlite").json()
        assert r1["replay_cursor_index"] == 30

        rt.step()
        rt.step()
        r2 = client.get("/api/connection?source=sqlite").json()
        assert r2["replay_cursor_index"] == 32
    finally:
        rt.close()


def test_config_mismatch_degrades_gracefully(tmp_path):
    db = tmp_path / "mismatch.sqlite3"
    rt = PaperReplayRuntime(db, equity=250_000.0, seed=7, bars=90)
    try:
        rt.step()
    finally:
        rt.close()

    app = create_app(db_path=str(db), equity=100_000.0, seed=42, bars=150)
    client = TestClient(app)
    dash = client.get("/api/dashboard?source=sqlite")
    assert dash.status_code == 200
    d = dash.json()
    assert d["connection"]["connection_status"] == "DEGRADED_CONFIG_MISMATCH"
    assert d["connection"]["fingerprint_verified"] is False
    assert d["portfolio"]["realized_equity_inr"] == 250_000.0
    assert d["portfolio"]["starting_capital_inr"] is None
    assert d["charts_available"] == []

    chart = client.get("/api/charts/RELIANCE?source=sqlite")
    assert chart.status_code == 200
    assert chart.json()["fingerprint_verified"] is False
    assert chart.json()["candles"] == []


def test_disconnected_and_mock_preview_modes(tmp_path):
    missing_db = tmp_path / "missing.sqlite3"
    app = create_app(db_path=str(missing_db))
    client = TestClient(app)

    # Both auto and sqlite modes report DISCONNECTED without automatic mock fallback
    for source in ("auto", "sqlite"):
        disc = client.get(f"/api/dashboard?source={source}")
        assert disc.status_code == 200
        d_json = disc.json()
        assert d_json["connection"]["connection_status"] == "DISCONNECTED"
        assert d_json["connection"]["checkpoint_activity"] == "UNAVAILABLE"
        assert d_json["connection"]["checkpoint_activity_inferred"] is False
        assert d_json["connection"]["activity_source"] == "NONE"
        assert d_json["connection"]["process_heartbeat_status"] == "OFFLINE"
        assert d_json["connection"]["market_data_freshness"] == "UNAVAILABLE"
        assert d_json["connection"]["replay_completed"] is False
        assert d_json["safety"]["is_mock"] is False
        assert d_json["safety"]["data_source"] == "NONE"
        assert client.get(f"/api/charts/RELIANCE?source={source}").status_code == 404

    # Mock data requires explicit source=mock selection
    mock_res = client.get("/api/dashboard?source=mock")
    assert mock_res.status_code == 200
    m = mock_res.json()
    assert m["safety"]["is_mock"] is True
    assert m["safety"]["data_source"] == "MOCK_PREVIEW"
    assert m["safety"]["execution_mode"] == "PAPER_TRADING_MOCK_PREVIEW"
    assert m["connection"]["checkpoint_activity"] == "MOCK"
    assert m["connection"]["checkpoint_activity_inferred"] is False
    assert m["connection"]["activity_source"] == "MOCK_FIXTURE"
    assert m["connection"]["process_heartbeat_status"] == "NOT_REPORTED"
    assert m["connection"]["market_data_freshness"] == "MOCK_FIXTURE"
    assert "MOCK" in m["safety"]["mode_label"]
    assert all(t["is_mock"] is True for t in m["trade_history"])
    assert all(p["is_mock"] is True for p in m["active_positions"])
    assert all(o["is_mock"] is True for o in m["pending_orders"])

    mock_chart = client.get("/api/charts/RELIANCE?source=mock")
    assert mock_chart.status_code == 200
    assert mock_chart.json()["safety"]["is_mock"] is True
    assert len(mock_chart.json()["candles"]) == 110


def test_kill_switch_frozen_state_surfaced_from_checkpoint(tmp_path):
    db = tmp_path / "frozen.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    rt.close()

    # Simulate an existing checkpoint where kill switch froze the strategy
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT state FROM checkpoint WHERE id=1").fetchone()
    state = json.loads(row[0])
    state["current_equity"] = 93_500.0
    state["risk"]["monthly_hwm"] = 100_000.0
    state["risk"]["intraday_hwm"] = 100_000.0
    state["risk"]["is_session_halted"] = True
    state["risk"]["is_strategy_frozen"] = True
    conn.execute("UPDATE checkpoint SET state=? WHERE id=1", (json.dumps(state),))
    conn.commit()
    conn.close()

    app = create_app(db_path=str(db), equity=100_000.0, seed=42, bars=150)
    client = TestClient(app)

    ks = client.get("/api/kill-switch?source=sqlite").json()
    assert ks["status_label"] == "STRATEGY_FROZEN"
    assert ks["is_strategy_frozen"] is True
    assert ks["is_session_halted"] is True
    assert ks["monthly_drawdown_pct"] >= 6.0

    logs = client.get("/api/logs?source=sqlite&category=KILL_SWITCH").json()
    assert len(logs["logs"]) == 1
    assert logs["logs"][0]["severity"] == "CRITICAL"


def test_cli_integer_equity_fingerprint_matches_dashboard_reader(tmp_path):
    db = tmp_path / "cli_int.sqlite3"
    # Mirrors paper_runtime.py argparse default (--equity default=100_000 int)
    rt = PaperReplayRuntime(db, equity=100_000, seed=42, bars=150)
    try:
        rt.step()
    finally:
        rt.close()

    app = create_app(db_path=str(db))
    client = TestClient(app)
    health = client.get("/api/health?source=sqlite").json()
    assert health["status"] == "ok"
    assert health["fingerprint_verified"] is True


def test_api_responses_and_root_html_disable_caching(tmp_path):
    db = tmp_path / "nocache.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    rt.close()

    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>Alpha Council V2</body></html>", encoding="utf-8")

    app = create_app(db_path=str(db), static_dir=static_dir)
    client = TestClient(app)

    for path in ("/", "/api/health", "/api/dashboard?source=sqlite", "/api/charts/RELIANCE?source=sqlite"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "no-store" in resp.headers.get("cache-control", "")
        assert resp.headers.get("pragma") == "no-cache"


def test_locked_sqlite_returns_503_and_never_switches_to_mock(tmp_path):
    db = tmp_path / "locked.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    rt.close()

    # Acquire an EXCLUSIVE SQLite lock on the checkpoint database
    locker = sqlite3.connect(db, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")
    try:
        app = create_app(db_path=str(db))
        client = TestClient(app, raise_server_exceptions=False)

        resp = client.get("/api/dashboard?source=auto")
        assert resp.status_code == 503
        body = resp.json()
        assert body["error_type"] == "CHECKPOINT_UNAVAILABLE"
        assert body["read_only"] is True

        chart_resp = client.get("/api/charts/RELIANCE?source=auto")
        assert chart_resp.status_code == 503

        health = client.get("/api/health?source=auto")
        assert health.status_code == 200
        assert health.json()["status"] == "degraded"
        assert health.json()["sqlite_connected"] is False
    finally:
        locker.rollback()
        locker.close()


def test_unexpected_exception_returns_json_500(tmp_path, monkeypatch):
    db = tmp_path / "err.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    rt.close()

    def boom(_db_path):
        raise RuntimeError("simulated unexpected failure")

    monkeypatch.setattr("alphacouncil.api.reader._read_sqlite_checkpoint", boom)
    app = create_app(db_path=str(db))
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/api/dashboard?source=sqlite")
    assert resp.status_code == 500
    assert resp.json()["error_type"] == "INTERNAL_ERROR"


def test_concurrent_writer_and_api_reader_progression(tmp_path):
    import threading
    import time

    db = tmp_path / "concurrent_api.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    rt.close()

    app = create_app(db_path=str(db))
    client = TestClient(app)
    failures = []
    seen_indices = []

    def writer_loop():
        w = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
        try:
            for _ in range(15):
                w.step()
                time.sleep(0.01)
        except Exception as exc:
            failures.append(repr(exc))
        finally:
            w.close()

    t = threading.Thread(target=writer_loop)
    t.start()
    while t.is_alive():
        r = client.get("/api/dashboard?source=auto")
        if r.status_code == 200:
            payload = r.json()
            if payload["safety"]["is_mock"]:
                failures.append("Unexpected switch to mock data during active SQLite writes")
            seen_indices.append(payload["connection"]["replay_cursor_index"])
        elif r.status_code != 503:
            failures.append(f"Unexpected status {r.status_code}")
        time.sleep(0.015)
    t.join()

    assert not failures
    assert max(seen_indices) >= 35
    assert seen_indices == sorted(seen_indices)


def test_replay_completed_heartbeat_and_market_data_freshness(tmp_path):
    import os
    import time

    db = tmp_path / "complete.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=34)
    try:
        rt.step()
        app = create_app(db_path=str(db), equity=100_000.0, seed=42, bars=34)
        client = TestClient(app)

        active_conn = client.get("/api/connection?source=sqlite").json()
        assert active_conn["replay_completed"] is False
        assert active_conn["checkpoint_activity"] == "RECENTLY_UPDATED"
        assert active_conn["checkpoint_activity_inferred"] is True
        assert active_conn["activity_source"] == "INFERRED_FILE_MTIME"
        assert active_conn["process_heartbeat_status"] == "NOT_REPORTED"
        assert active_conn["process_heartbeat_utc"] is None
        assert active_conn["market_data_freshness"] == "SYNTHETIC_REPLAY_ACTIVE"

        # Backdate DB mtime > 15s to simulate paused/idle writer while API remains reachable
        stale_ts = time.time() - 30.0
        os.utime(db, (stale_ts, stale_ts))
        idle_conn = client.get("/api/connection?source=sqlite").json()
        assert idle_conn["connection_status"] == "CONNECTED"
        assert idle_conn["replay_completed"] is False
        assert idle_conn["checkpoint_activity"] == "IDLE_OR_PAUSED"
        assert idle_conn["checkpoint_activity_inferred"] is True
        assert idle_conn["process_heartbeat_status"] == "NOT_REPORTED"
        assert idle_conn["market_data_freshness"] == "SYNTHETIC_CHECKPOINT_STATIC"

        while rt.step() is not None:
            pass

        done_conn = client.get("/api/connection?source=sqlite").json()
        assert done_conn["replay_cursor_index"] == 34
        assert done_conn["replay_total_bars"] == 34
        assert done_conn["replay_completed"] is True
        assert done_conn["checkpoint_activity"] == "COMPLETED"
        assert done_conn["process_heartbeat_status"] == "NOT_REPORTED"
        assert done_conn["market_data_freshness"] == "REPLAY_COMPLETED"
    finally:
        rt.close()


def test_chart_revision_pinning_and_409_mismatch_on_db_update(tmp_path):
    db = tmp_path / "revision.sqlite3"
    rt = PaperReplayRuntime(db, equity=100_000.0, seed=42, bars=150)
    try:
        rt.step()
        app = create_app(db_path=str(db), equity=100_000.0, seed=42, bars=150)
        client = TestClient(app)

        dash1 = client.get("/api/dashboard?source=sqlite").json()
        rev1 = dash1["connection"]["checkpoint_revision"]
        assert rev1 and rev1.startswith("idx31-")

        chart1 = client.get(f"/api/charts/RELIANCE?source=sqlite&revision={rev1}")
        assert chart1.status_code == 200
        assert chart1.json()["checkpoint_revision"] == rev1

        # Database advances between dashboard and chart call
        rt.step()
        mismatch = client.get(f"/api/charts/RELIANCE?source=sqlite&revision={rev1}")
        assert mismatch.status_code == 409
        body = mismatch.json()
        assert body["error_type"] == "REVISION_MISMATCH"
        assert body["expected_revision"] == rev1
        assert body["actual_revision"].startswith("idx32-")
        assert mismatch.headers.get("x-actual-revision") == body["actual_revision"]
    finally:
        rt.close()


def test_strict_checkpoint_validation_rejects_corrupt_states(tmp_path):
    base_db = tmp_path / "valid.sqlite3"
    rt = PaperReplayRuntime(base_db, equity=100_000.0, seed=42, bars=150)
    rt.step()
    rt.close()

    conn = sqlite3.connect(base_db)
    valid_fp, valid_state_str = conn.execute(
        "SELECT fingerprint, state FROM checkpoint WHERE id=1"
    ).fetchone()
    conn.close()
    valid_state = json.loads(valid_state_str)

    invalid_cases = [
        ("bad_schema", valid_fp, json.dumps({**valid_state, "schema": 99})),
        ("bool_schema", valid_fp, json.dumps({**valid_state, "schema": True})),
        ("bad_mode", valid_fp, json.dumps({**valid_state, "mode": "LIVE_TRADING"})),
        ("cursor_too_low", valid_fp, json.dumps({**valid_state, "next_index": 29})),
        ("cursor_too_high", valid_fp, json.dumps({**valid_state, "next_index": 151})),
        ("cursor_bool", valid_fp, json.dumps({**valid_state, "next_index": True})),
        ("negative_equity", valid_fp, json.dumps({**valid_state, "current_equity": -100.0})),
        ("nan_equity", valid_fp, valid_state_str.replace('"current_equity": 100000.0', '"current_equity": NaN')),
        (
            "bad_risk_hwm",
            valid_fp,
            json.dumps({**valid_state, "risk": {**valid_state["risk"], "intraday_hwm": "NaN"}}),
        ),
        (
            "bad_position_shares",
            valid_fp,
            json.dumps(
                {
                    **valid_state,
                    "active_positions": {
                        "RELIANCE": {
                            "trade_id": "SIM-TRD-001",
                            "symbol": "RELIANCE",
                            "sector": "NIFTY_ENERGY",
                            "entry_date": "SIM-D031",
                            "entry_price": 2500.0,
                            "current_stop_loss": 2450.0,
                            "initial_stop_loss": 2450.0,
                            "target_price": 2625.0,
                            "shares": 0,
                            "allocated_risk_inr": 500.0,
                            "trade_score": 7.0,
                            "freshness_score": 3.0,
                            "strength_score": 2.0,
                            "base_score": 2.0,
                            "sector_support_active": True,
                            "entry_bar_index": 30,
                            "is_risk_free_trailed": False,
                        }
                    },
                }
            ),
        ),
        ("bad_fingerprint", "not-a-sha256", valid_state_str),
    ]

    for case_name, fp_val, state_val in invalid_cases:
        case_db = tmp_path / f"{case_name}.sqlite3"
        c = sqlite3.connect(case_db)
        c.execute(
            "CREATE TABLE checkpoint (id INTEGER PRIMARY KEY CHECK(id=1), fingerprint TEXT NOT NULL, state TEXT NOT NULL)"
        )
        c.execute("INSERT INTO checkpoint VALUES (1, ?, ?)", (fp_val, state_val))
        c.commit()
        c.close()

        app = create_app(db_path=str(case_db), equity=100_000.0, seed=42, bars=150)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/api/dashboard?source=sqlite")
        assert resp.status_code == 500, f"Case {case_name} should fail validation"
        assert resp.json()["error_type"] == "CHECKPOINT_VALIDATION_ERROR", case_name

        health = client.get("/api/health?source=sqlite")
        assert health.status_code == 200
        assert health.json()["status"] == "degraded"


def test_real_market_telemetry_contract_and_custom_adapter():
    from datetime import date, datetime, timezone
    import pytest
    from pydantic import ValidationError
    from alphacouncil.api.contracts import (
        RealMarketCandleContract,
        RealMarketRuntimeTelemetryContract,
        RealMarketTickContract,
        TelemetrySourceAdapter,
    )
    from alphacouncil.api.mock_data import build_mock_dashboard

    # Contract requires UTC timestamps and positive finite market prices
    with pytest.raises(ValidationError):
        RealMarketTickContract(
            symbol="RELIANCE",
            timestamp_utc=datetime(2026, 12, 9, 10, 0, 0),  # naive non-UTC
            price=2500.0,
        )
    with pytest.raises(ValidationError):
        RealMarketCandleContract(
            symbol="RELIANCE",
            session=date(2026, 12, 9),
            open=2500.0,
            high=2520.0,
            low=2490.0,
            close=-1.0,
            volume=1000.0,
        )

    contract = RealMarketRuntimeTelemetryContract(
        checkpoint_revision="real-20261209-1",
        runtime_instance_id="codex-dhan-paper-01",
        process_heartbeat_utc=datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc),
        process_heartbeat_status="ALIVE",
        market_data_provider="DhanMarketDataProvider",
        feed_status="LIVE_FEED_FRESH",
        last_market_tick_utc=datetime(2026, 12, 9, 9, 59, 58, tzinfo=timezone.utc),
        latest_ticks={
            "RELIANCE": RealMarketTickContract(
                symbol="RELIANCE",
                timestamp_utc=datetime(2026, 12, 9, 9, 59, 58, tzinfo=timezone.utc),
                price=2512.5,
            )
        },
        candles_by_symbol={
            "RELIANCE": [
                RealMarketCandleContract(
                    symbol="RELIANCE",
                    session=date(2026, 12, 9),
                    open=2490.0,
                    high=2520.0,
                    low=2485.0,
                    close=2512.5,
                    volume=1250000.0,
                )
            ]
        },
    )
    assert contract.real_money_trading_enabled is False
    assert contract.read_only is True

    class StubRealMarketAdapter:
        def get_dashboard(self, source: str = "auto"):
            snap = build_mock_dashboard("real_market.sqlite3")
            snap.safety.execution_mode = "REAL_MARKET_PAPER"
            snap.safety.data_source = "REAL_MARKET_PAPER_RUNTIME"
            snap.safety.is_mock = False
            snap.safety.is_synthetic_replay = False
            snap.safety.mode_label = "PAPER TRADING • REAL NSE MARKET DATA"
            snap.connection.connection_status = "CONNECTED"
            snap.connection.is_replay_mode = False
            snap.connection.replay_completed = False
            snap.connection.checkpoint_revision = contract.checkpoint_revision
            snap.connection.checkpoint_activity = "RECENTLY_UPDATED"
            snap.connection.checkpoint_activity_inferred = False
            snap.connection.activity_source = "PROCESS_HEARTBEAT"
            snap.connection.process_heartbeat_status = "ALIVE"
            snap.connection.process_heartbeat_utc = contract.process_heartbeat_utc.isoformat()
            snap.connection.market_data_freshness = "LIVE_FEED_FRESH"
            snap.connection.last_market_tick_utc = contract.last_market_tick_utc.isoformat()
            return snap

        def get_health(self, source: str = "auto"):
            from alphacouncil.api.schemas import HealthResponse

            snap = self.get_dashboard(source)
            return HealthResponse(
                status="ok",
                safety=snap.safety,
                sqlite_connected=True,
                fingerprint_verified=True,
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
            )

        def get_symbol_chart(self, symbol: str, source: str = "auto", revision=None):
            return None

    adapter = StubRealMarketAdapter()
    assert isinstance(adapter, TelemetrySourceAdapter)
    app = create_app(telemetry_adapter=adapter)
    client = TestClient(app)
    res = client.get("/api/dashboard").json()
    assert res["safety"]["execution_mode"] == "REAL_MARKET_PAPER"
    assert res["safety"]["real_money_trading_enabled"] is False
    assert res["connection"]["process_heartbeat_status"] == "ALIVE"
    assert res["connection"]["activity_source"] == "PROCESS_HEARTBEAT"
    assert res["connection"]["is_replay_mode"] is False



