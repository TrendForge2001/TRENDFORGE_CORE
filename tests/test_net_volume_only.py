"""Owner-selected Net Volume scope, isolated paper lane and frozen old exits."""

from types import SimpleNamespace

import pytest

from scanner.netvol_ema_rsi_pivot import LONG_STRATEGY_ID, STRATEGY_ID
from scanner.strategy_horizons import horizon_strategies
from scanner.strategy_registry import historical_strategy_for_exit, list_strategies
from scanner.strategy_scope import require_entry_scope
from services import basket_paper_plan as plans
from services.paper_trading_runtime import PaperTradingRuntime
from tests.test_basket_paper_handoff import NOW, queue
from tests.test_paper_operator_request import setup as setup
from tests.test_pc_paper_account_policy import book as book
from tests.test_saved_strategy_automation import build
from tests.test_scanner_workflow import repository as repository


def test_catalog_research_scanners_do_not_implicitly_enable_paper():
    from scanner.paper_scope import ALL_IDS

    assert {row["strategy_id"] for row in list_strategies()} == ALL_IDS
    assert {
        row["strategy_id"] for row in list_strategies() if row["paper_eligible"]
    } == {STRATEGY_ID, LONG_STRATEGY_ID}
    for horizon, key in [("short_term", STRATEGY_ID), ("long_term", LONG_STRATEGY_ID)]:
        assert key in {
            row["strategy_id"] for row in horizon_strategies(horizon).values()
        }
    assert not horizon_strategies("medium_term")
    with pytest.raises(ValueError, match="retired"):
        require_entry_scope("tf_swing_ema20_50_rsi_volume", mode="swing")
    assert historical_strategy_for_exit("tf_swing_ema20_50_rsi_volume")["strategy_id"]


def test_paper_start_has_only_full_nifty500_daily_scope(monkeypatch):
    monkeypatch.delenv("TRENDFORGE_PAPER_STRATEGY_IDS", raising=False)
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "false")
    env = build()
    result = env.service.configure(True, strategy_ids=[STRATEGY_ID])
    assert result["admission_mode"] == "net_volume"
    assert result["target_strategy_ids"] == [STRATEGY_ID]
    assert result["universe"] == "NIFTY 500"
    env.service.configure(False)
    for change in [
        dict(strategy_ids=["tf_swing_ema20_50_rsi_volume"]),
        dict(universe="NIFTY 100"),
        dict(symbols=["TCS"]),
        dict(assume_short_borrow=True),
    ]:
        with pytest.raises(ValueError):
            env.service.configure(True, **change)


def test_retired_saved_scope_migrates_without_auto_start(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "false")
    env = build()
    env.repo.saved[env.service.CONFIG_KEY] = dict(
        enabled=True,
        strategy_ids=["tf_swing_ema20_50_rsi_volume"],
        admission_mode="research",
        universe="NIFTY 200",
    )
    restored = build(repo=env.repo).service.status()
    assert not restored["enabled"]
    assert restored["resume_required"]
    assert restored["settings_saved"]
    assert restored["target_strategy_ids"] == [STRATEGY_ID]
    assert restored["admission_mode"] == "net_volume"
    assert restored["universe"] == "NIFTY 500"


def test_daily_paper_lane_never_starts_old_multi_strategy_scans(monkeypatch):
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "false")
    env = build()
    queued = []
    monkeypatch.setattr(env.service, "_queue_net_volume", lambda: queued.append(True))
    env.service.configure(True)
    assert env.service.tick()["status"] == "monitoring_net_volume"
    assert queued == [True]
    assert not env.scans and not env.executions and not env.validations
    env.service.configure(False)
    env.service.tick()
    assert queued == [True]


def test_previous_net_volume_book_restores_with_original_identity(book):
    from services.ema_pivot_basket import saved_basket

    queue(book)
    evidence = saved_basket(book.db)["paper"]["rows"][0]["signal_evidence"]
    legacy = plans.plan_at_fill(
        dict(policy_version=plans.NET_VOLUME_V5, signal_evidence=evidence), 100
    )
    assert legacy["strategy_id"] == plans.STRATEGY_ID
    # Seed a pre-existing v5 position, as loaded from a previous deployment.
    book.paper.runtime.open(
        SimpleNamespace(
            symbol="OLD",
            side="BUY",
            price=100,
            quantity=2,
            stoploss=legacy["stoploss"],
            target2=legacy["target2"],
            trade_mode="swing",
            strategy_id=plans.STRATEGY_ID,
            paper_plan=legacy,
            restoring=True,
        ),
        now=NOW,
    )
    restored = PaperTradingRuntime(trades=book.repository)
    assert restored.restore_open() == 1
    assert (
        restored.portfolio.positions["OLD"].paper_plan["policy_version"]
        == plans.NET_VOLUME_V5
    )
    assert restored.portfolio.positions["OLD"].paper_plan[
        "post_partial_stop"
    ] == pytest.approx(100.3)


def test_reports_use_net_volume_rules_and_correct_defaults():
    from scanner.strategy_registry import get_strategy
    from services.stock_report_rules import readable_rules
    from services.stock_report_service import DEFAULTS

    assert DEFAULTS == {"short_term": STRATEGY_ID, "long_term": LONG_STRATEGY_ID}
    for horizon in DEFAULTS:
        rules = readable_rules(get_strategy(STRATEGY_ID), horizon)
        assert any("negative signed volume" in rule for rule in rules["exit_rules"])
        assert not any("RSI14 below 30" in rule for rule in rules["stoploss_rules"])


def test_one_use_operator_starts_net_volume_without_old_validation(setup):
    env = setup
    env.command["action"] = "start_net_volume_paper"
    env.run()
    assert len(env.starts) == 1
    assert env.starts[0][1]["strategy_ids"] == [STRATEGY_ID]
    assert env.starts[0][1]["universe"] == "NIFTY 500"
    assert env.starts[0][1]["admission_mode"] == "net_volume"
    assert not env.requests
    env.run()
    assert len(env.starts) == 1


@pytest.mark.parametrize(
    "check", ["kite_authenticated", "kill_switch_off", "quote_exit_monitor_running"]
)
def test_net_volume_operator_never_arms_when_health_check_fails(setup, check):
    env = setup
    env.command["action"] = "start_net_volume_paper"
    env.checks[check] = False
    env.run()
    assert not env.starts and not env.requests


def test_public_catalog_and_detail_hide_retired_strategies():
    from fastapi.testclient import TestClient

    from api.app import create_app

    client = TestClient(create_app(SimpleNamespace()))
    assert (
        client.get("/technical/strategies/tf_swing_ema20_50_rsi_volume").status_code
        == 404
    )
    assert client.get("/technical/strategies/" + STRATEGY_ID).status_code == 200


def test_automatic_daily_job_is_durable_idempotent_and_respects_pause(
    book, monkeypatch
):
    from database.repositories.strategy_runtime_state_repository import (
        StrategyRuntimeStateRepository,
    )
    from services.basket_scan_worker import BasketScanWorker
    from services.streak_scans import _expected_bar

    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "false")
    env = build()
    env.service.repository = StrategyRuntimeStateRepository(db=book.db)
    scope = dict(
        universe="NIFTY 500",
        count=500,
        page_size=5,
        revision="a" * 64,
        candle_at=_expected_bar(env.now, "1d").date().isoformat(),
        basket_policy_version=plans.VERSION,
    )
    worker = BasketScanWorker(
        lambda: book.db, lambda **kwargs: {**scope, **kwargs}, lambda **kwargs: None
    )
    env.service.basket_worker = worker
    env.service._queue_net_volume()
    first = worker.status()
    env.service._queue_net_volume()
    assert worker.status()["run_id"] == first["run_id"]
    assert first["send_to_paper"] is True
    assert first["scope"]["universe"] == "NIFTY 500"
    worker.control(first["run_id"], "pause")
    env.service._queue_net_volume()
    assert worker.status()["status"] == "paused"


def test_net_volume_scan_queues_research_with_its_own_identity(repository):
    from services.scanner_workflow import ScannerWorkflow
    from tests.test_scanner_workflow import scan

    scan(repository, "net-volume-scan", strategy=STRATEGY_ID)
    rows = ScannerWorkflow(repository).queue()
    assert {row["symbol"] for row in rows} == {"BUYCO", "EXITCO"}
    assert {row["strategy_id"] for row in rows} == {STRATEGY_ID}


def test_long_paper_scope_is_selectable_without_enabling_other_strategies(monkeypatch):
    monkeypatch.setenv(
        "TRENDFORGE_PAPER_STRATEGY_IDS", f"{STRATEGY_ID},{LONG_STRATEGY_ID}"
    )
    monkeypatch.setenv("TRENDFORGE_PAPER_BASKET_ENABLED", "false")
    env = build()
    status = env.service.configure(True, strategy_ids=[LONG_STRATEGY_ID])
    assert status["admission_mode"] == "net_volume"
    assert status["target_strategy_ids"] == [LONG_STRATEGY_ID]
    env.service.configure(False)
    with pytest.raises(ValueError):
        env.service.configure(True, strategy_ids=[STRATEGY_ID, LONG_STRATEGY_ID])


def test_one_use_owner_command_starts_all_six(setup, monkeypatch):
    from scanner.paper_scope import ALL_IDS

    monkeypatch.setenv("TRENDFORGE_PAPER_ALL_STRATEGIES", "true")
    env = setup
    env.command["action"] = "start_all_strategies_paper"
    env.run()
    assert len(env.starts) == 1
    assert set(env.starts[0][1]["strategy_ids"]) == ALL_IDS
    assert env.receipt()["phase"] == "all_strategies_started"
    assert env.receipt()["target_strategy_count"] == 6
    env.run()
    assert len(env.starts) == 1
