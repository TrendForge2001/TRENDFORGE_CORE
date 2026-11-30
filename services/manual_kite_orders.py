"""Owner-confirmed, at-most-once NSE delivery limit orders."""

import json
import os
import re
from contextlib import closing
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from core.kite_environment import resolve_kite_environment
from core.storage_config import resolve_storage, storage_health
from providers.kite_errors import (
    InputException,
    OrderException,
    PermissionException,
    TokenException,
)
from providers.kite_rest_client import KiteRESTClient
from services.owner_kite_order_test import TZ, _connect, _rejection_reason, _save
from services.trading_calendar import is_market_day

PREFIX = "kite.manual_order."


class OrderDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_&.-]{0,29}$")
    side: Literal["BUY", "SELL"]
    variety: Literal["regular", "amo"] = "regular"
    quantity: StrictInt = Field(gt=0, le=1000000)
    limit_price: Decimal = Field(gt=0, le=100000000, decimal_places=4)


def enabled():
    return (
        os.getenv("RENDER", "").lower() == "true"
        and os.getenv("TRENDFORGE_MANUAL_KITE_ORDERS", "true").lower() == "true"
        and storage_health()["verified_persistent"] is True
    )


def _client(guard=None):
    credentials = resolve_kite_environment().values
    return KiteRESTClient(
        api_key=credentials["KITE_API_KEY"],
        access_token=credentials["KITE_ACCESS_TOKEN"],
        execution_guard=guard,
    )


def _public(record):
    return {key: value for key, value in record.items() if key != "account"}


def prepare(draft, provider, *, database, now, factory=_client):
    if ".." in draft.symbol:
        raise ValueError("Invalid NSE symbol")
    profile = factory().profile()
    account = profile.get("user_id")
    if not account or "CNC" not in profile.get("products", []):
        raise ValueError("Kite account is unavailable or delivery trading is disabled")
    instrument = next(
        (
            row
            for row in provider.instruments("NSE")
            if row.get("tradingsymbol") == draft.symbol
            and row.get("exchange") == "NSE"
            and row.get("instrument_type") == "EQ"
        ),
        None,
    )
    if instrument is None:
        raise ValueError("NSE equity unavailable")
    lot = int(instrument["lot_size"])
    tick = Decimal(str(instrument["tick_size"]))
    if lot <= 0 or tick <= 0 or draft.limit_price % tick or draft.quantity % lot:
        raise ValueError("Check the instrument tick size and lot size")
    order_id = uuid4().hex
    record = {
        **draft.model_dump(mode="json"),
        "intent_id": order_id,
        "tag": "TF" + order_id[:16],
        "account": account,
        "status": "review",
        "expires_at": (now + timedelta(minutes=2)).isoformat(),
        "max_order_value": str(draft.limit_price * draft.quantity),
    }
    with closing(_connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO settings(key,value) VALUES (?,?)",
            (PREFIX + order_id, json.dumps(record)),
        )
    return _public(record)


def _require_order_window(variety, now):
    current = now.astimezone(TZ)
    clock_time = current.time()
    if variety == "amo":
        if (
            clock_time >= time(16)
            or clock_time < time(1)
            or (time(5, 30) <= clock_time < time(8, 58))
        ):
            return
        raise ValueError(
            "NSE equity AMO is available from 16:00 to 08:58 IST, "
            "with maintenance from 01:00 to 05:30 IST"
        )
    if not is_market_day(current) or not time(9, 15) <= clock_time < time(15, 30):
        raise ValueError(
            "Regular NSE market session is closed. Select After Market (AMO)."
        )


def submit(intent_id, *, database, clock=lambda: datetime.now(TZ), factory=_client):
    key = PREFIX + intent_id
    with closing(_connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT value FROM settings WHERE key=?", (key,)
        ).fetchone()
        if row is None:
            raise ValueError("Order review is unavailable")
        record = json.loads(row[0])
        if record["status"] != "review":
            return _public(record)
        now = clock().astimezone(TZ)
        if now >= datetime.fromisoformat(record["expires_at"]):
            raise ValueError("Order review expired")
        variety = record.get("variety", "regular")
        _require_order_window(variety, now)
        record["status"] = "submitting"
        connection.execute(
            "UPDATE settings SET value=? WHERE key=?", (json.dumps(record), key)
        )

    used = False

    def permit_once():
        nonlocal used
        now = clock().astimezone(TZ)
        if used or now >= datetime.fromisoformat(record["expires_at"]):
            raise ValueError("Order confirmation expired")
        _require_order_window(variety, now)
        used = True

    try:
        client = factory(permit_once)
        if client.profile().get("user_id") != record["account"]:
            record["status"] = "account_changed"
        else:
            broker_id = client.place_order(
                variety=variety,
                exchange="NSE",
                tradingsymbol=record["symbol"],
                transaction_type=record["side"],
                quantity=record["quantity"],
                product="CNC",
                order_type="LIMIT",
                validity="DAY",
                price=record["limit_price"],
                tag=record["tag"],
            )
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", broker_id):
                raise ValueError("Missing broker order ID")
            record.update(status="accepted", broker_order_id=broker_id)
    except (InputException, OrderException, PermissionException, TokenException) as exc:
        if used and 400 <= exc.code < 500:
            record.update(status="broker_rejected", reason=_rejection_reason(exc))
        else:
            record["status"] = "unknown" if used else "preflight_failed"
    except Exception:
        record["status"] = "unknown" if used else "preflight_failed"
    _save(database, key, record)
    return _public(record)


def database_path():
    return str(resolve_storage().database)
