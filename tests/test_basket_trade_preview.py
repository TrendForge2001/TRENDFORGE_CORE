"""Recorded-price scenarios honor account allocation and modeled execution costs."""

import pytest

from services.basket_trade_preview import preview
from services.paper_admission_policy import capture
from tests.test_pc_paper_account_policy import book as book


def test_preview_caps_capital_and_accounts_for_costs_without_orders(book):
    values = dict(
        close=112,
        open=109,
        low=108,
        volume=160,
        EMA_20=108,
        EMA_50=105,
        RSI_WILDER_14=60,
        RSI_SMA_5=57,
        VOL_SMA_20_PREV=100,
        NET_VOLUME=160,
        NET_VOLUME_SUM_5=210,
        FIB_YEAR_S1=90,
        FIB_YEAR_P=100,
        FIB_YEAR_R1=110,
        FIB_YEAR_R2=125,
        FIB_YEAR_R3=140,
    )
    row = dict(
        status="candidate",
        signal_close=112,
        signal_evidence={
            "row": values,
            "previous": {"close": 107, "RSI_WILDER_14": 58},
        },
    )
    result = preview(row, capture(book.auto))
    assert result["executable"] is False
    assert result["basis"] == "recorded_signal_close"
    assert (
        0 < result["entry_value_including_fees"] <= result["allocation_limit"] == 50000
    )
    assert (
        result["quantity"] * (112 * 0.035)
        <= capture(book.auto)["capital"]
        * capture(book.auto)["risk_per_trade_percent"]
        / 100
    )
    assert result["target_scenario_fees"] > 0
    assert result["target_scenario_slippage"] > 0
    assert result["profit_if_all_targets_fill"] > 0
    assert result["loss_if_initial_stop_fills"] < 0


def test_filtered_setup_has_no_preview(book):
    with pytest.raises(ValueError, match="qualifying saved setup"):
        preview(dict(status="filtered"), capture(book.auto))
