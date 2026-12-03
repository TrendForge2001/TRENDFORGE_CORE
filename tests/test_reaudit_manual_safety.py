import json
from contextlib import closing
from datetime import datetime
from sqlite3 import connect

import pytest

from services import manual_kite_orders as orders


@pytest.fixture
def book(tmp_path, monkeypatch):
    path = str(tmp_path / "orders.db")
    with closing(connect(path)) as db, db:
        db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")
    monkeypatch.setattr(orders, "enabled", lambda: True)
    return path


class Broker:
    posts = []
    history = []
    last = 800
    lower = 700
    upper = 900
    before_order = None

    def __init__(self, guard=None):
        self.guard = guard

    def profile(self):
        return {"user_id": "TEST", "products": ["CNC"]}

    def quote(self, key):
        return {
            key: {
                "last_price": self.last,
                "lower_circuit_limit": self.lower,
                "upper_circuit_limit": self.upper,
            }
        }

    def instruments(self, _):
        return [
            {
                "tradingsymbol": "SBIN",
                "exchange": "NSE",
                "instrument_type": "EQ",
                "lot_size": 1,
                "tick_size": 0.05,
            }
        ]

    def orders(self):
        return self.history

    def place_order(self, **payload):
        if self.before_order:
            self.before_order()
        self.guard()
        self.posts.append(payload)
        return "BROKER1"


def review(book, qty=2):
    return orders.prepare(
        orders.OrderDraft(symbol="SBIN", side="BUY", quantity=qty, limit_price="800"),
        Broker(),
        database=book,
        now=datetime(2026, 11, 30, 10, tzinfo=orders.TZ),
        factory=Broker,
    )


@pytest.mark.parametrize(
    "manual,live,expected",
    [
        (None, None, False),
        ("true", "false", False),
        ("false", "true", False),
        ("true", "true", True),
    ],
)
def test_manual_and_global_switches_are_both_required(
    monkeypatch, manual, live, expected
):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("TRENDFORGE_ROLE", raising=False)
    monkeypatch.delenv("TRENDFORGE_CLOUD_PAPER_EXECUTION", raising=False)
    for key, value in [
        ("TRENDFORGE_MANUAL_KITE_ORDERS", manual),
        ("TRENDFORGE_LIVE_TRADING_ENABLED", live),
    ]:
        monkeypatch.delenv(key, raising=False)
        if value is not None:
            monkeypatch.setenv(key, value)
    monkeypatch.setattr(orders, "storage_health", lambda: {"verified_persistent": True})
    assert orders.enabled() is expected


def test_value_price_and_circuit_caps(book, monkeypatch):
    with pytest.raises(ValueError, match="per-order"):
        review(book, qty=100)
    monkeypatch.setattr(Broker, "last", 500)
    with pytest.raises(ValueError, match="too far"):
        review(book)
    monkeypatch.setattr(Broker, "last", 800)
    monkeypatch.setattr(Broker, "upper", 799)
    with pytest.raises(ValueError, match="circuit"):
        review(book)


def test_daily_cap_is_reserved_before_post_and_submit_is_idempotent(book, monkeypatch):
    monkeypatch.setenv("TRENDFORGE_MANUAL_MAX_DAILY_VALUE", "2000")
    monkeypatch.setattr(Broker, "posts", [])
    first, second = review(book), review(book)
    now = datetime(2026, 11, 30, 10, 1, tzinfo=orders.TZ)
    for _ in range(2):
        assert (
            orders.submit(
                first["intent_id"], database=book, clock=lambda: now, factory=Broker
            )["status"]
            == "accepted"
        )
    assert len(Broker.posts) == 1
    with pytest.raises(ValueError, match="daily"):
        orders.submit(
            second["intent_id"], database=book, clock=lambda: now, factory=Broker
        )
    assert len(Broker.posts) == 1


def test_global_switch_is_rechecked_at_last_broker_guard(book, monkeypatch):
    monkeypatch.setattr(Broker, "posts", [])
    draft = review(book)

    def disable():
        monkeypatch.setattr(orders, "enabled", lambda: False)

    monkeypatch.setattr(Broker, "before_order", staticmethod(disable))
    result = orders.submit(
        draft["intent_id"],
        database=book,
        clock=lambda: datetime(2026, 11, 30, 10, 1, tzinfo=orders.TZ),
        factory=Broker,
    )
    assert result["status"] == "preflight_failed"
    assert not Broker.posts


def test_restart_reconciles_by_tag_without_any_order_post(book, monkeypatch):
    draft = review(book)
    with closing(connect(book)) as db, db:
        key = orders.PREFIX + draft["intent_id"]
        record = json.loads(
            db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()[0]
        )
        record["status"] = "submitting"
        db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(record), key))
    monkeypatch.setattr(
        Broker,
        "history",
        [
            {
                "tag": draft["tag"],
                "tradingsymbol": "SBIN",
                "transaction_type": "BUY",
                "quantity": 2,
                "product": "CNC",
                "exchange": "NSE",
                "variety": "regular",
                "order_type": "LIMIT",
                "order_id": "RECOVERED",
                "status": "COMPLETE",
            }
        ],
    )
    monkeypatch.setattr(Broker, "posts", [])
    assert orders.reconcile_pending(database=book, factory=Broker)["reconciled"] == 1
    assert not Broker.posts
    assert orders.reconcile_pending(database=book, factory=Broker)["checked"] == 0


def test_legacy_owner_hook_cannot_bypass_manual_and_live_switches(monkeypatch):
    from services import owner_kite_order_test as legacy

    monkeypatch.setenv(legacy.ENV, "{}")
    monkeypatch.setattr(orders, "enabled", lambda: False)
    monkeypatch.setattr(
        legacy, "storage_health", lambda: pytest.fail("No storage access")
    )
    with pytest.raises(ValueError, match="global live trading"):
        legacy.run_configured_order_test()
