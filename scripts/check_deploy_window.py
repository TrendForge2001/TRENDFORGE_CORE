"""Fail closed during the protected 08:45–15:45 IST weekday deploy window."""

from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def check_window(now=None):
    current = now or datetime.now(IST)
    if current.tzinfo is None:
        raise ValueError("Deployment checks require a timezone-aware timestamp")
    current = current.astimezone(IST)
    minute = current.hour * 60 + current.minute
    # Conservative on holidays: no live calendar/database is needed by CI.
    if current.weekday() < 5 and 8 * 60 + 45 <= minute < 15 * 60 + 45:
        raise ValueError(
            "Deployment blocked during 08:45–15:45 IST. "
            "Stop paper safely and deploy outside this window."
        )


if __name__ == "__main__":
    check_window()
    print("Deployment window is open; review OPERATIONS.md before deploying.")
