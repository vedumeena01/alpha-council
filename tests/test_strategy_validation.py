"""Validation framework software checks. Market observations below are test fixtures."""

import csv
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO, StringIO
import json
from math import sqrt
from statistics import stdev
from zipfile import ZipFile

import pytest

from alphacouncil.data.provider import DailyCandle
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live.calendar import NseCalendar
from alphacouncil.validation import replay
from alphacouncil.validation.audit import audit_live_risk, audit_panel, verify_prefix
from alphacouncil.validation.data import (
    DATA_MODE, FIXTURE_MODE, REQUIRED_COLUMNS, DataError, NseBar, Panel, load_panel, source_url, study_sessions,
)
from alphacouncil.validation.metrics import performance, trade_metrics, trade_sequence_stress
from alphacouncil.validation.replay import COSTS, Study, Window, walk_forward
from alphacouncil.validation.report import StudyConfig, collect, write_report


def _archive(day, **changes):
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=sorted(REQUIRED_COLUMNS))
    writer.writeheader()
    writer.writerow({
        "TradDt": day.isoformat(), "Sgmt": "CM", "Src": "NSE", "FinInstrmTp": "STK", "TckrSymb": "INFY",
        "SctySrs": "EQ", "ISIN": "FIXTURE12345", "OpnPric": 110, "HghPric": 113, "LwPric": 108,
        "ClsPric": 112, "TtlTradgVol": 200000, "PrvsClsgPric": 109, **changes,
    })
    zipped = BytesIO()
    with ZipFile(zipped, "w") as output:
        output.writestr(source_url(day).rsplit("/", 1)[-1].removesuffix(".zip"), buffer.getvalue())
    return zipped.getvalue()


def _write_source(directory, day, blob):
    (directory / f"{day}.zip").write_bytes(blob)
    (directory / "sources.json").write_text(json.dumps({
        "version": 1, "mode": DATA_MODE, "archives": [{
            "session": str(day), "sha256": sha256(blob).hexdigest(), "url": source_url(day),
            "retrieved_utc": "2026-12-08T01:00:00+00:00",
        }],
    }), encoding="utf-8")


@pytest.fixture
def calendar():
    return NseCalendar()


@pytest.fixture
def panel(calendar):
    days = study_sessions(calendar, date(2026, 9, 1), date(2026, 10, 30))
    symbols = ("INFY", "TCS")
    return Panel(symbols, days, {
        day: {symbol: NseBar(DailyCandle(symbol, day, 108, 110, 106, 108, 100_000), "FIXTURE12345", 108)
              for symbol in symbols} for day in days
    })


def _set_bar(panel, index, symbol, open_, high, low, close, *, reference=108, isin="FIXTURE12345"):
    day = panel.sessions[index]
    panel.bars[day][symbol] = NseBar(DailyCandle(symbol, day, open_, high, low, close, 100_000), isin, reference)


def _intent(symbol, history, equity, day):
    if symbol != "INFY":
        return None
    return PendingLimitOrder(symbol, "NIFTY_IT", day.isoformat(), 100, 94, 115, 50, 7, 3, 2, 2, True, 300, 30)


def test_archive_integrity_and_provenance(tmp_path):
    day = date(2026, 12, 4)
    blob = _archive(day)
    _write_source(tmp_path, day, blob)
    panel = load_panel(tmp_path, (day,), ("INFY",))
    assert panel.sources[0].sha256 == sha256(blob).hexdigest()
    assert panel.bars[day]["INFY"].candle.session == day
    assert panel.bars[day]["INFY"].candle.volume == 200_000
    assert panel.bars[day]["INFY"].previous_close == 109
    (tmp_path / f"{day}.zip").write_bytes(blob + b"tampered")
    with pytest.raises(DataError, match="digest"):
        load_panel(tmp_path, (day,), ("INFY",))
    with pytest.raises(DataError, match="No verified NSE source"):
        load_panel(tmp_path, (day + timedelta(days=1),), ("INFY",))


@pytest.mark.parametrize("changes,error", [({"TradDt": "2026-12-03"}, "session mismatch"),
                                          ({"HghPric": 90}, "Invalid NSE archive")])
def test_archive_rejects_inconsistent_candles(tmp_path, changes, error):
    day = date(2026, 12, 4)
    _write_source(tmp_path, day, _archive(day, **changes))
    with pytest.raises(DataError, match=error):
        load_panel(tmp_path, (day,), ("INFY",))


def test_windows_are_disjoint_and_final_data_is_isolated(calendar):
    windows = walk_forward(225, 60, 25, 40)
    assert [(window.start, window.stop) for window in windows] == [(60, 85), (85, 110), (110, 135),
                                                                  (135, 160), (160, 185), (185, 225)]
    assert windows[-1].name == "final_holdout"
    with pytest.raises(DataError, match="calendar"):
        study_sessions(calendar, date(2026, 12, 24), date(2027, 1, 4))
    assert date(2026, 12, 25) not in study_sessions(calendar, date(2026, 12, 24), date(2026, 12, 28))


def test_replay_open_gap_stale_symbol_and_prefix_recovery(panel, calendar, monkeypatch):
    monkeypatch.setattr(replay, "scan_entry", _intent)
    start = 31
    _set_bar(panel, start, "INFY", 105, 117, 99, 103)
    _set_bar(panel, start + 1, "INFY", 90, 95, 88, 91)
    del panel.bars[panel.sessions[start + 1]]["TCS"]
    _set_bar(panel, start + 2, "INFY", 87, 90, 85, 88)
    window = Window("example", start, start + 4)
    study = Study(panel, calendar, 100_000)
    result = study.run(window, COSTS[0])
    assert result.days[1].missing_symbols == ("TCS",)
    assert len(result.trades) == 1
    exit_ = result.trades[0]
    assert exit_.trade.exit_at.date() == panel.sessions[start + 2]
    assert exit_.exit_event == "OPEN"
    assert exit_.trade.exit_price < 87
    assert exit_.stop_shortfall > (94 - 87) * exit_.trade.position.shares
    assert verify_prefix(study, window, result)["prefix_invariant"]
    assert all(prior < day for day, _, prior in result.decisions)


def test_same_bar_stop_has_priority_and_costs_are_adverse(panel, calendar, monkeypatch):
    monkeypatch.setattr(replay, "scan_entry", _intent)
    start = 31
    _set_bar(panel, start, "INFY", 106, 121, 92, 111)
    study = Study(panel, calendar, 100_000)
    base = study.run(Window("example", start, start + 1), COSTS[0])
    stress = study.run(Window("example", start, start + 1), COSTS[-1])
    assert base.trades[0].exit_event == "ENTRY_BAR_STOP"
    assert base.trades[0].simultaneous_barriers
    assert stress.trades[0].trade.exit_price < base.trades[0].trade.exit_price < 94
    assert stress.days[0].equity < base.days[0].equity < base.days[0].cash_benchmark
    assert base.days[0].buy_and_hold != base.days[0].cash_benchmark


def test_audit_detects_reference_and_identity_breaks(panel, calendar):
    _set_bar(panel, 1, "INFY", 83, 87, 80, 84, reference=85, isin="FIXTURE67890")
    result = audit_panel(panel, calendar)
    flag = next(event for event in result["discontinuity_flags"] if event["session"] == panel.sessions[1])
    assert set(flag["reasons"]) == {"ISIN_CHANGE", "PREVIOUS_CLOSE_REFERENCE_CHANGE", "ABS_OPEN_GAP_GE_20_PCT"}
    assert result["point_in_time_universe"] is False
    assert result["corporate_actions_reconciled"] is False


def test_metrics_and_seeded_trade_sequence_stress():
    metrics = performance([100, 110, 104.5])
    assert metrics["total_return_pct"] == pytest.approx(4.5)
    assert metrics["max_drawdown_pct"] == pytest.approx(5)
    assert metrics["sharpe"] == pytest.approx(sqrt(252) * 0.025 / stdev([0.1, -0.05]))
    assert metrics["sortino"] == pytest.approx(sqrt(252) * 0.025 / sqrt(0.0025 / 2))
    assert performance([100, 100, 100])["sharpe"] is None
    assert trade_metrics([50, -20, 0])["profit_factor"] == 2.5
    assert trade_metrics([50, -20, 0])["expectancy_inr"] == 10
    assert trade_metrics([50, 0])["profit_factor"] is None
    params = {"seed": 4, "paths": 100, "horizon": 50, "block_size": 4, "ruin_fraction": 0.5}
    assert trade_sequence_stress([0.01] * 8, **params)["risk_of_ruin"] is None
    sequence = [-0.09] * 10 + [0.09] * 10
    result = trade_sequence_stress(sequence, **params)
    assert result == trade_sequence_stress(sequence, **params)
    assert 0 < result["risk_of_ruin"] < 1
    assert result["permutation_max_drawdown_pct_p95"] > 0


def test_live_stop_restart_and_outage_fixture():
    report = audit_live_risk()
    assert report["mode"] == FIXTURE_MODE
    assert report["restart_journal_matches_continuous"]
    assert report["stale_symbol_and_feed_outage"]["position_held_during_stale_feed"]
    assert report["overnight_gap"]["modeled_fill_inr"] < 88


def test_reports_are_reproducible_and_fixtures_explicit(panel, calendar, tmp_path):
    config = StudyConfig(warmup=31, step=10, holdout=2, paths=20)
    report = collect(panel, calendar, config, "fixture-revision")
    paths = [tmp_path / "first", tmp_path / "second"]
    for path in paths:
        write_report(report, path)
    manifest = json.loads((paths[0] / "report.json").read_bytes())
    assert manifest["data_mode"] == FIXTURE_MODE
    assert manifest["is_exchange_data"] is False
    assert manifest["real_money_trading_enabled"] is False
    assert manifest["windows"][-1]["window"] == "final_holdout"
    assert manifest["audit"]["lookahead"][-1]["prefix_invariant"]
    assert manifest["monte_carlo"]["final_holdout"]["risk_of_ruin"] is None
    for left in paths[0].iterdir():
        assert left.read_bytes() == (paths[1] / left.name).read_bytes()
    assert "FIXTURE_SOFTWARE_VERIFICATION_ONLY" in (paths[0] / "daily_equity.csv").read_text()
    with pytest.raises(ValueError, match="new report"):
        write_report(report, paths[0])
