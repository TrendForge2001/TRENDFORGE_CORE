from datetime import datetime

import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.workbench_router import workbench_router
from scanner.streak_rules import catalog, evaluate
from services.streak_scans import IST
from services.technical_trading_service import TechnicalTradingService


def test_all_catalog_rules_execute_with_completed_inputs():
    index = pd.date_range("2026-11-30 09:15", periods=260, freq="5min", tz=IST)
    bars = pd.DataFrame(
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 500},
        index=index,
    )
    for entry in catalog().values():
        if "volumeMultiple" in entry:
            continue
        sample = bars.iloc[:7] if entry["number"] in (3, 4) else bars
        matched, _ = evaluate(entry["number"], sample, bars)
        assert matched in (True, False), entry["id"]
    assert len(catalog()) == 39
    bars.iloc[6, bars.columns.get_loc("close")] = 102.0
    assert evaluate(3, bars.iloc[:7]) == (True, 101.0)
    bars.iloc[-1, bars.columns.get_loc("close")] = 102.0
    assert evaluate(1, bars)[0]
    assert evaluate(17, bars)[0]


def test_scan_route_uses_nifty_membership_and_checks_completed_bar(monkeypatch):
    symbols = [f"STOCK{i}" for i in range(50)]
    index = pd.to_datetime(["2026-11-26", "2026-11-27", "2026-11-30"])
    bars = pd.DataFrame(
        {
            "open": [99, 100, 101],
            "high": [100, 103, 106],
            "low": [98, 99, 100],
            "close": [99, 102, 105],
        },
        index=index,
    )

    class Market:
        def batch_candles_with_errors(self, **kwargs):
            assert kwargs["symbols"] == symbols
            assert kwargs["interval"] == "1d"
            return {symbols[0]: bars, symbols[1]: bars.iloc[:1]}, {}

    class StockLists:
        def load(self, name):
            assert name == "NIFTY 50"
            return {"members": [{"symbol": symbol} for symbol in symbols]}

    import api.workbench_router as module
    from services import streak_scans

    original = streak_scans.run_scan
    monkeypatch.setattr(
        streak_scans,
        "run_scan",
        lambda *args: original(*args, now=datetime(2026, 11, 30, 11, tzinfo=IST)),
    )
    monkeypatch.setattr(module, "_stock_list_catalog", StockLists)
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", "k" * 40)
    app = FastAPI()
    app.include_router(
        workbench_router(lambda: TechnicalTradingService(market_data=Market()))
    )
    client = TestClient(app)
    url = "/workbench/streak-scan/tf_scan_top_gainers_1d"
    assert client.post(url).status_code == 401
    response = client.post(url, headers={"X-TrendForge-Admin-Key": "k" * 40})
    assert response.status_code == 200, response.text
    rows = {row["symbol"]: row for row in response.json()["rows"]}
    assert len(rows) == 50
    assert rows[symbols[0]]["status"] == "match"
    assert rows[symbols[0]]["close"] == 102
    assert rows[symbols[1]]["reason"] == "Latest completed candle unavailable"
    assert rows[symbols[2]]["status"] == "unavailable"
