"""Bounded disclosed-trade parsing without service-layer dependencies."""

import csv
import json
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from io import StringIO
from zoneinfo import ZoneInfo

MAX_RECORDS = 10000
MAX_WORKBOOK_BYTES = 2 * 1024 * 1024
SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9&.\-]{0,24}")
TZ = ZoneInfo("Asia/Kolkata")
TRADE_HEADERS = (
    "Trade Date",
    "Symbol",
    "Stock Name",
    "Investor Name",
    "Side",
    "Quantity",
    "Price (₹)",
    "Disclosure Time",
    "Trade ID",
)


def _name(value):
    return " ".join(str(value or "").split()).casefold()


def _label(value):
    value = " ".join(str(value or "").split())
    if not value or len(value) > 300:
        raise ValueError("Trade records require bounded stock and investor names.")
    return value


def timestamp(value, *, now):
    """Require an offset; a trade date or upload time is not a disclosure time."""
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Disclosure Time needs ISO date/time with timezone.") from None
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Disclosure Time must include a timezone offset.")
    if result > now:
        raise ValueError("Disclosure Time cannot be in the future.")
    return result.astimezone(UTC).isoformat()


def _day(value):
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError("Trade Date must be a valid calendar date.")


def _amount(value, *, quantity=False):
    raw = str(value).strip().replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", raw):
        raise ValueError("Actual quantity and price must be positive numbers.")
    try:
        number = Decimal(raw)
    except InvalidOperation:
        raise ValueError("Invalid numeric trade amount.") from None
    if not number.is_finite() or not 0 < number <= Decimal("1e15"):
        raise ValueError("Trade amounts must be positive and no greater than 1e15.")
    if quantity and number != number.to_integral_value():
        raise ValueError("Share quantities must be whole numbers.")
    return number


def parse_csv(data):
    if not data or len(data) > MAX_WORKBOOK_BYTES:
        raise ValueError("Upload a trade CSV of at most 2 MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("Trade CSV must use UTF-8 encoding.") from None
    aliases = {
        "date": "trade_date",
        "tradedate": "trade_date",
        "symbol": "symbol",
        "securityname": "stock_name",
        "stockname": "stock_name",
        "clientname": "investor_name",
        "investorname": "investor_name",
        "buysell": "side",
        "buysellindicator": "side",
        "side": "side",
        "quantitytraded": "quantity",
        "quantity": "quantity",
        "volume": "quantity",
        "price": "price",
        "price₹": "price",
        "tradeprice": "price",
        "tradepricewghtavgprice": "price",
        "tradepriceweightedavgprice": "price",
        "tradepriceweightedaveragetradeprice": "price",
        "tradepriceweighted": "price",
        "disclosuretime": "disclosed_at",
        "disclosedat": "disclosed_at",
        "tradeid": "trade_id",
    }
    try:
        reader = csv.DictReader(StringIO(text), strict=True)
        raw_headers = reader.fieldnames or []
        mapped = [
            aliases.get(re.sub(r"[^a-z0-9₹]", "", h.casefold())) for h in raw_headers
        ]
        if len([k for k in mapped if k]) != len({k for k in mapped if k}):
            raise ValueError("Trade CSV has duplicate or ambiguous columns.")
        required = {"trade_date", "symbol", "investor_name", "side", "quantity"}
        if not required.issubset(mapped):
            raise ValueError("CSV needs date, symbol, investor, buy/sell and quantity.")
        rows = []
        for raw in reader:
            if not any(str(v or "").strip() for v in raw.values()):
                continue
            if None in raw:
                raise ValueError("CSV has extra cells; quote quantities with commas.")
            rows.append(
                {mapped[i]: raw[h] for i, h in enumerate(raw_headers) if mapped[i]}
            )
            if len(rows) > MAX_RECORDS:
                raise ValueError("Trade imports support at most 10,000 records.")
    except csv.Error:
        raise ValueError("Malformed trade CSV.") from None
    if not rows:
        raise ValueError("Trade CSV contains no records.")
    return rows


def normalise_records(records, *, now, default_disclosed_at=None):
    if not records or len(records) > MAX_RECORDS:
        raise ValueError("Supply between 1 and 10,000 actual trade records.")
    default = timestamp(default_disclosed_at, now=now)
    seen, ids, result = set(), {}, []
    duplicates = 0
    for raw in records:
        day = _day(raw.get("trade_date"))
        if day > now.astimezone(TZ).date():
            raise ValueError("Trade Date cannot be in the future.")
        symbol = str(raw.get("symbol", "")).strip().upper()
        if not SYMBOL.fullmatch(symbol) or ".." in symbol:
            raise ValueError("Trade records require an exact exchange symbol.")
        investor = _label(raw.get("investor_name"))
        stock = _label(raw.get("stock_name") or symbol)
        side = str(raw.get("side", "")).strip().upper()
        side = {"B": "BUY", "BOUGHT": "BUY", "S": "SELL", "SOLD": "SELL"}.get(
            side, side
        )
        if side not in {"BUY", "SELL"}:
            raise ValueError("Trade side must be BUY or SELL.")
        quantity = _amount(raw.get("quantity"), quantity=True)
        price = _amount(raw["price"]) if raw.get("price") not in {None, ""} else None
        disclosed = timestamp(raw.get("disclosed_at") or default, now=now)
        if disclosed and datetime.fromisoformat(disclosed).astimezone(TZ).date() < day:
            raise ValueError("Disclosure Time cannot precede Trade Date.")
        trade_id = str(raw.get("trade_id") or "").strip()
        if len(trade_id) > 100:
            raise ValueError("Trade ID is too long.")
        if price and quantity * price > Decimal("1e15"):
            raise ValueError("Reported traded value exceeds the supported limit.")
        row = {
            "trade_date": day.isoformat(),
            "symbol": symbol,
            "stock_name": stock,
            "investor_name": investor,
            "side": side,
            "quantity": int(quantity),
            "price": str(price) if price else None,
            "value_inr": str(quantity * price) if price else None,
            "disclosed_at": disclosed,
            "trade_id": trade_id or None,
        }
        identity = (
            (day.isoformat(), symbol, _name(investor), trade_id) if trade_id else None
        )
        if identity and identity in ids and ids[identity] != row:
            raise ValueError("Conflicting records share the same Trade ID.")
        if identity:
            ids[identity] = row
        key = json.dumps(
            {**row, "investor_name": _name(investor), "stock_name": symbol},
            sort_keys=True,
            ensure_ascii=False,
        )
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        result.append(row)
    return result, duplicates
