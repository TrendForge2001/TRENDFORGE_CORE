"""Reward-to-risk admission for native long strategies."""

from scanner.paper_scope import ALL_IDS, NET_VOLUME_IDS

DEFAULT_MINIMUM_RR = 2.0
STRATEGY_MINIMUMS = {
    "tf_macd_momentum_turn": 1.5,
    "tf_pivot_reversal": 1.5,
    **dict.fromkeys(NET_VOLUME_IDS, 2.0),
}


def native_floor(strategy_id):
    if strategy_id not in ALL_IDS:
        return None
    return STRATEGY_MINIMUMS.get(strategy_id, DEFAULT_MINIMUM_RR)


def native_rejection(strategy_id, *, entry, stop, target, partial_target=None):
    minimum = native_floor(strategy_id)
    if minimum is None or entry <= stop:
        return None
    first_target = strategy_id in NET_VOLUME_IDS
    reference = partial_target if first_target and partial_target is not None else target
    if reference is None or (reference - entry) / (entry - stop) + 1e-6 < minimum:
        return (
            "first_pivot_reward_risk_below_minimum"
            if first_target
            else "reward_risk_below_minimum"
        )
    return None
