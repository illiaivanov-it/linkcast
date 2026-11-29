"""Per-IP attempt limiter for /check: stops guessing the 6-digit code."""

import math
import threading
import time
from collections.abc import Callable


class AttemptLimiter:
    """``limit`` wrong codes within ``window_seconds`` lock the IP out."""

    # Prune stale IPs only once the table is this big, to keep calls cheap.
    _PRUNE_ABOVE = 32

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        lockout_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds
        self._clock = clock  # injectable so tests need not sleep
        self._lock = threading.Lock()
        # Held by exchange_code across "locked out?", the code check and the
        # record. Without it a burst of parallel requests from one IP would all
        # pass the lockout check before the 5th failure is recorded, and every
        # code in the burst would be tried. Checking a code takes microseconds,
        # so serialising /check costs nothing noticeable.
        self.check_lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}

    def retry_after(self, ip: str) -> int:
        """Whole seconds left of a lockout (at least 1), or 0 if not locked."""
        with self._lock:
            until = self._locked_until.get(ip)
            if until is None:
                return 0
            left = until - self._clock()
            if left <= 0:
                del self._locked_until[ip]
                return 0
            return max(1, math.ceil(left))

    def record_failure(self, ip: str) -> int:
        """Count a wrong code; return failures in the window including this one.

        A count of ``limit`` or more means this one started a lockout.
        """
        with self._lock:
            now = self._clock()
            if len(self._failures) + len(self._locked_until) > self._PRUNE_ABOVE:
                self._prune(now)
            recent = [
                t for t in self._failures.get(ip, []) if now - t < self.window_seconds
            ]
            recent.append(now)
            if len(recent) >= self.limit:
                self._failures.pop(ip, None)
                self._locked_until[ip] = now + self.lockout_seconds
                return len(recent)
            self._failures[ip] = recent
            return len(recent)

    def record_success(self, ip: str) -> None:
        """A correct code: forget the IP, so an earlier typo leaves no trace."""
        with self._lock:
            self._failures.pop(ip, None)
            self._locked_until.pop(ip, None)

    def _prune(self, now: float) -> None:
        for ip in list(self._failures):
            if all(now - t >= self.window_seconds for t in self._failures[ip]):
                del self._failures[ip]
        for ip in list(self._locked_until):
            if self._locked_until[ip] <= now:
                del self._locked_until[ip]
