"""Market timestamp parsing shared by reports and the UI."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")


def market_timestamp(value) -> datetime | None:
    """Naive market/paper times follow the existing Asia/Kolkata contract."""
    if value is None or isinstance(value, (bool, int, float)):
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        # ISO input only; do not guess whether 03/04 means March or April.
        if not re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[T ])", text):
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if pd.isna(parsed):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    try:
        return parsed.astimezone(IST)
    except (ValueError, OverflowError):
        return None
