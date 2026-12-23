import pandas as pd
import pytest

from scanner import netvol_ema_rsi_pivot as strategy
from scanner.strategy_horizons import horizon_strategies


def test_scanner_routes_and_yearly_targets():
    for horizon, interval in (("short_term", "1d"), ("long_term", "1wk")):
        assert any(
            choice["strategy_id"]
            == (
                strategy.LONG_STRATEGY_ID
                if horizon == "long_term"
                else strategy.STRATEGY_ID
            )
            and choice["interval"] == interval
            for choice in horizon_strategies(horizon).values()
        )

    row = {
        "close": 112,
        "open": 109,
        "low": 108,
        "volume": 160,
        "EMA_20": 108,
        "EMA_50": 105,
        "RSI_WILDER_14": 60,
        "RSI_SMA_5": 57,
        "VOL_SMA_20_PREV": 100,
        "NET_VOLUME": 160,
        "NET_VOLUME_SUM_5": 210,
        "FIB_MONTH_S1": 110,
        "FIB_MONTH_S2": 105,
        "FIB_MONTH_S3": 100,
        "FIB_MONTH_P": 115,
        "FIB_MONTH_R1": 125,
        "FIB_MONTH_R2": 140,
        "FIB_MONTH_R3": 155,
    }
    frame = pd.DataFrame([{**row, "close": 107, "RSI_WILDER_14": 58}, row])
    plan = strategy.signal(frame, weekly=False, tick=0.05)["entry_plan"]
    assert plan["partial_target"] == 125
    assert plan["target2"] == 140
    assert plan["stoploss"] == pytest.approx(104.95)
    assert plan["sizing_distance"] == pytest.approx(112 - 104.95)
    frame.loc[1, ["FIB_MONTH_R1", "FIB_MONTH_R2", "FIB_MONTH_R3"]] = [111, 111, 140]
    plan = strategy.signal(frame, weekly=True, tick=0.05)["entry_plan"]
    assert plan["target2"] == 140
    assert plan["partial_target"] is None
    assert plan["stoploss"] == pytest.approx(104.95)
    assert not strategy.fill_plan({**plan, "stoploss": 108}, 112, 108, weekly=True)
    assert not strategy.fill_plan(plan, 114, 108, weekly=True)
    assert strategy.fill_plan(plan, 112, 108, weekly=True)[
        "sizing_distance"
    ] == pytest.approx(7.05)
    frame.loc[1, ["close", "low", "NET_VOLUME"]] = [105, 104, -160]
    assert strategy.signal(frame, weekly=True, tick=0.05)["signal"] == "EXIT"
    frame.loc[1, "NET_VOLUME"] = -120
    assert strategy.signal(frame, weekly=True, tick=0.05)["signal"] == "WAIT"


@pytest.mark.parametrize(("mode", "interval"), [("swing", "1d"), ("positional", "1wk")])
def test_backtest_uses_next_observed_open_and_raises_stop_after_half(mode, interval):
    from backtest.netvol_pivot_engine import NetVolumePivotBacktestEngine

    days = pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"])
    frame = pd.DataFrame(
        {
            "open": [108, 109, 112, 126],
            "high": [110, 114, 126, 141],
            "low": [105, 108, 111, 125],
            "close": [109, 112, 125, 140],
            "volume": 160,
        },
        index=days,
    )
    evidence = dict(
        EMA_20=108,
        EMA_50=105,
        RSI_WILDER_14=60,
        RSI_SMA_5=57,
        VOL_SMA_20_PREV=100,
        NET_VOLUME=160,
        NET_VOLUME_SUM_5=210,
        close=112,
        low=108,
        FIB_MONTH_S1=110,
        FIB_MONTH_S2=106,
        FIB_MONTH_S3=100,
        FIB_MONTH_P=115,
        FIB_MONTH_R1=125,
        FIB_MONTH_R2=140,
        FIB_MONTH_R3=155,
    )
    frame.loc[days[1], "prior_signal_close"] = 107
    frame.loc[days[1], "prior_signal_rsi"] = 58
    for key, value in evidence.items():
        frame.loc[days[1], "signal_" + key] = value

    result = NetVolumePivotBacktestEngine().run(
        {"TEST": frame},
        strategy_id=strategy.STRATEGY_ID,
        mode=mode,
        interval=interval,
        cost_bps=0,
        slippage_bps=0,
    )
    trade = result["trades"][0]
    assert trade["entry_at"].startswith("2026-12-07")
    assert trade["entry_price"] == 112
    assert [leg["exit_price"] for leg in trade["exit_legs"]] == pytest.approx(
        [125, 112 * 1.003]
    )
    assert trade["exit_legs"][0]["quantity"] == trade["quantity"] // 2
    assert trade["planned_initial_risk"] <= 500


def test_completed_week_is_projected_onto_last_observed_day_only():
    from backtest.netvol_pivot_engine import prepare_execution

    dates = pd.bdate_range("2024-01-01", "2026-12-09")
    frame = pd.DataFrame(
        {"open": 100, "high": 103, "low": 99, "close": 102, "volume": 100},
        index=dates,
    )
    prepared = prepare_execution(
        frame, weekly=True, now=pd.Timestamp("2026-12-09 17:00")
    )
    assert (
        prepared["signal_close"].dropna().index[-1].date().isoformat() == "2026-12-04"
    )
    assert prepared["signal_close"].dropna().index[-1].dayofweek == 4


@pytest.mark.parametrize("strategy_id", sorted(strategy.STRATEGY_IDS))
def test_positional_service_persists_backtest_and_excel(
    tmp_path, strategy_id, monkeypatch
):
    monkeypatch.setenv("TRENDFORGE_RESEARCH_SCRATCH_DIR", str(tmp_path))
    from core.database import initialize_database
    from database.repositories.backtest_results import (
        BacktestResultsRepository,
    )
    from services.portfolio_backtest_service import PortfolioBacktestService
    from services.technical_trading_service import TechnicalTradingService

    dates = pd.bdate_range("2024-01-01", "2026-12-09", tz="Asia/Kolkata")
    frame = pd.DataFrame(
        {"open": 100, "high": 103, "low": 99, "close": 102, "volume": 100},
        index=dates,
    )

    class Market:
        def batch_candles_with_errors(self, symbols, **kwargs):
            assert kwargs == {"period": "5y", "interval": "1d"}
            return {symbol: frame for symbol in symbols}, {}

    path = str(tmp_path / "netvol.sqlite")
    initialize_database(path)
    repository = BacktestResultsRepository(db_path=path)
    try:
        service = TechnicalTradingService(market_data=Market(), repository=repository)
        result = PortfolioBacktestService(service).run(
            symbols=["RELIANCE"],
            mode="positional",
            strategy_id=strategy_id,
            report_horizon="long_term",
            now=pd.Timestamp("2026-12-09 17:00", tz="Asia/Kolkata"),
        )
        assert result["interval"] == "1wk"
        assert result["parameters"]["execution_interval"] == "1d"
        assert result["parameters"]["max_positions"] == 2
        assert result["parameters"]["allocation_per_trade"] == 50000
        assert result["parameters"]["risk_fraction"] is None
        assert list(tmp_path.glob("indicators-*.gz"))
        assert result["report"]["xlsx_base64"]
        assert repository.by_run_id(result["run_id"])["timeframe"] == "1wk"
    finally:
        repository.close()
