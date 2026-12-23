import pytest

from scanner.reward_risk_policy import native_rejection


@pytest.mark.parametrize(
    ("strategy", "target", "partial", "expected"),
    [
        ("tf_macd_momentum_turn", 115, None, None),
        ("tf_pivot_reversal", 115, None, None),
        ("tf_pivot_reversal", 114, None, "reward_risk_below_minimum"),
        ("tf_adx_trend_pullback", 119, None, "reward_risk_below_minimum"),
        ("tf_donchian_breakout", 120, None, None),
        ("tf_netvol_ema_rsi_pivot", 150, 119, "first_pivot_reward_risk_below_minimum"),
        ("tf_netvol_long_term", 150, 120, None),
        ("tf_netvol_long_term", 119, None, "first_pivot_reward_risk_below_minimum"),
    ],
)
def test_native_reward_risk_floor(strategy, target, partial, expected):
    assert native_rejection(
        strategy, entry=100, stop=90, target=target, partial_target=partial
    ) == expected
