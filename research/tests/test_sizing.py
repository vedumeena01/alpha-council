"""Position sizing of the earlier research lab."""

from research.lab.risk.sizing import PositionSizingEngine


def test_sizing_invalidation_noise_trap_skipped():
    engine = PositionSizingEngine(min_atr_multiple=1.0)
    # Entry 1000, Stop 995 -> stop_distance = 5.0
    # ATR = 10.0 -> stop_distance < 1.0 * ATR -> skipped
    res = engine.compute_size(
        symbol="RELIANCE",
        entry_price=1000.0,
        stop_price=995.0,
        target_price=1020.0,
        atr14=10.0,
        realized_annual_vol=0.20,
        current_equity=10_000_000.0,
    )
    assert res.is_noise_trap_skipped
    assert res.shares_quantity == 0
    assert res.regime_mode == "NOISE_TRAP_SKIPPED"


def test_sizing_cold_start_and_defensive_modes():
    engine = PositionSizingEngine(cold_start_trade_threshold=50)

    # Cold start (<50 trades, even if BSS and win prob provided)
    res_cold = engine.compute_size(
        symbol="RELIANCE",
        entry_price=1000.0,
        stop_price=980.0,  # 20 stop distance
        target_price=1040.0,
        atr14=15.0,
        realized_annual_vol=0.15,
        current_equity=10_000_000.0,
        historical_closed_trades_count=25,
        rolling_bss=0.12,
        estimated_win_prob=0.60,
    )
    assert res_cold.regime_mode == "COLD_START"
    assert res_cold.shares_quantity > 0

    # Defensive mode (BSS <= 0, trades >= threshold, estimated_win_prob provided)
    res_def = engine.compute_size(
        symbol="RELIANCE",
        entry_price=1000.0,
        stop_price=980.0,
        target_price=1040.0,
        atr14=15.0,
        realized_annual_vol=0.15,
        current_equity=10_000_000.0,
        historical_closed_trades_count=60,
        rolling_bss=-0.05,  # Uncalibrated
        estimated_win_prob=0.55,
    )
    assert res_def.regime_mode == "DEFENSIVE"
    assert res_def.tau_effective == 0.005  # Halved from 1% to 0.5%


def test_sizing_calibrated_kelly_transition():
    engine = PositionSizingEngine(cold_start_trade_threshold=50)
    # Calibrated Kelly mode (BSS > 0, trades >= 50, valid edge)
    res_kelly = engine.compute_size(
        symbol="RELIANCE",
        entry_price=1000.0,
        stop_price=980.0,
        target_price=1040.0,
        atr14=15.0,
        realized_annual_vol=0.15,
        current_equity=10_000_000.0,
        historical_closed_trades_count=60,
        rolling_bss=0.12,  # Calibrated predictive skill!
        estimated_win_prob=0.60,
    )
    assert res_kelly.regime_mode == "CALIBRATED_KELLY"
    assert res_kelly.shares_quantity > 0


def test_sizing_production_mode_enforces_200_threshold():
    from research.lab.config import PROD_THRESHOLD

    # Production mode enforces cold_start_trade_threshold = 200
    engine_prod = PositionSizingEngine(is_production=True)
    assert engine_prod.cold_start_trade_threshold == PROD_THRESHOLD

    # 60 trades is still COLD_START under production mode (< 200)
    res_cold = engine_prod.compute_size(
        symbol="RELIANCE",
        entry_price=1000.0,
        stop_price=980.0,
        target_price=1040.0,
        atr14=15.0,
        realized_annual_vol=0.15,
        current_equity=10_000_000.0,
        historical_closed_trades_count=60,
        rolling_bss=0.12,
        estimated_win_prob=0.60,
    )
    assert res_cold.regime_mode == "COLD_START"

    # Crosses 200 trades -> transitions to CALIBRATED_KELLY
    res_cal = engine_prod.compute_size(
        symbol="RELIANCE",
        entry_price=1000.0,
        stop_price=980.0,
        target_price=1040.0,
        atr14=15.0,
        realized_annual_vol=0.15,
        current_equity=10_000_000.0,
        historical_closed_trades_count=205,
        rolling_bss=0.12,
        estimated_win_prob=0.60,
    )
    assert res_cal.regime_mode == "CALIBRATED_KELLY"


def test_sizing_production_mode_rejects_sub_200_override():
    import pytest
    from research.lab.config import PROD_THRESHOLD

    # Explicit threshold >= PROD_THRESHOLD is allowed in production
    eng_ok = PositionSizingEngine(is_production=True, cold_start_trade_threshold=PROD_THRESHOLD + 50)
    assert eng_ok.cold_start_trade_threshold == PROD_THRESHOLD + 50

    # Overriding to < PROD_THRESHOLD in production must raise ValueError
    with pytest.raises(ValueError, match="Production mode requires at least PROD_THRESHOLD"):
        PositionSizingEngine(is_production=True, cold_start_trade_threshold=PROD_THRESHOLD - 1)

    # In non-production (e.g. test harness), overriding < 200 is allowed
    eng_harness = PositionSizingEngine(is_production=False, cold_start_trade_threshold=10)
    assert eng_harness.cold_start_trade_threshold == 10


def test_sizing_nan_fail_closed():
    engine = PositionSizingEngine()
    # NaN ATR must fail closed, not skip noise trap and size up!
    res_nan = engine.compute_size(
        symbol="RELIANCE",
        entry_price=1000.0,
        stop_price=980.0,
        target_price=1040.0,
        atr14=float("nan"),
        realized_annual_vol=0.15,
        current_equity=10_000_000.0,
    )
    assert res_nan.is_aborted
    assert res_nan.shares_quantity == 0
    assert "Fail-closed" in res_nan.rationale
