"""Reproduce the owner's below-S1 and above-R1 screenshots through real fills."""

import pytest

from services import basket_paper_plan as rules

BRITANNIA = dict(
    S3=3794.33, S2=4493.39, S1=4925.27, P=5624.33, R1=6323.39, R2=6755.27, R3=7454.33
)
SUNFLAG = dict(
    S3=137.71, S2=185.70, S1=215.35, P=263.34, R1=311.33, R2=340.98, R3=388.97
)


def test_legacy_open_bands_keep_successive_and_single_targets():
    brit = rules.plan_at_fill(
        dict(policy_version=rules.OPEN_BANDS_VERSION, pivot_levels=BRITANNIA), 4917
    )
    sun = rules.plan_at_fill(
        dict(policy_version=rules.OPEN_BANDS_VERSION, pivot_levels=SUNFLAG), 386.15
    )
    assert brit["partial_target"] == BRITANNIA["P"]
    assert sun["partial_target"] is None
    assert sun["target2"] == SUNFLAG["R3"]


def test_old_v2_positions_keep_original_s1_r1_rules():
    source = dict(policy_version=rules.S1_VERSION, pivot_levels=SUNFLAG)
    with pytest.raises(ValueError, match="below R1"):
        rules.plan_at_fill(source, 386.15)
    old = rules.plan_at_fill(source, 250)
    assert old["policy_version"] == rules.S1_VERSION
    assert old["partial_target"] == SUNFLAG["P"]


def test_missing_protection_or_profit_level_fails_with_specific_reason():
    with pytest.raises(ValueError, match="S2/S3 stop below"):
        rules.plan_at_fill({"pivot_levels": SUNFLAG}, 100)
    with pytest.raises(ValueError, match="profit target above"):
        rules.plan_at_fill({"pivot_levels": SUNFLAG}, 400)
