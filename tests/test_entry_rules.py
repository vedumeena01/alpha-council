"""Entry score, zone retests and sector support."""

from datetime import date, timedelta

import pytest

from alphacouncil.api.mock_data import scan_signals_for_universe
from alphacouncil.data.feed import Bar
from alphacouncil.execution.entry_rules import score_demand_zones, sector_support
from alphacouncil.execution.paper_trader import ForwardPaperTestingEngine

FLAT = (100, 100.6, 99.4, 100.1)
DROP = (100, 100.5, 94.5, 95)
BASE = (95, 96, 94, 95.3)
RALLY = (95.5, 101.5, 95.4, 101)
SECOND_RALLY = (101, 107.5, 100.8, 107)
PAUSE = (101, 101.8, 100.4, 101.2)
RETEST = (101, 101.5, 94.6, 101.2)
BREAK = (101, 101.5, 93, 101.2)

ZONE = [FLAT] * 22 + [DROP, BASE, RALLY]
FRESH_7 = ZONE + [SECOND_RALLY, (107, 107.6, 106.4, 107.1)]
FRESH_6 = ZONE + [PAUSE, PAUSE]
ONCE = ZONE + [SECOND_RALLY, PAUSE, RETEST, PAUSE]


def make(rows):
    start = date(2026, 1, 1)
    return [
        Bar((start + timedelta(days=i)).isoformat(), "INFY", *map(float, row), volume=1e6,
            upper_circuit=1000.0, lower_circuit=1.0, atr14=2.0, adv20=1e6)
        for i, row in enumerate(rows)
    ]


def base_zone(rows, supported):
    return next((z for z in score_demand_zones(make(rows), supported) if z.zone.proximal_line == 95.3), None)


@pytest.mark.parametrize(("rows", "score", "alone", "with_sector"), [
    (FRESH_7, 7.0, True, True),
    (FRESH_6, 6.0, False, True),
    (ONCE, 5.5, False, True),
    (ONCE + [RETEST, PAUSE], 4.0, False, False),
])
def test_score_separates_setups_and_weaker_ones_need_the_sector(rows, score, alone, with_sector):
    unsupported, unknown, supported = (base_zone(rows, value) for value in (False, None, True))
    assert unsupported.score == unknown.score == supported.score == score
    assert (unsupported.qualifies, unknown.qualifies, supported.qualifies) == (alone, alone, with_sector)


def test_consecutive_days_in_a_zone_are_one_retest_and_a_broken_zone_is_dropped():
    assert base_zone(ZONE + [SECOND_RALLY, PAUSE, RETEST, RETEST, PAUSE], True).score == 5.5
    assert base_zone(ZONE + [SECOND_RALLY, PAUSE, BREAK, PAUSE], True) is None


def moving(change):
    return make([(100, 130, 70, 100)] * 5 + [(100, 130, 70, 100 + change)] * 5)


def test_sector_support_uses_other_stocks_in_the_sector():
    bars = {"INFY": moving(-20), "TCS": moving(3), "WIPRO": moving(2), "RELIANCE": moving(5),
            "NEW1": moving(5), "NEW2": moving(5), "NEW3": moving(5)}
    assert sector_support(bars) == {
        "INFY": True, "TCS": False, "WIPRO": False,  # INFY's own fall does not count against INFY.
        "RELIANCE": None, "NEW1": None, "NEW2": None, "NEW3": None,
    }


def test_engine_and_dashboard_agree_on_a_supported_setup():
    for change, status in ((5, "ACTIONABLE_SETUP"), (-5, "BELOW_THRESHOLD")):
        peers = make([(100, 101, 99, 100)] * 22 + [(100, 130, 70, 100 + change)] * 5)
        universe = {"INFY": make(FRESH_6), "TCS": peers, "WIPRO": peers}
        engine = ForwardPaperTestingEngine(100_000, list(universe))
        engine._scan_and_place_pending_orders(universe, len(peers) - 1, "2026-01-27")
        signal = next(s for s in scan_signals_for_universe(universe, len(peers), set(), set(), True) if s.symbol == "INFY")
        assert signal.signal_status == status
        assert signal.sector_support_active is (change > 0)
        order = engine.pending_orders.get("INFY")
        assert (order is not None) is (change > 0)
        if order:
            assert (order.trade_score, order.limit_price) == (signal.trade_score, signal.proximal_line)
