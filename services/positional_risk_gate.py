"""Server-owned completed-index gate; never used by position exit monitors."""

import threading
import time

from services.basket_paper_handoff import nifty_regime_blocker
from services.trading_calendar import latest_completed_session


class RegimeGate:
    def __init__(self, scanner, *, clock=time.monotonic, ttl=15):
        self.scanner = scanner
        self.clock = clock
        self.ttl = ttl
        self._lock = threading.RLock()
        self._observed = None
        self._result = "nifty_50_completed_candles_unavailable"
        self._checked = float("-inf")

    def check(self, now):
        try:
            session = latest_completed_session(now)
        except (ValueError, RuntimeError, OSError):
            return "nifty_50_completed_candles_unavailable"
        with self._lock:
            stamp = self.clock()
            if self._observed != session or not 0 <= stamp - self._checked < self.ttl:
                self._result = nifty_regime_blocker(self.scanner, now, allow_equal=True)
                self._checked = self.clock()
                self._observed = session
            return self._result
