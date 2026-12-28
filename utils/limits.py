import time
from collections import deque


class RateLimiter:
    MAX_KEYS = 10_000

    def __init__(self, limit: int, period: float):
        self.limit = limit
        self.period = period
        self._events: dict[int, deque[float]] = {}

    def allow(self, key: int) -> bool:
        now = time.monotonic()
        if len(self._events) > self.MAX_KEYS:
            self._events = {k: v for k, v in self._events.items() if v and now - v[-1] < self.period}

        events = self._events.setdefault(key, deque())
        while events and now - events[0] >= self.period:
            events.popleft()
        if len(events) >= self.limit:
            return False
        events.append(now)
        return True
