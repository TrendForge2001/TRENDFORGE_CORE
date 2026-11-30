"""Pace broker requests made by the full-market basket scan."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import monotonic, sleep

KITE_SCAN_INTERVAL_SECONDS = 3.25
_paced = ContextVar("kite_basket_paced", default=False)
_gate = Lock()
_next_start = 0.0


@contextmanager
def paced_kite_scan():
    token = _paced.set(True)
    try:
        yield
    finally:
        _paced.reset(token)


def before_kite_request():
    global _next_start
    if not _paced.get():
        return
    with _gate:
        remaining = _next_start - monotonic()
        if remaining > 0:
            sleep(remaining)
        _next_start = monotonic() + KITE_SCAN_INTERVAL_SECONDS
