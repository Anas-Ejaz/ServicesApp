import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from app.core.config import get_settings


class SlidingWindowRateLimiter:
    """In-memory sliding-window limiter (no Redis; resets when the process restarts)."""

    def __init__(
        self,
        max_attempts: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float] | None:
        queue = self._failures.get(key)
        if queue is None:
            return None
        cutoff = now - self.window_seconds
        while queue and queue[0] <= cutoff:
            queue.popleft()
        if not queue:
            self._failures.pop(key, None)
            return None
        return queue

    def retry_after(self, key: str) -> int:
        """Return 0 when allowed, otherwise seconds to wait before trying again."""
        with self._lock:
            now = self._clock()
            queue = self._prune(key, now)
            if queue is None or len(queue) < self.max_attempts:
                return 0
            remaining = self.window_seconds - (now - queue[0])
            return max(1, math.ceil(remaining))

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            queue = self._prune(key, now)
            if queue is None:
                queue = self._failures[key]
            queue.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


_settings = get_settings()
login_limiter = SlidingWindowRateLimiter(
    max_attempts=_settings.login_max_attempts,
    window_seconds=_settings.login_window_seconds,
)
