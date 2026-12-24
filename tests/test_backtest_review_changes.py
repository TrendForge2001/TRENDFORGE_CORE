"""Shared funding and reproducible evidence for the reviewed backtest failures."""

import base64
import io

import pandas as pd
import pytest
from openpyxl import load_workbook

from backtest.disk_indicator_rows import DiskIndicatorRows
from backtest.netvol_pivot_engine import NetVolumePivotBacktestEngine
from backtest.portfolio_engine import SharedPortfolioEngine
from scanner.netvol_ema_rsi_pivot import STRATEGY_ID
from services.research_batches import ResearchBatchManager
from services.research_report import build_report
from services.workbench_export import consolidated_workbook
from tests.test_compact_backtesting import partial_result
from tests.test_research_batches import technical  # noqa: F401


def signal_frame():
    days = pd.bdate_range("2026-12-01", periods=4)
    frame = pd.DataFrame(
        {
            "open": [108, 109, 112, 113],
            "high": [110, 114, 114, 114],
            "low": [105, 108, 111, 111],
            "close": [109, 112, 113, 113],
            "volume": 160,
        },
        index=days,
    )
    native = dict(
        close=112,
        low=108,
        EMA_20=108,
        EMA_50=105,
        RSI_WILDER_14=60,
        RSI_SMA_5=57,
        VOL_SMA_20_PREV=100,
        NET_VOLUME=160,
        NET_VOLUME_SUM_5=210,
        FIB_MONTH_S1=110,
        FIB_MONTH_S2=105,
        FIB_MONTH_S3=100,
        FIB_MONTH_P=115,
        FIB_MONTH_R1=130,
        FIB_MONTH_R2=140,
        FIB_MONTH_R3=155,
    )
    for key, value in native.items():
        frame.loc[days[1], "signal_" + key] = value
    frame.loc[days[1], "prior_signal_close"] = 107
    frame.loc[days[1], "prior_signal_rsi"] = 58
    return frame


def simulate(frames, **kwargs):
    return NetVolumePivotBacktestEngine().run(
        frames,
        strategy_id=STRATEGY_ID,
        mode="swing",
        interval="1d",
        allocation_per_trade=50000,
        max_positions=2,
        **kwargs,
    )


def test_fixed_budget_whole_shares_and_global_two_position_limit():
    result = simulate({key: signal_frame() for key in ("ONE", "TWO", "THREE")})
    assert len(result["trades"]) == 2
    for trade in result["trades"]:
        spent = trade["quantity"] * trade["entry_price"] + trade["entry_cost"]
        assert 49500 < spent <= 50000
        assert spent + trade["entry_price"] * 1.0012 > 50000
        # Fixed-notional sizing deliberately does not retain the old ₹500 risk cap.
        assert trade["planned_initial_risk"] > 500
        assert trade["initial_stoploss"] == pytest.approx(104.95)
    assert result["rejection_counts"] == {"max_positions_reached": 1}
    assert result["metrics"]["max_observed_positions"] == 2
    assert result["metrics"]["minimum_cash"] >= 0


def test_single_candidate_does_not_receive_whole_account():
    trade = simulate({"ONE": signal_frame()})["trades"][0]
    assert trade["quantity"] * trade["entry_price"] + trade["entry_cost"] <= 50000


def test_underfunded_account_rejects_instead_of_shrinking_trade():
    result = simulate({"ONE": signal_frame()}, initial_capital=49999)
    assert not result["trades"]
    assert result["rejection_counts"] == {
        "insufficient_capital_for_fixed_allocation": 1
    }


def test_disk_replay_preserves_fills_and_equity(tmp_path):
    frames = SharedPortfolioEngine.align({"ONE": signal_frame(), "TWO": signal_frame()})
    disk = DiskIndicatorRows(tmp_path)
    for symbol, frame in frames.items():
        disk.stage(symbol, frame)
    compact = {
        s: f[["open", "high", "low", "close", "volume"]] for s, f in frames.items()
    }
    memory, replay = simulate(frames), simulate(compact, disk_rows=disk)
    assert replay["trades"] == memory["trades"]
    assert replay["equity_curve"] == memory["equity_curve"]


@pytest.mark.parametrize(
    ("strategy_id", "horizon"),
    [
        (STRATEGY_ID, "short_term"),
        ("tf_netvol_long_term", "long_term"),
        ("tf_adx_trend_pullback", "short_term"),
        ("tf_macd_momentum_turn", "short_term"),
        ("tf_donchian_breakout", "short_term"),
        ("tf_pivot_reversal", "short_term"),
    ],
)
def test_full_universe_is_one_funded_account(
    technical,  # noqa: F811
    monkeypatch,
    strategy_id,
    horizon,
):
    monkeypatch.setenv("RENDER", "true")
    manager = ResearchBatchManager(technical, isolated=False, import_history=False)
    monkeypatch.setattr(manager, "_run", lambda *args: None)
    try:
        symbols = [f"STOCK{i}" for i in range(751)]
        batch = manager.submit(
            "backtest",
            dict(
                symbols=symbols,
                strategy_id=strategy_id,
                horizon=horizon,
                stock_list="NIFTY TOTAL MARKET",
                period="2y",
            ),
        )
        request = manager.repository.get(batch["batch_id"])["request"]
        assert request["symbols"] == symbols
        assert request["account_scope"] == "one_shared_account"
        assert request["settings"]["streamed_shared_account"] is True
        assert "partitions" not in request
        assert request["max_candle_rows"] == 1500000
    finally:
        manager.close(wait=True)


def test_report_and_consolidated_export_preserve_diagnostics_and_capital():
    result = {**partial_result(), "run_id": "review", "strategy_id": STRATEGY_ID}
    result["trades"][0].update(
        indicators={"NET_VOLUME": 160},
        technical_evidence={"net_volume": True},
        initial_stoploss=95,
        initial_stop_derivation="S2",
        target=120,
    )
    result["rejection_counts"] = {"cash_budget_exceeded": 120}
    result["rejection_samples"] = [
        {"symbol": "OTHER", "reason": "cash_budget_exceeded"}
    ]
    result["history_alignment"] = {
        "excluded_symbols": [{"symbol": "MISSING", "reason": "missing_bars"}]
    }
    report = build_report(result, kind="backtest")
    assert report["rows"][0]["signal_indicators"] == {"NET_VOLUME": 160}
    assert report["rows"][0]["final_target"] == 120
    assert report["equity_curve"][0]["cash"] == 100148
    individual = load_workbook(
        io.BytesIO(base64.b64decode(report["xlsx_base64"])), read_only=True
    )
    assert {
        "Daily Equity",
        "Rejection Counts",
        "Rejected Entry Samples",
        "Excluded Symbols",
    } <= set(individual.sheetnames)
    accounts = [{"batch_id": key, "report": report} for key in ("ONE", "TWO")]
    workbook = load_workbook(
        io.BytesIO(
            consolidated_workbook({"batch_id": "parent", "report": report}, accounts)
        ),
        read_only=True,
    )
    summary = list(workbook["Capital Summary"].values)[1]
    assert summary[:4] == (2, "independent_accounts", 200000, 296)
    assert summary[4] == pytest.approx(0.148)
    equity = list(workbook["Daily Equity"].values)
    assert len(equity) == 3 and equity[1][0] == "ONE" and equity[2][0] == "TWO"


def test_multiple_strategies_share_stocks_not_capital(technical, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RENDER", "true")
    manager = ResearchBatchManager(technical, isolated=False, import_history=False)
    monkeypatch.setattr(manager, "_run", lambda *args: None)
    try:
        ids = ["tf_adx_trend_pullback", "tf_macd_momentum_turn", "tf_donchian_breakout"]
        symbols = [f"STOCK{i}" for i in range(751)]
        batch = manager.submit(
            "backtest",
            dict(
                symbols=symbols,
                strategy_id=ids[0],
                strategy_ids=ids,
                horizon="short_term",
                stock_list="NIFTY TOTAL MARKET",
                period="2y",
            ),
        )
        request = manager.repository.get(batch["batch_id"])["request"]
        assert request["account_scope"] == "independent_strategy_accounts"
        assert len(request["partitions"]) == len(ids)
        assert all(p["symbols"] == symbols for p in request["partitions"])
        assert all(
            p["settings"]["streamed_shared_account"] for p in request["partitions"]
        )
    finally:
        manager.close(wait=True)
