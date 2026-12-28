"""Regression tests for paper replay persistence."""
from contextlib import closing

import pytest
from alphacouncil.paper_runtime import PaperReplayRuntime


def test_restart_resumes_next_session(tmp_path):
    db = tmp_path / "state.sqlite3"
    first = PaperReplayRuntime(db, bars=34, symbols=("RELIANCE",))
    try:
        result = first.step()
        assert result["next_index"] == 31
        assert result["mode"] == "SYNTHETIC_PAPER_REPLAY"
    finally:
        first.close()
    second = PaperReplayRuntime(db, bars=34, symbols=("RELIANCE",))
    try:
        assert second.step()["next_index"] == 32
        assert second.step()["next_index"] == 33
        assert second.step()["next_index"] == 34
        assert second.step() is None
        assert second.step() is None
        assert not second.engine.active_positions
        assert not second.engine.pending_orders
    finally:
        second.close()


def test_configuration_mismatch_fails_closed(tmp_path):
    db = tmp_path / "state.sqlite3"
    runtime = PaperReplayRuntime(db, bars=31, symbols=("RELIANCE",))
    runtime.close()
    with pytest.raises(ValueError, match="mismatch"):
        PaperReplayRuntime(db, equity=200_000, bars=31, symbols=("RELIANCE",))


def test_failed_session_is_not_committed(tmp_path, monkeypatch):
    runtime = PaperReplayRuntime(tmp_path / "state.sqlite3", bars=32,
                                 symbols=("RELIANCE",))
    original = runtime.engine._scan_and_place_pending_orders

    def fail(*args):
        runtime.engine.current_equity = 1
        raise RuntimeError("simulated crash")

    try:
        monkeypatch.setattr(runtime.engine, "_scan_and_place_pending_orders", fail)
        with pytest.raises(RuntimeError, match="simulated crash"):
            runtime.step()
        monkeypatch.setattr(runtime.engine, "_scan_and_place_pending_orders", original)
        result = runtime.step()
        assert result["next_index"] == 31
        assert result["realized_equity"] == 100_000
    finally:
        runtime.close()


def test_two_instances_do_not_replay_same_session(tmp_path):
    db = tmp_path / "state.sqlite3"
    a = PaperReplayRuntime(db, bars=32, symbols=("RELIANCE",))
    b = PaperReplayRuntime(db, bars=32, symbols=("RELIANCE",))
    try:
        assert a.step()["next_index"] == 31
        assert b.step()["next_index"] == 32
        assert a.step() is None
    finally:
        a.close()
        b.close()


def test_restart_with_open_positions_and_pending_orders_matches_continuous_replay(tmp_path):
    settings = {"equity": 1_000_000.0, "bars": 80}
    resumed_db = tmp_path / "resumed.sqlite3"
    with closing(PaperReplayRuntime(resumed_db, **settings)) as runtime:
        for _ in range(9):
            checkpoint = runtime.step()
        assert checkpoint["open_positions"] > 0
        assert checkpoint["pending_orders"] > 0
        positions = runtime.engine.active_positions.copy()
        orders = runtime.engine.pending_orders.copy()

    with closing(PaperReplayRuntime(resumed_db, **settings)) as resumed:
        assert resumed.engine.active_positions == positions
        assert resumed.engine.pending_orders == orders
        resumed_sessions = list(iter(resumed.step, None))

    with closing(PaperReplayRuntime(tmp_path / "continuous.sqlite3", **settings)) as continuous:
        continuous_sessions = list(iter(continuous.step, None))
        assert resumed_sessions == continuous_sessions[9:]
        assert continuous.engine.completed_trades
        assert resumed.engine.completed_trades == continuous.engine.completed_trades
