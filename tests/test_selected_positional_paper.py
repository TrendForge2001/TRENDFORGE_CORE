"""Selected forward-paper profiles preserve native rules and observed history."""

import json
import os
import subprocess
import sys

import pandas as pd
import pytest

from backtest.history_alignment import align_history
from scanner import positional_paper as scope
from services import approved_paper_plan, basket_paper_plan
from services import positional_paper_plan as plans
from services.positional_paper_signals import entry_blocker
from tests.test_history_alignment import history
from tests.test_pc_paper_account_policy import book as book
from tests.test_vwma_yearly_research import pivot_frame


def weekly_evidence():
    row = {
        "close": 112.0,
        "open": 109.0,
        "low": 108.0,
        "high": 114.0,
        "volume": 160.0,
        "EMA_20": 108.0,
        "EMA_50": 105.0,
        "RSI_WILDER_14": 60.0,
        "RSI_SMA_5": 57.0,
        "VOL_SMA_20_PREV": 100.0,
        "NET_VOLUME": 160.0,
        "NET_VOLUME_SUM_5": 210.0,
        **{
            f"FIB_MONTH_{key}": value
            for key, value in {
                "S1": 110,
                "S2": 105,
                "S3": 100,
                "P": 115,
                "R1": 125,
                "R2": 140,
                "R3": 155,
            }.items()
        },
    }
    return {
        "execution_profile": scope.VERSION,
        "strategy_id": scope.NETVOL,
        "signal_at": "2026-12-20T23:59:59+05:30",
        "observed_signal_session": "2026-12-18",
        "row": row,
        "previous": {**row, "close": 107, "RSI_WILDER_14": 58},
    }


def test_ipo_cannot_shorten_the_requested_two_year_portfolio_window():
    raw = history(520)
    aligned, report = align_history(
        {"OLD": raw, "IPO_A": raw.iloc[-130:], "IPO_B": raw.iloc[-130:]},
        preserve_window=True,
    )
    assert set(aligned) == {"OLD"}
    assert aligned["OLD"].index.equals(raw.index)
    assert report["bars"] == 520
    assert {row["reason"] for row in report["excluded_symbols"]} == {
        "insufficient_requested_window_history"
    }


def test_full_window_alignment_does_not_hide_missing_interior_stops():
    raw = history(520)
    aligned, report = align_history(
        {"COMPLETE": raw, "MISSING": raw.drop(raw.index[200])}, preserve_window=True
    )
    assert set(aligned) == {"COMPLETE"}
    assert (
        report["excluded_symbols"][0]["reason"] == "interior_candle_calendar_mismatch"
    )


def test_weekly_plan_reprices_and_restores_without_changing_old_daily_plan():
    plan = plans.at_fill(weekly_evidence(), 112.0)
    assert plan["mode"] == "positional"
    assert plan["stoploss"] == pytest.approx(104.95)
    assert plan["post_partial_stop"] == pytest.approx(112 * 1.003)
    assert approved_paper_plan.is_approved(plan)
    assert (
        approved_paper_plan.validate(
            scope.NETVOL,
            plan,
            entry=112,
            stop=plan["stoploss"],
            target=140,
            mode="positional",
            restoring=True,
        )
        == plan
    )
    with pytest.raises(ValueError, match="invalidates"):
        plans.at_fill(weekly_evidence(), 114)
    assert basket_paper_plan.VERSION != plans.VERSION


def test_weekly_entry_is_not_reused_during_the_following_week(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_POSITIONAL_PAPER_ENABLED", "true")
    evidence = weekly_evidence()
    assert (
        entry_blocker(
            scope.NETVOL,
            "EXAMPLE",
            evidence,
            pd.Timestamp("2026-12-21 10:00", tz="Asia/Kolkata"),
        )
        is None
    )
    assert (
        entry_blocker(
            scope.NETVOL,
            "EXAMPLE",
            evidence,
            pd.Timestamp("2026-12-22 10:00", tz="Asia/Kolkata"),
        )
        == "weekly_signal_entry_session_expired"
    )
    assert (
        entry_blocker(
            scope.NETVOL, "EXAMPLE", {}, pd.Timestamp("2026-12-21", tz="Asia/Kolkata")
        )
        == "weekly_positional_evidence_required"
    )


def test_vwma_restores_native_conditional_stops_and_confirmed_targets():
    frame = pivot_frame()
    evidence = {
        "execution_profile": scope.VERSION,
        "strategy_id": scope.VWMA,
        "signal_at": frame.index[1].isoformat(),
        "row": frame.iloc[1].to_dict(),
        "previous": frame.iloc[0].to_dict(),
    }
    plan = plans.at_fill(evidence, 103.0)
    assert plan["partial_target"] == 110
    assert plan["second_target"] == 120
    assert plan["target2"] == 130
    assert plan["stop_is_resting_order"] is False
    assert (
        approved_paper_plan.validate(
            scope.VWMA,
            plan,
            entry=103,
            stop=90,
            target=130,
            mode="swing",
            restoring=True,
        )
        == plan
    )
    plan["profit_qualified"] = False
    assert plans.targets_allowed(plan) is False
    assert plans.targets_allowed({**plan, "profit_qualified": True}) is True
    altered = frame.iloc[2].copy()
    altered["RSI_WILDER_14"] = 20
    altered["open"] = 95
    assert (
        plans.closed_exit(frame.iloc[1], altered, plan)
        == "RSI_GAP_CLOSE_CONFIRMED_EXIT"
    )


def test_selected_catalog_is_exactly_four_and_frozen_runs_cannot_start():
    script = """
import json
from scanner import positional_paper as scope
from scanner.strategy_registry import list_strategies, get_strategy
from scanner.strategy_scope import require_entry_scope
from services.strategy_paper_automation import StrategyPaperAutomation
rows = list_strategies()
assert {row["strategy_id"] for row in rows} == scope.IDS
assert StrategyPaperAutomation._executable_strategy_ids() == scope.IDS
for key in scope.FROZEN:
    assert get_strategy(key)["implementation_status"] == "frozen_research"
    try:
        require_entry_scope(key, mode="swing", allow_research=True)
    except ValueError as exc:
        assert "Frozen" in str(exc)
    else:
        raise AssertionError(key)
print(json.dumps(sorted(scope.IDS)))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env={**os.environ, "TRENDFORGE_POSITIONAL_PAPER_ENABLED": "true"},
        check=True,
    )
    assert set(json.loads(result.stdout)) == scope.IDS


def test_ema_final_entry_rejects_symbols_outside_official_nifty50(monkeypatch):
    from api.workbench_router import _stock_list_catalog

    monkeypatch.setenv("TRENDFORGE_POSITIONAL_PAPER_ENABLED", "true")
    monkeypatch.setattr(
        _stock_list_catalog(),
        "load",
        lambda *_: {"members": [{"symbol": f"STOCK{n}"} for n in range(50)]},
    )
    now = pd.Timestamp("2026-12-21 10:00", tz="Asia/Kolkata")
    assert entry_blocker("tf_medium_ema50_100", "STOCK0", {}, now) is None
    assert (
        entry_blocker("tf_medium_ema50_100", "SMALLCAP", {}, now)
        == "outside_selected_nifty50_universe"
    )


def test_weekly_and_vwma_open_and_restore_in_one_limited_account(book, monkeypatch):
    if not scope.enabled():
        # Registry selection happens at process startup, just as on Render.
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                __file__
                + "::test_weekly_and_vwma_open_and_restore_in_one_limited_account",
            ],
            env={**os.environ, "TRENDFORGE_POSITIONAL_PAPER_ENABLED": "true"},
            check=True,
        )
        return
    from types import SimpleNamespace

    from services.paper_trading_runtime import PaperTradingRuntime
    from services.paper_trading_service import PaperTradingService

    monkeypatch.setenv("TRENDFORGE_POSITIONAL_PAPER_ENABLED", "true")
    book.auto.allowed_signals = ("STRONG BUY", "BUY")
    now = pd.Timestamp("2026-12-21 10:00", tz="Asia/Kolkata").to_pydatetime()
    frame = pivot_frame()
    daily = {
        "execution_profile": scope.VERSION,
        "strategy_id": scope.VWMA,
        "signal_at": "2026-12-18T09:15:00+05:30",
        "row": frame.iloc[1].to_dict(),
        "previous": frame.iloc[0].to_dict(),
    }
    evidence = [weekly_evidence(), daily]
    for symbol, source, price in zip(
        ("WEEKLY", "DAILY"), evidence, (112, 103), strict=True
    ):
        key = source["strategy_id"]
        plan = plans.at_fill(source, price)
        candidate = {
            "symbol": symbol,
            "strategy_id": key,
            "paper_plan": plan,
            "technical_mode": plan["mode"],
            "execution_eligible": True,
            "signal": {
                "signal": "BUY",
                "entry": price,
                "stoploss": plan["stoploss"],
                "target2": plan["target2"],
                "overall_score": 100,
                "confidence": 100,
            },
        }
        result = book.auto.evaluate_candidate(candidate, now=now)
        assert result["approved"], result["reasons"]
        if key == scope.VWMA:
            assert result["planned_initial_risk"] <= 500
        book.paper.open(
            SimpleNamespace(
                symbol=symbol,
                side="BUY",
                strategy_id=key,
                price=result["entry"],
                quantity=result["quantity"],
                stoploss=result["stoploss"],
                target2=result["target2"],
                trade_mode=plan["mode"],
                paper_plan=result["paper_plan"],
            ),
            now=now,
        )
    assert len(book.paper.runtime.portfolio.positions) == 2
    assert (
        sum(
            p.quantity * p.average_price
            for p in book.paper.runtime.portfolio.positions.values()
        )
        < 100000
    )
    assert (
        "maximum_open_positions_reached"
        in book.auto.account_entry_limits(now)["reasons"]
    )
    restored = PaperTradingService(
        PaperTradingRuntime(trades=book.repository),
        enabled=True,
        environment_kill_switch=False,
    )
    assert restored.restore_open() == 2
    assert {p.strategy_id for p in restored.runtime.portfolio.positions.values()} == {
        scope.NETVOL,
        scope.VWMA,
    }
