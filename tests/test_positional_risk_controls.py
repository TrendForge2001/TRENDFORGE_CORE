"""Cost-aware paper sizing, global entry gate and immutable exit lineage."""

import os
import subprocess
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

from scanner import positional_risk as risk
from services import approved_paper_plan, basket_paper_handoff
from services.paper_admission_policy import admit, capture
from services.positional_paper_plan import at_fill
from services.positional_risk_gate import RegimeGate
from tests.test_pc_paper_account_policy import book as book
from tests.test_selected_positional_paper import weekly_evidence

NOW = pd.Timestamp("2026-12-21 10:00", tz="Asia/Kolkata").to_pydatetime()


def state(equity=100000):
    return dict(
        symbol_open=False,
        symbol_entered_today=False,
        open_positions=0,
        daily_entries=0,
        daily_realized_loss=0,
        daily_realized_pnl=0,
        unrealized_pnl=0,
        equity=equity,
        realized_pnl=0,
        committed=0,
        open_entry_fees=0,
    )


def revised_weekly():
    evidence = {**weekly_evidence(), "execution_profile": risk.PROFILE_VERSION}
    return at_fill(evidence, 112)


def test_risk_overlay_preserves_native_stop_and_targets_and_old_plan():
    legacy = at_fill(
        {**weekly_evidence(), "execution_profile": "selected-positional-paper-v1"}, 112
    )
    updated = revised_weekly()
    for field in ("stoploss", "partial_target", "target2", "post_partial_stop"):
        assert updated[field] == legacy[field]
    assert legacy["position_sizing"] == "fixed_capital"
    assert updated["position_sizing"] == "risk"
    assert "fixed_allocation" not in updated
    assert (
        approved_paper_plan.validate(
            updated["strategy_id"],
            updated,
            entry=112,
            stop=updated["stoploss"],
            target=140,
            mode="positional",
            restoring=True,
        )
        == updated
    )
    assert (
        approved_paper_plan.validate(
            legacy["strategy_id"],
            legacy,
            entry=112,
            stop=legacy["stoploss"],
            target=140,
            mode="positional",
            restoring=True,
        )
        == legacy
    )


def test_cost_aware_sizing_replaces_fixed_fifty_thousand(book):
    plan = revised_weekly()
    result = admit(
        capture(book.auto), plan=plan, score=100, confidence=100, now=NOW, state=state()
    )
    assert result["approved"], result["reasons"]
    assert result["risk_sizing_applied"] is True
    assert result["planned_initial_risk"] <= 500
    assert result["allocation_budget"] <= 33300
    assert 0 < result["quantity"] * 112 < 10000


def test_sizing_floor_changes_quantity_never_the_structural_stop(book):
    base = revised_weekly()
    narrow = risk.apply(
        {**base, "entry": 100, "stoploss": 98, "partial_target": 110, "target2": 120}
    )
    assert narrow["stoploss"] == 98
    assert narrow["sizing_distance"] == pytest.approx(3.5)
    result = admit(
        capture(book.auto),
        plan=narrow,
        score=100,
        confidence=100,
        now=NOW,
        state=state(),
    )
    assert result["planned_initial_risk"] <= 500
    assert result["quantity"] < 143
    assert narrow["stoploss"] == 98


@pytest.mark.parametrize("equity", [50000, 100000, 150000])
def test_risk_does_not_scale_past_half_percent_or_notional_cap(book, equity):
    result = admit(
        capture(book.auto),
        plan=revised_weekly(),
        score=100,
        confidence=100,
        now=NOW,
        state=state(equity),
    )
    assert result["planned_initial_risk"] <= equity * 0.005
    assert result["allocation_budget"] <= equity * 0.333


def test_all_new_profile_entries_reject_prices_below_one_hundred(book):
    plan = risk.apply(
        {
            **revised_weekly(),
            "entry": 99,
            "stoploss": 93,
            "partial_target": 112,
            "target2": 125,
        }
    )
    result = admit(
        capture(book.auto), plan=plan, score=100, confidence=100, now=NOW, state=state()
    )
    assert "entry_below_100_inr" in result["reasons"]


@pytest.mark.parametrize(
    ("close", "rsi", "expected"),
    [
        (100, 48, None),
        (99, 60, "nifty_50_below_ema50"),
        (101, 47.99, "nifty_50_rsi_below_48"),
    ],
)
def test_new_global_gate_uses_completed_evidence_and_strict_below_thresholds(
    monkeypatch, close, rsi, expected
):
    from services.streak_scans import _expected_bar

    bars = pd.DataFrame(index=pd.date_range(end=_expected_bar(NOW, "1d"), periods=60))
    monkeypatch.setattr(basket_paper_handoff, "_bars", lambda *_: bars)
    monkeypatch.setattr(
        basket_paper_handoff,
        "add_indicators",
        lambda _: pd.DataFrame([{"close": close, "EMA_50": 100, "RSI_WILDER_14": rsi}]),
    )
    scanner = SimpleNamespace(market_data=SimpleNamespace(candles=lambda *a, **k: bars))
    assert (
        basket_paper_handoff.nifty_regime_blocker(scanner, NOW, allow_equal=True)
        == expected
    )


def test_missing_index_data_blocks_and_cache_expires(monkeypatch):
    import services.positional_risk_gate as gate_module

    times = [0]
    calls = []
    answers = ["nifty_50_completed_candles_unavailable", None]
    monkeypatch.setattr(
        gate_module,
        "nifty_regime_blocker",
        lambda *a, **k: calls.append(True) or answers[len(calls) - 1],
    )
    gate = RegimeGate(None, clock=lambda: times[0], ttl=15)
    assert gate.check(NOW) == "nifty_50_completed_candles_unavailable"
    assert gate.check(NOW) == "nifty_50_completed_candles_unavailable"
    assert len(calls) == 1
    times[0] = 16
    assert gate.check(NOW) is None
    assert len(calls) == 2


def test_production_risk_gate_sizing_and_legacy_restore():
    script = r"""
from types import SimpleNamespace
from scanner import positional_paper as scope
from scanner import positional_risk as risk
from scanner.strategy_registry import REGISTRY_VERSION
from services.positional_paper_plan import at_fill
from services.approved_paper_plan import validate
from services.paper_trading_runtime import PaperTradingRuntime
from services.paper_trading_service import PaperTradingService
from tests.test_selected_positional_paper import weekly_evidence
from tests.test_pc_paper_account_policy import book as book_fixture
from tests.test_positional_risk_controls import NOW
from _pytest.monkeypatch import MonkeyPatch
from pathlib import Path
from tempfile import TemporaryDirectory
assert REGISTRY_VERSION == "strategy-v23-positional-risk"
with TemporaryDirectory() as temp:
    monkey = MonkeyPatch()
    fixture = book_fixture.__wrapped__(Path(temp), monkey)
    book = next(fixture)
    try:
        gate = SimpleNamespace(check=lambda _: None)
        book.auto.regime_gate = gate
        book.paper.regime_gate = gate
        book.auto.allowed_signals = ("BUY", "STRONG BUY")
        evidence = {**weekly_evidence(), "execution_profile": scope.VERSION}
        plan = at_fill(evidence, 112)
        candidate = dict(symbol="WEEKLY", strategy_id=scope.NETVOL,
            paper_plan=plan, technical_mode="positional", execution_eligible=True,
            signal=dict(signal="BUY", entry=112, stoploss=plan["stoploss"],
                        target2=140, overall_score=100, confidence=100))
        admitted = book.auto.evaluate_candidate(candidate, now=NOW)
        assert admitted["approved"], admitted["reasons"]
        assert admitted["planned_initial_risk"] <= 500
        order = SimpleNamespace(symbol="WEEKLY", strategy_id=scope.NETVOL, side="BUY",
            price=admitted["entry"], quantity=admitted["quantity"],
            stoploss=admitted["stoploss"], target2=140, trade_mode="positional",
            paper_plan=admitted["paper_plan"])
        gate.check = lambda _: "nifty_50_below_ema50"
        assert not book.auto.evaluate_candidate(candidate, now=NOW)["approved"]
        try:
            book.paper.open(order, now=NOW)
        except ValueError:
            pass
        else:
            raise AssertionError("Manual opening bypassed global index gate")
        gate.check = lambda _: None
        order.quantity = admitted["quantity"] + 100
        try:
            book.paper.open(order, now=NOW)
        except ValueError:
            pass
        else:
            raise AssertionError("Oversized paper order was accepted")
        order.quantity = admitted["quantity"]
        book.paper.open(order, now=NOW)
        restored = PaperTradingService(PaperTradingRuntime(trades=book.repository),
            enabled=True, environment_kill_switch=False)
        assert restored.restore_open() == 1
        legacy_source = {**weekly_evidence(), "execution_profile": scope.LEGACY_VERSION}
        legacy = at_fill(legacy_source, 112)
        validate(scope.NETVOL, legacy, entry=112, stop=legacy["stoploss"], target=140,
                 mode="positional", restoring=True)
    finally:
        fixture.close()
        monkey.undo()
"""
    subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        env={
            **os.environ,
            "TRENDFORGE_POSITIONAL_PAPER_ENABLED": "true",
            "TRENDFORGE_POSITIONAL_RISK_ENABLED": "true",
        },
    )


def test_daily_profiles_reprice_with_frozen_risk_controls_in_fresh_process():
    script = r"""
from scanner import positional_paper as scope
from scanner import positional_risk as risk
from services.positional_paper_plan import at_fill
from services.approved_paper_plan import from_signal, validate
from tests.test_vwma_yearly_research import pivot_frame
base = dict(close=112, open=110, high=114, low=108, volume=2000,
    EMA_50=111, EMA_100=110, EMA_200=109, EMA_RESEARCH_BARS=500,
    RSI_WILDER_14=60, VOL_SMA_20=1000)
base.update({"FIB_YEAR_" + key: value for key, value in
    dict(S3=70, S2=80, S1=90, P=100, R1=125, R2=140, R3=160).items()})
for key in scope.EMA_IDS:
    prior = {**base, "EMA_50": 109,
        "EMA_100": 108 if key == "tf_long_ema100_200" else 110}
    source = dict(execution_profile=scope.VERSION, strategy_id=key,
        signal_at="2026-12-18T09:15:00+05:30", row=base, previous=prior)
    plan = at_fill(source, 112)
    plan = from_signal(key, plan, 112.1)
    assert plan["risk_policy_version"] == risk.VERSION
    assert plan["strategy_risk_fraction"] == .005
    assert plan["capital_fraction_cap"] == .333
    assert plan["sizing_distance"] >= 112.1 * .035
    validate(key, plan, entry=112.1, stop=plan["stoploss"],
        target=plan["target2"], mode="positional")
frame = pivot_frame()
source = dict(execution_profile=scope.VERSION, strategy_id=scope.VWMA,
    signal_at="2026-12-18T09:15:00+05:30",
    row=frame.iloc[1].to_dict(), previous=frame.iloc[0].to_dict())
plan = at_fill(source, 103)
plan = from_signal(scope.VWMA, plan, 103.1)
assert plan["stoploss"] == 90
assert plan["partial_target"] == 110
assert not plan["stop_is_resting_order"]
validate(scope.VWMA, plan, entry=103.1, stop=90, target=130, mode="swing")
"""
    subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        env={
            **os.environ,
            "TRENDFORGE_POSITIONAL_PAPER_ENABLED": "true",
            "TRENDFORGE_POSITIONAL_RISK_ENABLED": "true",
        },
    )
