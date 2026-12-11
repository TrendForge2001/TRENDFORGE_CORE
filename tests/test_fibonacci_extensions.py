"""Three positive reference levels on each side, independent of entry targets."""

import pytest

from indicators.fibonacci_extensions import extend_levels
from scanner.netvol_ema_rsi_pivot import signal_rows
from tests.test_net_volume_support_stops import ubl_evidence


def test_ubl_extensions_derive_from_recorded_monthly_reference():
    levels = {
        "P": 1251.2666666666667,
        "R3": 1378.2666666666667,
        "S3": 1124.2666666666667,
    }
    original = dict(levels)
    out = extend_levels(levels)
    assert levels == original
    for key, value in {
        "R4": 1412.8106666666667,
        "R5": 1456.7526666666668,
        "R6": 1505.2666666666667,
        "S4": 1089.7226666666668,
        "S5": 1045.7806666666665,
        "S6": 997.2666666666667,
    }.items():
        assert out[key] == pytest.approx(value)


def test_extensions_are_not_fabricated_without_range_or_as_negative_prices():
    assert extend_levels({"P": 100}) == {"P": 100}
    result = extend_levels({"P": 100, "R3": 300})
    assert not any(key in result for key in ("S4", "S5", "S6"))
    assert result["R6"] == 500


def test_extended_resistances_never_rescue_a_failed_first_target_entry():
    data = ubl_evidence()
    data["row"].update(FIB_MONTH_R4=10000, FIB_MONTH_R5=20000, FIB_MONTH_R6=30000)
    assert (
        signal_rows(data["previous"], data["row"], weekly=False, tick=0.05)["signal"]
        == "WAIT"
    )
