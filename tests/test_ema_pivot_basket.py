import pandas as pd

from providers import kite_scan_pacing
from services import ema_pivot_basket


def test_filters_then_pivot_and_reward_room(monkeypatch):
    bars = pd.DataFrame(
        {"open": 100.0, "high": 101.0, "low": 99.8, "close": 100.0, "volume": 100},
        index=pd.date_range("2026-08-01", periods=100, freq="D"),
    )
    assert ema_pivot_basket.evaluate(bars)["status"] == "ema_filtered"
    bars.iloc[-1, bars.columns.get_loc("close")] = 100.5
    filtered = ema_pivot_basket.evaluate(bars)
    assert filtered["status"] == "momentum_filtered"
    assert filtered["rsi_passed"] and not filtered["volume_passed"]
    assert filtered["volume_ma20"] == 100
    bars.iloc[-1, bars.columns.get_loc("volume")] = 200
    assert ema_pivot_basket.evaluate(bars)["status"] == "unavailable"

    pivot = {
        "P": 100.3,
        "R1": 103.0,
        "R2": 105.0,
        "R3": 108.0,
        "S1": 99.9,
        "S2": 98.0,
        "S3": 97.0,
    }
    monkeypatch.setattr(ema_pivot_basket, "annual_levels", lambda _: {2026: pivot})
    result = ema_pivot_basket.evaluate(bars)
    assert result["status"] == "candidate"
    assert result["entry"] == 100.5 and result["exit"] == 103.0
    assert result["stop_reference"] == 98.0

    pivot["R1"] = 101.0
    bars.loc[bars.index[-1], ["open", "low"]] = [100.45, 100.4]
    low_reward = ema_pivot_basket.evaluate(bars)
    assert low_reward["status"] == "candidate"
    assert low_reward["first_target_r"] < 2
    assert low_reward["pivot_name"] == "P"

    # S1 entries need neither a daily touch nor 2R to their first target P.
    pivot.update(P=100.8, R1=103.0, S1=99.9, S2=98.0, S3=97.0)
    s1_entry = ema_pivot_basket.evaluate(bars)
    assert s1_entry["status"] == "candidate"
    assert s1_entry["pivot_name"] == "S1"
    # P is only 0.3% above the fill and cannot pay modeled costs.
    assert s1_entry["exit"] == 103.0
    assert s1_entry["final_exit"] == 105.0
    assert s1_entry["stop_reference"] == 98.0

    pivot.update(P=100.0, R1=100.25)
    above_r1 = ema_pivot_basket.evaluate(bars)
    assert above_r1["status"] == "candidate"
    assert above_r1["exit"] == 105.0
    assert above_r1["final_exit"] == 108.0

    pivot.update(P=100.8, R1=103.0, S2=0, S3=-2)
    missing_stop = ema_pivot_basket.evaluate(bars)
    assert missing_stop["status"] == "wait"
    assert "S2/S3" in missing_stop["reason"]


def test_pacing_applies_only_to_basket_calls_and_across_batches(monkeypatch):
    class Clock:
        now = 100.0

        def sleep(self, seconds):
            self.now += seconds

    clock = Clock()
    monkeypatch.setattr(kite_scan_pacing, "_next_start", 0.0)
    monkeypatch.setattr(kite_scan_pacing, "monotonic", lambda: clock.now)
    monkeypatch.setattr(kite_scan_pacing, "sleep", clock.sleep)
    with kite_scan_pacing.paced_kite_scan():
        kite_scan_pacing.before_kite_request()
        assert clock.now == 100
    kite_scan_pacing.before_kite_request()
    assert clock.now == 100
    with kite_scan_pacing.paced_kite_scan():
        kite_scan_pacing.before_kite_request()
        assert clock.now == 103.25


def test_scope_and_batch_use_named_membership_and_owner_gate(monkeypatch):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.routing import Mount

    from api import workbench_router
    from core.owner_access import COOKIE, OwnerAccessMiddleware, issue_token
    from core.workbench_web import API_ROOT, OwnerWorkbenchAPI

    members = [{"symbol": f"TEST{i:03}", "name": f"Test stock {i}"} for i in range(751)]
    monkeypatch.setattr(
        workbench_router,
        "_stock_list_catalog",
        lambda: SimpleNamespace(load=lambda name: {"members": members}),
    )
    monkeypatch.setattr(
        ema_pivot_basket,
        "scan_batch",
        lambda symbols, *_args, **_options: [
            {"symbol": symbol, "status": "ema_filtered"} for symbol in symbols
        ],
    )
    monkeypatch.setenv("TRENDFORGE_WEBAPP_ACCESS_KEY", "fixture-owner")
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", "a" * 40)
    core = FastAPI()
    core.include_router(workbench_router.workbench_router(lambda: None))
    app = FastAPI(routes=[Mount(API_ROOT, OwnerWorkbenchAPI(core))])
    app.add_middleware(OwnerAccessMiddleware)
    client = TestClient(app)
    path = API_ROOT + "/workbench/ema-pivot-basket"
    assert client.get(path, follow_redirects=False).status_code == 303
    client.cookies.set(COOKIE, issue_token("session"))
    scope = client.get(path).json()
    assert scope["count"] == 751
    params = {**{key: scope[key] for key in ("revision", "candle_at")}, "offset": 750}
    headers = {"X-TrendForge-Workbench": "1"}
    assert client.post(path, params=params, json={}).status_code == 403
    result = client.post(path, params=params, headers=headers, json={})
    assert result.status_code == 200
    assert result.json()["rows"][-1]["name"] == "Test stock 750"
    assert (
        client.post(
            path, params={**params, "revision": "0" * 64}, headers=headers, json={}
        ).status_code
        == 409
    )


def test_official_total_market_components_fallback_keeps_all_securities():
    class Catalog:
        def load(self, name):
            if name == "NIFTY TOTAL MARKET":
                raise RuntimeError("Direct CSV unavailable")
            prefix, count = ("LARGE", 501) if name == "NIFTY 500" else ("MICRO", 250)
            return {
                "stale": name == "NIFTY 500",
                "members": [{"symbol": f"{prefix}{i}"} for i in range(count)],
            }

    names, revision, stale = ema_pivot_basket.snapshot(Catalog())
    assert len(names) == 751 and len(revision) == 64 and stale
    assert "LARGE500" in names and "MICRO249" in names


def test_saved_basket_retains_completed_results_until_update_finishes(tmp_path):
    from database.database import Database

    path = str(tmp_path / "basket.db")
    with Database(path) as database:
        database.execute(
            "CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)"
        )
        scope = {"count": 2, "candle_at": "2026-11-30"}
        old_rows = [{"symbol": "OLD"}, {"symbol": "OLD2"}]
        ema_pivot_basket.save_batch(database, {}, "old", scope, 0, old_rows)
        saved = ema_pivot_basket.saved_basket(database)
        ema_pivot_basket.save_batch(
            database, saved, "new", scope, 0, [{"symbol": "NEW"}]
        )
    with Database(path) as database:
        saved = ema_pivot_basket.saved_basket(database)
        assert saved["completed"]["rows"] == old_rows
        assert saved["active"]["rows"] == [{"symbol": "NEW"}]
        ema_pivot_basket.save_batch(
            database, saved, "new", scope, 1, [{"symbol": "NEW2"}]
        )
        saved = ema_pivot_basket.saved_basket(database)
        assert saved["active"] is None
        assert [row["symbol"] for row in saved["completed"]["rows"]] == ["NEW", "NEW2"]
        unavailable = [
            {"symbol": symbol, "status": "unavailable"} for symbol in ("A", "B")
        ]
        ema_pivot_basket.save_batch(database, saved, "outage", scope, 0, unavailable)
        saved = ema_pivot_basket.saved_basket(database)
        assert saved["completed"]["id"] == "new"
        assert saved["active"]["rows"] == unavailable
