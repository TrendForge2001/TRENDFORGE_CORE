import pandas as pd
import pytest

from backtest.expansion_engine import ExpansionBacktestEngine
from scanner import expansion_setups as setups
from scanner.strategy_horizons import horizon_strategies
from scanner.strategy_scope import require_entry_scope


@pytest.mark.parametrize(
    "key,previous,values",
    [
        (
            setups.ADX,
            {"RSI_WILDER_14": 49},
            {
                "EMA_20": 110,
                "EMA_50": 108,
                "ATR": 3,
                "ADX": 25,
                "RSI_WILDER_14": 52,
                "low": 109,
            },
        ),
        (
            setups.MACD,
            {"MACD": 0, "MACD_SIGNAL": 1},
            {"MACD": 2, "MACD_SIGNAL": 1, "VOL_SMA_20_PREV": 100, "PRIOR_LOW_20": 106},
        ),
        (
            setups.DONCHIAN,
            {"close": 109, "PRIOR_HIGH_20": 110},
            {"PRIOR_HIGH_20": 110, "PRIOR_LOW_20": 106, "ADX": 20, "RSI_WILDER_14": 55},
        ),
        (
            setups.PIVOT,
            {"RSI_WILDER_14": 40},
            {
                "RSI_WILDER_14": 44,
                "HAMMER": True,
                "BULLISH_ENGULFING": False,
                "FIB_MONTH_S1": 109,
                "FIB_MONTH_P": 115,
                "FIB_MONTH_R1": 125,
                "low": 108,
            },
        ),
    ],
)
def test_expansion_is_research_only_and_backtests_next_open(key, previous, values):
    assert key in {x["strategy_id"] for x in horizon_strategies("short_term").values()}
    assert not require_entry_scope(key, mode="swing", allow_research=True)
    with pytest.raises(ValueError, match="research"):
        require_entry_scope(key, mode="swing")
    signal = {
        "open": 109.5,
        "high": 112,
        "low": 109,
        "close": 111,
        "volume": 120,
        "ATR": 3,
        **values,
    }
    result = setups.evaluate(previous, signal, key, 0.05)
    assert result["signal"] == "BUY", result["checks"]
    assert result["entry_plan"]["partial_target"] is None
    assert (
        setups.evaluate(previous, {**signal, "close": None}, key, 0.05)["signal"]
        == "WAIT"
    )
    bars = pd.DataFrame(
        [
            {**signal, **previous},
            signal,
            {**signal, "open": 112, "high": 140, "low": 100, "close": 113},
        ],
        index=pd.bdate_range("2026-12-07", periods=3),
    )
    backtest = ExpansionBacktestEngine().run(
        {"TEST": bars},
        strategy_id=key,
        mode="swing",
        interval="1d",
        cost_bps=0,
        slippage_bps=0,
    )
    (trade,) = backtest["trades"]
    assert trade["entry_price"] == 112
    assert trade["exit_reason"] == (
        "STRATEGY_TARGET" if key == setups.PIVOT else "STOPLOSS"
    )
    assert trade["initial_stoploss"] < trade["entry_price"]


def test_donchian_reference_excludes_signal_candle():
    bars = pd.DataFrame(
        {"open": 100, "high": 102, "low": 99, "close": 101, "volume": 100},
        index=pd.bdate_range("2026-10-01", periods=60),
    )
    bars.loc[bars.index[-1], ["high", "close"]] = [113, 112]
    outcome = setups.prepare(bars, setups.DONCHIAN)
    assert outcome["PRIOR_HIGH_20"].iloc[-1] == 102


def test_expansion_runs_through_scanner_and_backtest_export(tmp_path):
    from core.database import initialize_database
    from database.repositories.backtest_results import BacktestResultsRepository
    from services.portfolio_backtest_service import PortfolioBacktestService
    from services.research_report import build_report
    from services.technical_trading_service import TechnicalTradingService

    now = pd.Timestamp("2026-12-09 17:00", tz="Asia/Kolkata")
    bars = pd.DataFrame(
        {"open": 100, "high": 102, "low": 99, "close": 101, "volume": 100},
        index=pd.bdate_range("2025-06-01", "2026-12-09", tz=now.tz),
    )

    class Market:
        def batch_candles_with_errors(self, symbols, **kwargs):
            return {symbol: bars for symbol in symbols}, {}

    path = str(tmp_path / "expansion.sqlite")
    initialize_database(path)
    repository = BacktestResultsRepository(db_path=path)
    setups_id = setups.DONCHIAN
    try:
        service = TechnicalTradingService(market_data=Market(), repository=repository)
        scan = service.scan(
            symbols=["RELIANCE"],
            mode="swing",
            strategy_id=setups_id,
            now=now,
        )
        (row,) = scan["results"]
        assert row["signal"] == "WAIT", row
        assert not row["execution_eligible"]
        assert row["technical_evidence"]["close_breaks_prior_20_high"] is False
        assert (
            build_report(scan, kind="scan")["rows"][0][
                "gate_close_breaks_prior_20_high"
            ]
            is False
        )

        result = PortfolioBacktestService(service).run(
            symbols=["RELIANCE"],
            mode="swing",
            strategy_id=setups_id,
            report_horizon="short_term",
            now=now,
        )
        assert result["engine"]["name"] == "ExpansionBacktestEngine"
        assert result["report"]["xlsx_base64"]
        assert result["metrics"]["total_trades"] == 0
        assert result["parameters"]["max_positions"] == 5
        assert result["parameters"]["allocation_per_trade"] is None
        assert result["parameters"]["max_position_fraction"] == 0.2
        assert result["parameters"]["risk_fraction"] == 0.01
    finally:
        repository.close()
