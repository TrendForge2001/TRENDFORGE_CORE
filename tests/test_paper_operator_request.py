"""One-use paper operator command, with no broker calls or external data."""

import asyncio
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from core.database import initialize_database
from database.repositories.strategy_runtime_state_repository import (
    StrategyRuntimeStateRepository,
)
from scanner.strategy_registry import REGISTRY_VERSION
from services.paper_operator_request import (
    BASE_CHECKS,
    ENV,
    run_paper_operator_request,
    start_paper_operator_request,
)
from tests.test_saved_strategy_automation import build

NOW = datetime(2026, 11, 17, 4, 0, tzinfo=UTC)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("TRENDFORGE_CLOUD_READ_ONLY", "false")
    monkeypatch.setenv("TRENDFORGE_CLOUD_PAPER_EXECUTION", "true")
    path = str(tmp_path / "state.db")
    initialize_database(path)
    repo = StrategyRuntimeStateRepository(db_path=path)
    auto = {
        "universe": "NIFTY 100",
        "target_symbols": ["RELIANCE"],
        "target_strategy_ids": ["tf_ema9_26_bullish_pivot"],
        "assume_short_borrow": False,
        "control_generation": 0,
        "enabled": False,
        "paper_only": True,
        "broker_orders_allowed": False,
        "account_policy": {"capital": 250000},
    }
    env = SimpleNamespace(
        repository=repo,
        CONFIG_KEY="paper.automation.config.v1",
        auto=auto,
        requests=[],
        starts=[],
        sleeps=[],
        validation={},
        now=NOW,
        checks={
            **dict.fromkeys(BASE_CHECKS, True),
            "storage_verified": True,
            "paper_only": True,
            "kill_switch_off": True,
            "recent_worker_heartbeat": True,
            "entry_window_open": True,
            "fresh_market_quote": True,
            "automation_worker_running": True,
            "current_scope_validation_complete": True,
            "validated_strategy_pair_available": True,
        },
    )
    env.command = {
        "id": "a" * 32,
        "action": "validate_then_start",
        "registry_version": REGISTRY_VERSION,
        "authorized_at": (NOW - timedelta(minutes=1)).isoformat(),
        "expires_at": (NOW + timedelta(hours=1)).isoformat(),
        "confirm_render_executor": True,
    }
    env.status = lambda: deepcopy(env.auto)

    def configure(enabled, **kwargs):
        assert kwargs["expected_control_generation"] == env.auto["control_generation"]
        assert kwargs["confirm_render_executor"] is True
        env.starts.append((enabled, kwargs))
        env.auto.update(
            enabled=enabled, control_generation=env.auto["control_generation"] + 1
        )

    def validate(request):
        env.requests.append(deepcopy(request))
        env.validation = {
            "status": "completed",
            "request": request,
            "run_id": "test-run",
            "registry_version": REGISTRY_VERSION,
        }
        return deepcopy(env.validation)

    async def sleep(seconds):
        env.sleeps.append(seconds)
        env.now += timedelta(seconds=seconds)

    def readiness():
        return {
            "checks": deepcopy(env.checks),
            "eligible_strategy_pairs": 2,
            "automation_enabled": env.auto["enabled"],
            "failed_checks": [key for key, passed in env.checks.items() if not passed],
        }

    env.configure, env.validate, env.sleep, env.readiness = (
        configure,
        validate,
        sleep,
        readiness,
    )
    env.run = lambda: asyncio.run(
        run_paper_operator_request(
            json.dumps(env.command),
            automation_getter=lambda: env,
            validation_getter=lambda: deepcopy(env.validation),
            validation_starter=env.validate,
            readiness=env.readiness,
            sleep=env.sleep,
            clock=lambda: env.now,
        )
    )
    env.receipt = lambda: (
        repo.load_state("paper.operator:" + env.command["id"]) or {}
    ).get("payload", {})
    yield env
    repo.close()


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert start_paper_operator_request() is None


def test_saved_research_restart_refreshes_evidence_preserves_scope_and_arms_waiting(
    setup, monkeypatch
):
    env = setup
    env.command["action"] = "validate_then_start_research_saved"
    env.bridge = SimpleNamespace(paper_auto_entry=object())
    env.checks.update(
        no_entry_blockers=False, entry_window_open=False, fresh_market_quote=False
    )

    def policy(auto, snapshot, **kwargs):
        if snapshot.get("status") != "completed":
            raise ValueError("Stale evidence")
        assert kwargs["strategy_ids"] == env.auto["target_strategy_ids"]
        return {
            "strategy_pairs": [["tf_ema9_26_bullish_pivot", "swing"]],
            "policy_id": "current",
        }

    monkeypatch.setattr("services.paper_research_policy.create", policy)
    configure = env.configure

    def start(enabled, **kwargs):
        configure(enabled, **kwargs)
        env.auto.update(
            admission_mode="research",
            research_policy_current=True,
            research_policy={"strategy_pairs": [["tf_ema9_26_bullish_pivot", "swing"]]},
        )

    env.configure = start
    env.run()
    assert len(env.requests) == len(env.starts) == 1
    assert env.starts[0][1]["symbols"] == ["RELIANCE"]
    assert env.starts[0][1]["strategy_ids"] == ["tf_ema9_26_bullish_pivot"]
    assert env.receipt()["phase"] == "started_research"


def test_saved_research_restart_never_arms_with_kill_switch(setup):
    env = setup
    env.command["action"] = "validate_then_start_research_saved"
    env.checks["kill_switch_off"] = False
    env.run()
    assert not env.starts and not env.requests
    assert env.receipt()["phase"] == "blocked"


def review_result():
    return {
        "status": "completed",
        "registry_version": REGISTRY_VERSION,
        "output_exists": True,
        "master_symbol_count": 501,
        "error_count": 0,
        "strategy_universe_metrics": [
            {
                "universe": "NIFTY 100",
                "mode": "intraday",
                "strategy_id": "tf_intraday_ema9_20_momentum",
                "net_pnl": 125.0,
                "transaction_costs": 25.0,
                "slippage_impact_estimate": 10.0,
                "registry_paper_eligible": True,
                "validation_gate": {
                    "status": "FAIL",
                    "checks": {"profit_factor": False},
                },
                "private_error": "private-provider-account-value",
                "trades": [{"symbol": "PRIVATE", "account": "private-account"}],
            }
        ],
    }


def test_retry_failed_command_preserves_request_and_never_arms_paper(setup):
    env = setup
    env.command["action"] = "retry_failed_validation"
    original = dict(
        universes=["NIFTY 100"],
        modes=["swing", "positional"],
        source="all",
        strategy_ids=None,
        limit=None,
        capital=250000,
        chunk_size=5,
    )
    env.validation = dict(
        status="completed",
        request=original,
        registry_version=REGISTRY_VERSION,
        checkpointed=True,
        error_count=1,
    )
    env.checks.update(entry_window_open=False, fresh_market_quote=False)
    env.run()
    assert env.requests == [{**original, "retry_failed": True}]
    assert not env.starts and not env.sleeps and not env.auto["enabled"]
    assert env.receipt()["phase"] == "retry_requested"


def test_read_only_review_never_starts_validation_or_paper_and_is_one_use(
    setup, caplog
):
    env = setup
    env.command["action"] = "review_validation"
    env.validation = review_result()
    env.checks.update(entry_window_open=False, fresh_market_quote=False)
    env.run()
    assert not env.requests and not env.starts and not env.sleeps
    receipt = env.receipt()
    assert receipt["phase"] == "reviewed"
    assert receipt["review"]["failed"] == 1
    assert receipt["automation_enabled"] is False
    assert "validation_review_strategy" in caplog.text
    assert '"gross_pnl_before_transaction_costs": 150.0' in caplog.text
    assert "private-provider-account-value" not in caplog.text
    assert "private-account" not in caplog.text
    env.run()
    assert caplog.text.count("validation_review_strategy") == 1


def test_trade_diagnostic_review_uses_saved_scope_without_starting_anything(
    setup, caplog, monkeypatch
):
    from services import validation_trade_diagnostics

    env = setup
    env.command["action"] = "review_validation"
    env.validation = review_result()
    calls = []

    def diagnostics(snapshot, universe):
        calls.append((snapshot, universe))
        return {
            "status": "available",
            "rows": [{"strategy_id": "tf_intraday_ema9_20_momentum", "net_pnl": -10}],
        }

    monkeypatch.setattr(validation_trade_diagnostics, "trade_diagnostics", diagnostics)
    env.run()
    assert calls == [(env.validation, "NIFTY 100")]
    assert "validation_trade_diagnostics" in caplog.text
    assert env.receipt()["review"]["trade_diagnostics_status"] == "available"
    assert not env.requests and not env.starts and not env.auto["enabled"]


@pytest.mark.parametrize(
    "change",
    [
        {"status": "running"},
        {"registry_version": "old"},
        {"output_exists": False},
    ],
)
def test_review_rejects_missing_or_stale_results_without_actions(setup, caplog, change):
    env = setup
    env.command["action"] = "review_validation"
    env.validation = {**review_result(), **change}
    env.run()
    assert env.receipt()["phase"] == "failed"
    assert "validation_review_strategy" not in caplog.text
    assert not env.requests and not env.starts


def test_review_numbers_privacy_scope_and_duplicate_protection():
    from services.validation_review import validation_review

    data = review_result()
    rows = data["strategy_universe_metrics"]
    rows[0]["net_pnl"] = float("nan")
    rows[0]["profit_factor"] = float("inf")
    rows.extend(
        [
            {**rows[0], "universe": "NIFTY 500", "net_pnl": 999999},
            {**rows[0], "strategy_id": "private-unknown-id"},
        ]
    )
    result = validation_review(data, "NIFTY 100")
    assert len(result["rows"]) == 1
    assert result["rows"][0]["net_pnl"] is None
    assert result["rows"][0]["profit_factor"] is None
    assert result["rows"][0]["gross_pnl_before_transaction_costs"] is None
    assert result["rows"][0]["failed_checks"] == ["profit_factor"]
    assert "private" not in json.dumps(result)
    rows.append(deepcopy(rows[0]))
    with pytest.raises(ValueError, match="Duplicate"):
        validation_review(data, "NIFTY 100")


def test_full_validation_then_start_preserves_scope_and_capital_once(setup):
    env = setup
    env.run()
    assert env.requests == [
        {
            "universes": ["NIFTY 100"],
            "modes": ["positional", "swing"],
            "source": "all",
            "limit": None,
            "strategy_ids": None,
            "capital": 250000,
            "chunk_size": 5,
            "force_refresh_universes": False,
        }
    ]
    assert len(env.starts) == 1
    assert env.starts[0][1]["symbols"] == ["RELIANCE"]
    assert env.starts[0][1]["strategy_ids"] == env.auto["target_strategy_ids"]
    assert env.receipt()["phase"] == "started"
    env.auto.update(enabled=False, control_generation=0)  # a fresh process
    env.run()
    assert len(env.starts) == 1
    assert env.auto["enabled"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"confirm_render_executor": False},
        {"registry_version": "old"},
        {"expires_at": NOW.isoformat()},
        {"extra": "not accepted"},
        {"authorized_at": "2026-11-17T04:00:00"},
    ],
)
def test_invalid_authorization_never_runs(setup, change):
    env = setup
    env.command.update(change)
    env.run()
    assert not env.requests and not env.starts and not env.receipt()


def test_pc_or_read_only_execution_never_runs(setup, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_CLOUD_READ_ONLY", "true")
    setup.run()
    assert not setup.requests and not setup.starts


@pytest.mark.parametrize(
    "check",
    [
        "paper_only",
        "storage_verified",
        "kill_switch_off",
        "no_entry_blockers",
        "monitors_without_error",
    ],
)
def test_critical_failure_never_starts(setup, check):
    setup.checks[check] = False
    setup.run()
    assert not setup.requests and not setup.starts


def test_no_eligible_pair_leaves_off(setup):
    setup.checks["validated_strategy_pair_available"] = False
    setup.run()
    assert setup.requests and not setup.starts
    assert setup.receipt()["phase"] == "validation_rejected"


def test_waits_for_market_and_fresh_quote_before_start(setup):
    env = setup
    env.checks.update(entry_window_open=False, fresh_market_quote=False)
    original = env.sleep

    async def opening(seconds):
        if env.receipt().get("phase") == "awaiting_ready":
            assert not env.auto["enabled"]
            env.checks.update(entry_window_open=True, fresh_market_quote=True)
        await original(seconds)

    env.sleep = opening
    env.run()
    assert env.receipt()["phase"] == "started"


def test_expiry_while_waiting_cannot_start_later(setup):
    setup.checks["entry_window_open"] = False
    setup.command["expires_at"] = (NOW + timedelta(seconds=65)).isoformat()
    setup.run()
    assert setup.receipt()["phase"] == "expired"
    assert not setup.starts


def test_stop_during_validation_supersedes_pending_start(setup):
    env = setup
    original = env.sleep

    async def stop(seconds):
        env.auto["control_generation"] += 1
        await original(seconds)

    env.sleep = stop
    env.run()
    assert env.receipt()["phase"] == "superseded" and not env.starts


def test_newer_manual_stop_before_deploy_cancels_command(setup):
    env = setup
    env.repository.save_state(
        env.CONFIG_KEY, "paper_automation_config", {"updated_at": NOW.isoformat()}
    )
    env.run()
    assert not env.starts and not env.requests


def test_capital_change_cancels_pending_start(setup):
    env = setup
    original = env.sleep

    async def changed(seconds):
        env.auto["account_policy"]["capital"] = 999000
        await original(seconds)

    env.sleep = changed
    env.run()
    assert env.receipt()["phase"] == "superseded" and not env.starts


def test_limited_validation_is_replaced_by_full_validation(setup):
    env = setup
    env.validate(
        {"universes": ["NIFTY 100"], "modes": ["swing"], "source": "all", "limit": 25}
    )
    env.requests.clear()
    env.run()
    assert len(env.requests) == 1 and env.requests[0]["limit"] is None
    assert env.receipt()["phase"] == "started"


def test_failed_validation_never_starts_and_does_not_log_provider_details(
    setup, caplog
):
    env = setup

    def failed(request):
        env.validation = {"status": "failed", "error": "private-account-secret"}
        return env.validation

    env.validate = failed
    env.run()
    assert env.receipt()["phase"] == "validation_failed"
    assert not env.starts and "private-account-secret" not in caplog.text


def test_cancellation_during_validation_cannot_enable_later(setup):
    env = setup

    async def cancel(seconds):
        raise asyncio.CancelledError

    env.sleep = cancel
    with pytest.raises(asyncio.CancelledError):
        env.run()
    assert env.receipt()["phase"] == "interrupted"
    env.run()
    assert not env.starts


def test_durable_claim_is_atomic_across_connections(setup):
    env = setup
    second = StrategyRuntimeStateRepository(db_path=env.repository.db.db_path)
    try:
        assert env.repository.claim_state(
            "command:test", "operator", {"phase": "claimed"}
        )
        assert not second.claim_state(
            "command:test", "operator", {"phase": "overwrite"}
        )
        assert second.load_state("command:test")["payload"]["phase"] == "claimed"
    finally:
        second.close()


def test_real_automation_start_cas_rejects_stop_during_pending_validation(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    env = build()
    generation = env.service.status()["control_generation"]
    env.service.configure(False)
    with pytest.raises(ValueError, match="superseded"):
        env.service.configure(True, expected_control_generation=generation)
    assert not env.service.status()["enabled"] and not env.scans


def test_missing_readiness_checks_fail_closed(setup):
    del setup.checks["quote_exit_monitor_running"]
    setup.run()
    assert not setup.starts and not setup.requests
    assert setup.receipt()["phase"] == "blocked"


def test_receipt_storage_error_cannot_start(setup, monkeypatch):
    def failed(*args, **kwargs):
        raise OSError("private-storage-location")

    monkeypatch.setattr(setup.repository, "claim_state", failed)
    setup.run()
    assert not setup.starts and not setup.requests


def test_running_validation_is_awaited_without_start(setup):
    env = setup

    def running(request):
        env.validation = {
            "status": "running",
            "request": request,
            "run_id": "running-test",
            "progress": {
                "processed_symbol_modes": 1,
                "total_symbol_modes": 9,
                "mode": "intraday",
                "symbol": "private-stock",
            },
        }
        return env.validation

    env.validate = running
    env.command["expires_at"] = (NOW + timedelta(seconds=65)).isoformat()
    env.run()
    assert not env.starts and env.receipt()["phase"] == "expired"
    assert env.receipt()["progress_pct"] == 11.11
    assert env.receipt()["validation_mode"] == "intraday"
    assert "private-stock" not in json.dumps(env.receipt())


def test_stop_at_final_configure_boundary_is_not_overridden(setup):
    env = setup

    def stop_then_configure(enabled, **kwargs):
        env.auto["control_generation"] += 1
        raise ValueError("A newer paper control command superseded this start")

    env.configure = stop_then_configure
    env.run()
    assert not env.auto["enabled"] and not env.starts


def test_on_is_verified_after_start_before_confirming(setup):
    env = setup
    original = env.readiness

    def stopped_after_start():
        result = original()
        if env.starts:
            env.auto.update(enabled=False, control_generation=2)
            result["automation_enabled"] = False
        return result

    env.readiness = stopped_after_start
    env.run()
    assert env.receipt()["phase"] == "start_needs_attention"
    assert len(env.starts) == 1 and not env.auto["enabled"]


def test_selected_positional_start_uses_four_profiles_without_research(
    setup, monkeypatch
):
    from scanner.positional_paper import IDS

    monkeypatch.setenv("TRENDFORGE_POSITIONAL_PAPER_ENABLED", "true")
    env = setup
    env.command["action"] = "start_positional_paper"
    env.run()
    assert env.receipt()["phase"] == "positional_strategies_started"
    assert env.receipt()["target_strategy_count"] == 4
    assert set(env.starts[0][1]["strategy_ids"]) == IDS
    assert env.requests == []
    env.run()
    assert len(env.starts) == 1
