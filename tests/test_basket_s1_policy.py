"""User-approved S1/P entries, protective stops and equal-capital paper sizing."""

from database.repositories.strategy_runtime_state_repository import (
    StrategyRuntimeStateRepository,
)
from services import basket_paper_handoff as handoff
from services import basket_paper_plan as rules
from services.ema_pivot_basket import save_batch, saved_basket
from tests.test_basket_paper_handoff import LEVELS as CURRENT_LEVELS
from tests.test_basket_paper_handoff import NOW
from tests.test_pc_paper_account_policy import book as book

# Frozen historical S1 policy data; new Net Volume fixtures use a different S2.
LEVELS = {**CURRENT_LEVELS, "S2": 91}


def test_s1_targets_and_s2_stop_do_not_require_2r():
    plan = rules.plan_at_fill({"pivot_levels": LEVELS}, 97)
    assert plan["entry_pivot_name"] == "S1"
    assert (plan["partial_target"], plan["target2"]) == (99, 113)
    assert plan["stoploss"] == 91 and plan["stop_is_resting_order"]
    assert (plan["partial_target"] - 97) / plan["risk_per_share"] < 2
    fallback = rules.plan_at_fill({"pivot_levels": {**LEVELS, "S2": None}}, 97)
    assert fallback["stoploss"] == 87 and fallback["stop_reference_name"] == "S3"


def test_legacy_plans_keep_original_stop_and_targets():
    source = {
        "policy_version": rules.LEGACY_VERSION,
        "pivot_levels": LEVELS,
        "entry_pivot": 99,
    }
    plan = rules.plan_at_fill(source, 100)
    assert plan["policy_version"] == rules.LEGACY_VERSION
    assert plan["stoploss"] == 95 and plan["target2"] == 136
    assert not plan["stop_is_resting_order"]


def test_old_scan_is_not_replayed_under_new_pivot_rules(book, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    scope = dict(
        count=1,
        candle_at="2026-12-01",
        paper_requested_at=NOW.isoformat(),
        basket_policy_version=rules.OPEN_BANDS_VERSION,
    )
    save_batch(
        book.db, {}, "old-run", scope, 0, [dict(symbol="OLD", status="candidate")]
    )
    assert saved_basket(book.db)["paper"]["rows"]
    repository = StrategyRuntimeStateRepository(db=book.db)
    handoff.deliver(
        repository,
        book.auto,
        None,
        now=NOW,
        stopped_at=None,
        guard=lambda _: True,
        scanner=None,
    )
    assert (
        handoff.status(repository, None)["status"]
        == "basket_rules_changed_rescan_required"
    )
    assert not book.paper.runtime.portfolio.positions
