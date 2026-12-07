"""User-approved S1/P entries, protective stops and equal-capital paper sizing."""

from copy import deepcopy
from types import SimpleNamespace

from database.repositories.strategy_runtime_state_repository import (
    StrategyRuntimeStateRepository,
)
from services import basket_paper_handoff as handoff
from services import basket_paper_plan as rules
from services.ema_pivot_basket import save_batch, saved_basket
from tests.test_basket_paper_handoff import LEVELS, NOW
from tests.test_pc_paper_account_policy import book as book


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


def test_two_half_capital_fills_partial_at_p_and_stop_at_s2(book, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    repository = StrategyRuntimeStateRepository(db=book.db)
    rows = [
        dict(
            symbol=symbol,
            status="candidate",
            first_target_r=0.3,
            pivot=95,
            pivot_levels=deepcopy(LEVELS),
        )
        for symbol in ("A", "B", "C")
    ]
    scope = dict(
        count=3,
        candle_at="2026-12-01",
        paper_requested_at=NOW.isoformat(),
        basket_policy_version=rules.VERSION,
    )
    save_batch(book.db, {}, "s1-run", scope, 0, rows)
    quotes = SimpleNamespace(
        prices_with_failures=lambda instruments, **kwargs: (
            {
                name: {"last_price": 97, "timestamp": NOW.isoformat()}
                for name in instruments
            },
            {},
        )
    )
    # Each candidate is independently checked against the same two-position book.
    assert book.auto.max_entries_per_scan == 2
    handoff.deliver(
        repository, book.auto, quotes, now=NOW, stopped_at=None, guard=lambda _: True
    )
    positions = book.paper.runtime.portfolio.positions
    assert len(positions) == 2
    for position in positions.values():
        assert 49_800 < position.quantity * position.average_price <= 50_000
    assert (
        "maximum_open_positions_reached"
        in book.auto.account_entry_limits(NOW)["reasons"]
    )
    original = positions["A"].quantity
    book.paper.monitor({"A": 99}, now=NOW)
    assert positions["A"].quantity == original - original // 2
    assert positions["A"].paper_plan["partial_taken"]
    book.paper.monitor({"A": 90}, now=NOW)
    assert "A" not in positions


def test_old_scan_is_not_replayed_under_new_pivot_rules(book, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "true")
    scope = dict(count=1, candle_at="2026-12-01", paper_requested_at=NOW.isoformat())
    save_batch(
        book.db, {}, "old-run", scope, 0, [dict(symbol="OLD", status="candidate")]
    )
    assert saved_basket(book.db)["paper"]["rows"]
    repository = StrategyRuntimeStateRepository(db=book.db)
    handoff.deliver(
        repository, book.auto, None, now=NOW, stopped_at=None, guard=lambda _: True
    )
    assert (
        handoff.status(repository, None)["status"]
        == "basket_rules_changed_rescan_required"
    )
    assert not book.paper.runtime.portfolio.positions
