"""Regression for UBL's R1 stop and the intended S2/S3 admission rule."""

import pytest

from scanner import netvol_ema_rsi_pivot as rules
from services import basket_paper_plan as plans
from tests.test_net_volume_variants import evidence


def ubl_evidence():
    return {
        "strategy_id": rules.STRATEGY_ID,
        "previous": {"close": 1273.5, "RSI_WILDER_14": 59.3630992569097},
        "row": {
            "EMA_20": 1260.7068876175963,
            "EMA_50": 1246.2525843808064,
            "RSI_WILDER_14": 66.61748045245412,
            "RSI_SMA_5": 61.75708058091614,
            "VOL_SMA_20_PREV": 124557.55,
            "NET_VOLUME": 292189,
            "NET_VOLUME_SUM_5": 416085,
            "open": 1273.5,
            "close": 1302.1,
            "low": 1258.9,
            "volume": 292189,
            "FIB_MONTH_S1": 1202.7526666666668,
            "FIB_MONTH_S2": 1172.7806666666665,
            "FIB_MONTH_S3": 1124.2666666666667,
            "FIB_MONTH_P": 1251.2666666666667,
            "FIB_MONTH_R1": 1299.7806666666665,
            "FIB_MONTH_R2": 1329.7526666666668,
            "FIB_MONTH_R3": 1378.2666666666667,
        },
    }


def test_ubl_cannot_be_admitted_by_tightening_its_stop_to_r1():
    data = ubl_evidence()
    result = rules.signal_rows(data["previous"], data["row"], weekly=False, tick=0.05)
    assert result["signal"] == "WAIT"
    assert not result["evidence"]["headroom_to_first_target"]
    assert all(
        v for k, v in result["evidence"].items() if k != "headroom_to_first_target"
    )
    with pytest.raises(ValueError, match="1.5R"):
        plans.plan_at_fill(
            {"policy_version": plans.VERSION, "signal_evidence": data}, 1306.15275
        )
    # Existing positions retain their saved v8 rule, rather than widening risk.
    old = plans.plan_at_fill(
        {"policy_version": plans.NET_VOLUME_V8, "signal_evidence": data}, 1306.15275
    )
    assert old["stoploss"] == 1299.7
    assert old["partial_target"] == pytest.approx(1329.8)
    assert old["fixed_allocation"] == 50000


@pytest.mark.parametrize("strategy_id", sorted(rules.STRATEGY_IDS))
@pytest.mark.parametrize(
    ("s2", "s3", "expected"),
    [(105, 100, 104.95), (None, 104, 103.95), (113, 104, 103.95), (None, None, None)],
)
def test_s2_priority_s3_fallback_and_no_ema_or_resistance_fallback(
    strategy_id, s2, s3, expected
):
    data = evidence(strategy_id)
    period = rules.parameters(strategy_id)[2]
    data["row"][f"FIB_{period}_S2"] = s2
    data["row"][f"FIB_{period}_S3"] = s3
    result = rules.signal_rows(
        data["previous"], data["row"], weekly=False, tick=0.05, strategy_id=strategy_id
    )
    if expected is None:
        assert result["signal"] != "BUY"
        assert not result["entry_plan"]
    else:
        assert result["signal"] == "BUY"
        assert result["entry_plan"]["stoploss"] == pytest.approx(expected)


def test_fill_headroom_is_rechecked_against_s2_without_retightening():
    data = evidence(rules.STRATEGY_ID)
    source = {"policy_version": plans.VERSION, "signal_evidence": data}
    assert plans.plan_at_fill(source, 112)["stoploss"] == 104.95
    with pytest.raises(ValueError, match="1.5R"):
        plans.plan_at_fill(source, 116)
