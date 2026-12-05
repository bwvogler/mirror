from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Cached:
    value: Any  # None when the source has never succeeded
    stale: bool  # True when the latest fetch failed and this is an older value


class TTLCache:
    """Per-key cache that keeps serving the last good value when a fetch fails."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, Any]] = {}
        self._failed_at: dict[str, float] = {}

    def get(self, key: str, fetch: Callable[[], Any], ttl: float, retry_after: float = 30) -> Cached:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            failed_at = self._failed_at.get(key)
        if entry and now - entry[0] < ttl:
            return Cached(entry[1], stale=False)
        # After a failure, wait before hitting the source again.
        if failed_at is not None and now - failed_at < retry_after:
            return Cached(entry[1] if entry else None, stale=True)
        try:
            value = fetch()
        except Exception as exc:  # any source failure degrades to stale data
            log.warning("source %s failed: %s", key, exc)
            with self._lock:
                self._failed_at[key] = now
            return Cached(entry[1] if entry else None, stale=True)
        with self._lock:
            self._entries[key] = (now, value)
            self._failed_at.pop(key, None)
        return Cached(value, stale=False)
