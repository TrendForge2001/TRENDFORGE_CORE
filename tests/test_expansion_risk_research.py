"""Risk budget, conditional stop execution, and frozen paper plan regressions."""

import secrets

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.research_reports_router import research_reports_router
from backtest.expansion_engine import ExpansionBacktestEngine
from backtest.expansion_risk_profile import plan
from core.admin_contract import ADMIN_API_KEY_HEADER
from scanner import expansion_setups as native


def breakout(key, *, gap=100):
    row = dict(
        open=100,
        high=101,
        low=99,
        close=100,
        volume=200,
        MACD=2,
        MACD_SIGNAL=1,
        VOL_SMA_20_PREV=100,
        PRIOR_LOW_20=94,
        PRIOR_HIGH_20=99,
        ADX=25,
        RSI_WILDER_14=60,
        ATR=5,
    )
    return pd.DataFrame(
        [
            {**row, "MACD": 0, "close": 98, "low": 97},
            row,
            {**row, "open": gap, "high": max(101, gap), "low": min(99, gap)},
            row,
        ],
        index=pd.bdate_range("2026-11-02", periods=4),
    )


def run(frames, key, **kwargs):
    return ExpansionBacktestEngine().run(
        frames, strategy_id=key, mode="swing", interval="1d", **kwargs
    )


@pytest.mark.parametrize("key", [native.DONCHIAN, native.MACD])
def test_five_risk_sized_positions_include_friction_and_preserve_cash(key):
    result = run(
        {f"STOCK{i}": breakout(key) for i in range(6)}, key, cost_bps=12, slippage_bps=5
    )
    assert result["metrics"]["max_observed_positions"] == 5
    assert result["rejection_counts"]["max_positions_reached"] >= 1
    assert result["metrics"]["minimum_cash"] >= 0
    assert len(result["trades"]) == 5
    for trade in result["trades"]:
        assert trade["planned_initial_risk"] <= 1000
        assert trade["entry_price"] * trade["quantity"] <= 20000
        assert trade["allocation_per_trade"] is None
        assert (trade["entry_price"] - trade["initial_stoploss"]) / trade[
            "entry_price"
        ] <= 0.07


@pytest.mark.parametrize("key", [native.DONCHIAN, native.MACD])
@pytest.mark.parametrize(
    "prior_low,allowed", [(80, False), (92, False), (93, True), (94, True)]
)
def test_natural_stop_is_rejected_not_clamped(key, prior_low, allowed):
    row = {"ATR": 1, "PRIOR_LOW_20": prior_low, "PRIOR_HIGH_20": 99}
    result = plan(row, key, 100, 0.05)
    assert bool(result) is allowed
    if allowed:
        assert result["stoploss"] == prior_low
        assert result["partial_target"] == pytest.approx(100 + 1.25 * (100 - prior_low))
        assert result["post_partial_stop"] == pytest.approx(100.3)
    assert native.plan(row, key, 100, 0.05)["stoploss"] == prior_low


def pivot(*, signal_low=97, opening=100):
    row = dict(
        open=99,
        high=101,
        low=signal_low,
        close=100,
        volume=200,
        RSI_WILDER_14=44,
        HAMMER=True,
        BULLISH_ENGULFING=False,
        FIB_MONTH_S1=99.5,
        FIB_MONTH_P=110,
        FIB_MONTH_R1=120,
    )
    return pd.DataFrame(
        [
            {**row, "RSI_WILDER_14": 40},
            row,
            {**row, "open": opening, "low": 90, "close": 101},
            {**row, "open": 101, "high": 102, "low": 95, "close": 96},
            {**row, "open": 92, "high": 94, "low": 91, "close": 93},
        ],
        index=pd.bdate_range("2026-11-02", periods=5),
    )


def test_pivot_resting_stop_executes_on_entry_bar():
    result = run({"TEST": pivot()}, native.PIVOT, cost_bps=0, slippage_bps=0)
    (trade,) = result["trades"]
    assert trade["exit_reason"] == "STOPLOSS"
    assert trade["exit_price"] == 97
    assert trade["stop_is_resting_order"]
    assert trade["planned_initial_risk"] <= 1000
    assert trade["allocation_per_trade"] is None


@pytest.mark.parametrize("low,opening", [(99, 100), (97, 98)])
def test_pivot_micro_stop_rejected_at_signal_and_actual_fill(low, opening):
    result = run(
        {"TEST": pivot(signal_low=low, opening=opening)},
        native.PIVOT,
        cost_bps=0,
        slippage_bps=0,
    )
    assert not result["trades"]


def test_pivot_floor_boundary():
    row = dict(low=98, FIB_MONTH_P=110, FIB_MONTH_R1=120)
    assert plan(row, native.PIVOT, 100, 0.05)
    assert not plan({**row, "low": 98.05}, native.PIVOT, 100, 0.05)


def test_research_api_five_slots_only_for_risk_sized_strategies(monkeypatch):
    token = secrets.token_hex(32)
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", token)
    saved = []

    class Manager:
        def submit(self, kind, payload):
            saved.append(payload)
            return dict(
                batch_id="test",
                kind=kind,
                status="queued",
                created_at="now",
                request=payload,
            )

    app = FastAPI()
    app.include_router(
        research_reports_router(app, lambda: None, manager_factory=lambda _: Manager())
    )
    payload = dict(
        symbols=["SBIN"],
        strategy_id=native.MACD,
        horizon="short_term",
        stock_list="NIFTY TOTAL MARKET",
        risk_fraction=0.01,
        max_positions=5,
        move_stop_after_partial=True,
    )
    with TestClient(app) as client:
        response = client.post(
            "/reports/backtest", json=payload, headers={ADMIN_API_KEY_HEADER: token}
        )
        assert response.status_code == 202, response.text
        assert saved[-1]["risk_fraction"] == 0.01
        response = client.post(
            "/reports/backtest",
            json={**payload, "strategy_id": native.ADX},
            headers={ADMIN_API_KEY_HEADER: token},
        )
        assert response.status_code == 422


def test_full_universe_probe_only_allows_requested_research(monkeypatch):
    from services.research_connection_probe import probe_payload

    monkeypatch.setenv(
        "TRENDFORGE_RESEARCH_PROBE_STRATEGY_IDS", f"{native.DONCHIAN},{native.MACD}"
    )
    monkeypatch.setenv("TRENDFORGE_RESEARCH_PROBE_STOCK_LIST", "NIFTY TOTAL MARKET")
    monkeypatch.setattr(
        "providers.nse_broad_market_constituents.NSEBroadMarketConstituentProvider.load",
        lambda self, name: {"members": [{"symbol": f"STOCK{i}"} for i in range(751)]},
    )
    payload = probe_payload()
    assert len(payload["symbols"]) == 751
    assert payload["strategy_ids"] == [native.DONCHIAN, native.MACD]
    assert payload["max_positions"] == 5
    assert payload["risk_fraction"] == 0.01
    monkeypatch.setenv("TRENDFORGE_RESEARCH_PROBE_STRATEGY_IDS", "tf_netvol_long_term")
    with pytest.raises(ValueError, match="Only"):
        probe_payload()


def test_disk_replay_preserves_risk_sizing_and_execution(tmp_path):
    from backtest.disk_indicator_rows import DiskIndicatorRows
    from backtest.portfolio_engine import SharedPortfolioEngine

    frames = SharedPortfolioEngine.align({"TEST": breakout(native.DONCHIAN)})
    disk = DiskIndicatorRows(tmp_path)
    disk.stage("TEST", frames["TEST"])
    expected = run(frames, native.DONCHIAN, cost_bps=12, slippage_bps=5)
    compact = {
        name: frame[["open", "high", "low", "close", "volume"]]
        for name, frame in frames.items()
    }
    observed = run(
        compact, native.DONCHIAN, cost_bps=12, slippage_bps=5, disk_rows=disk
    )
    assert observed["trades"] == expected["trades"]
    assert observed["metrics"] == expected["metrics"]


@pytest.mark.parametrize("streamed", [False, True])
def test_service_exports_actual_risk_sized_fills_with_atr_and_five_slot_policy(
    tmp_path, monkeypatch, streamed
):
    import numpy as np

    from core.database import initialize_database
    from database.repositories.backtest_results import BacktestResultsRepository
    from services.portfolio_backtest_service import PortfolioBacktestService
    from services.technical_trading_service import TechnicalTradingService

    now = pd.Timestamp("2026-12-09 17:00", tz="Asia/Kolkata")
    dates = pd.bdate_range("2025-06-01", "2026-12-09", tz=now.tz)
    values = np.linspace(100, 150, len(dates))
    values[-3:] += 3
    bars = pd.DataFrame(
        dict(
            open=values, close=values, high=values + 0.5, low=values - 0.5, volume=1000
        ),
        index=dates,
    )

    class Market:
        def batch_candles_with_errors(self, symbols, **kwargs):
            return {symbol: bars for symbol in symbols}, {}

    if streamed:
        monkeypatch.setenv("TRENDFORGE_RESEARCH_SCRATCH_DIR", str(tmp_path))
    else:
        monkeypatch.delenv("TRENDFORGE_RESEARCH_SCRATCH_DIR", raising=False)
    path = str(tmp_path / "risk.sqlite")
    initialize_database(path)
    repository = BacktestResultsRepository(db_path=path)
    try:
        service = TechnicalTradingService(market_data=Market(), repository=repository)
        result = PortfolioBacktestService(service).run(
            symbols=["SBIN"],
            mode="swing",
            strategy_id=native.DONCHIAN,
            report_horizon="short_term",
            now=now,
            risk_fraction=0.01,
            max_positions=5,
        )
        assert result["metrics"]["total_trades"] >= 1
        assert result["report"]["xlsx_base64"]
        assert result["report"]["parameters"]["max_positions"] == 5
        from services.execution_report import validate_result

        original_version = result["parameters"]["strategy_version"]
        result["parameters"]["strategy_version"] = "scanner-expansion-risk-research-v3"
        validate_result(result, historical=True)
        result["parameters"]["strategy_version"] = original_version
        for trade in result["trades"]:
            assert trade["indicators"]["ATR"] > 0
            assert trade["entry_price"] * trade["quantity"] <= 20000
            assert trade["planned_initial_risk"] <= 1000
    finally:
        repository.close()


def test_partial_fill_then_buffered_resting_stop():
    bars = breakout(native.MACD)
    bars = bars.iloc[:3].copy()
    for date, values in [
        ("2026-11-05", dict(open=102, high=108, low=101, close=107)),
        ("2026-11-06", dict(open=101, high=102, low=100, close=101)),
    ]:
        bars.loc[pd.Timestamp(date)] = {**bars.iloc[-1].to_dict(), **values}
    result = run({"TEST": bars}, native.MACD, cost_bps=0, slippage_bps=0)
    (trade,) = result["trades"]
    assert [leg["exit_reason"] for leg in trade["exit_legs"]] == [
        "R125_PARTIAL_PROFIT",
        "STOPLOSS",
    ]
    assert trade["exit_legs"][0]["quantity"] == trade["quantity"] // 2
    assert trade["exit_legs"][0]["exit_price"] == 107.5
    assert trade["exit_legs"][1]["exit_price"] == pytest.approx(100.3)
    assert trade["stop_reference_history"][0]["reference"] == pytest.approx(100.3)


def test_gap_cannot_turn_wide_natural_stop_into_a_clamped_trade():
    bars = breakout(native.MACD, gap=104)
    assert not run({"TEST": bars}, native.MACD, cost_bps=0, slippage_bps=0)["trades"]


def test_resting_pivot_gap_exit_uses_observed_open_not_guaranteed_risk():
    bars = pivot()
    bars.iloc[2, bars.columns.get_loc("low")] = 98
    bars.iloc[3] = dict(bars.iloc[3], open=92, high=96, low=91, close=93)
    result = run({"TEST": bars}, native.PIVOT, cost_bps=0, slippage_bps=0)
    (trade,) = result["trades"]
    assert trade["exit_price"] == 92
    assert trade["planned_initial_risk"] <= 1000
    assert trade["net_pnl"] < -1000


def test_partial_lock_covers_modelled_fees_but_does_not_invent_gap_prices():
    for opening, expect_nonnegative in ((101, True), (99, False)):
        bars = breakout(native.MACD).iloc[:3].copy()
        for date, values in [
            ("2026-11-05", dict(open=102, high=108, low=101, close=107)),
            ("2026-11-06", dict(open=opening, high=102, low=98, close=101)),
        ]:
            bars.loc[pd.Timestamp(date)] = {**bars.iloc[-1].to_dict(), **values}
        result = run({"TEST": bars}, native.MACD, cost_bps=12, slippage_bps=5)
        (trade,) = result["trades"]
        assert len(trade["exit_legs"]) == 2
        remainder = trade["exit_legs"][-1]
        assert (remainder["net_pnl"] >= 0) == expect_nonnegative
        assert trade["planned_initial_risk"] <= 1000


def test_stop_precedes_partial_when_daily_touches_are_ambiguous():
    bars = breakout(native.MACD)
    bars.iloc[2, bars.columns.get_loc("high")] = 120
    bars.iloc[2, bars.columns.get_loc("low")] = 90
    result = run({"TEST": bars}, native.MACD, cost_bps=0, slippage_bps=0)
    (trade,) = result["trades"]
    assert len(trade["exit_legs"]) == 1
    assert trade["exit_reason"] == "STOPLOSS"
    assert trade["exit_price"] == 94
