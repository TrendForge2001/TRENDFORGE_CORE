from contextlib import closing
from datetime import datetime, timedelta
from sqlite3 import connect

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.manual_kite_router import manual_kite_router
from core.report_access import kite_token
from services import manual_kite_orders as orders


@pytest.mark.parametrize(("variety", "hour"), [("regular", 10), ("amo", 22)])
def test_review_confirmation_and_durable_idempotency(
    tmp_path, monkeypatch, variety, hour
):
    db = str(tmp_path / "ledger.db")
    with closing(connect(db)) as conn, conn:
        conn.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")
    calls = []

    class Broker:
        def __init__(self, guard=None):
            self.guard = guard

        def profile(self):
            return {"user_id": "TEST_ACCOUNT", "products": ["CNC"]}

        def instruments(self, exchange):
            assert exchange == "NSE"
            return [
                {
                    "tradingsymbol": "SBIN",
                    "exchange": "NSE",
                    "instrument_type": "EQ",
                    "lot_size": 1,
                    "tick_size": 0.05,
                }
            ]

        def quote(self, key):
            return {key: {"last_price": 800.0}}

        def place_order(self, **payload):
            self.guard()
            calls.append(payload)
            return "TEST_ORDER"

    now = datetime(2026, 11, 30, hour, tzinfo=orders.TZ)
    original_prepare, original_submit = orders.prepare, orders.submit
    monkeypatch.setattr(orders, "enabled", lambda: True)
    monkeypatch.setattr(orders, "database_path", lambda: db)
    monkeypatch.setattr(
        orders,
        "prepare",
        lambda draft, provider, **_: original_prepare(
            draft, provider, database=db, now=now, factory=Broker
        ),
    )
    monkeypatch.setattr(
        orders,
        "submit",
        lambda intent, **_: original_submit(
            intent,
            database=db,
            clock=lambda: now + timedelta(seconds=10),
            factory=Broker,
        ),
    )
    monkeypatch.setenv("TRENDFORGE_ADMIN_API_KEY", "a" * 40)
    monkeypatch.setenv("TRENDFORGE_KITE_WINDOW_PASSWORD", "local-example")
    app = FastAPI()
    app.include_router(manual_kite_router(Broker))
    client = TestClient(app)
    prefix = "/workspace/kite/manual"
    headers = {"X-TrendForge-Admin-Key": "a" * 40}
    unlock = kite_token("local-example")
    review = {
        "unlock": unlock,
        "order": {
            "symbol": "SBIN",
            "variety": variety,
            "side": "SELL",
            "quantity": 2,
            "limit_price": "800.05",
        },
    }
    assert client.post(prefix + "/review", json=review).status_code == 401
    assert (
        client.post(
            prefix + "/review", headers=headers, json={**review, "unlock": ""}
        ).status_code
        == 401
    )
    response = client.post(prefix + "/review", headers=headers, json=review)
    assert response.status_code == 200, response.text
    draft = response.json()
    assert not calls and "account" not in draft
    with pytest.raises(ValueError, match="expired"):
        original_submit(
            draft["intent_id"],
            database=db,
            clock=lambda: now + timedelta(minutes=3),
            factory=Broker,
        )
    request = {"unlock": unlock, "intent_id": draft["intent_id"], "confirmed": False}
    assert (
        client.post(prefix + "/submit", headers=headers, json=request).status_code
        == 422
    )
    request["confirmed"] = True
    for _ in range(2):
        response = client.post(prefix + "/submit", headers=headers, json=request)
        assert response.status_code == 200
        assert response.json()["broker_order_id"] == "TEST_ORDER"
    assert len(calls) == 1 and calls[0]["price"] == "800.05"
    assert calls[0]["variety"] == variety
    assert calls[0]["product"] == "CNC" and calls[0]["order_type"] == "LIMIT"


@pytest.mark.parametrize(
    ("hour", "minute", "allowed"),
    [
        (15, 59, False),
        (16, 0, True),
        (0, 59, True),
        (1, 0, False),
        (5, 29, False),
        (5, 30, True),
        (8, 57, True),
        (8, 58, False),
    ],
)
def test_amo_session_boundaries(hour, minute, allowed):
    stamp = datetime(2026, 11, 30, hour, minute, tzinfo=orders.TZ)
    if allowed:
        orders._require_order_window("amo", stamp)
    else:
        with pytest.raises(ValueError, match="maintenance"):
            orders._require_order_window("amo", stamp)
