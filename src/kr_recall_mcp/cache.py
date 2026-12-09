"""Tiny in-process TTL cache.

MCPize scales to zero and may run several workers; a cache is an optimisation,
never a source of truth, so a miss simply refetches.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


@dataclass
class _Entry:
    value: Any
    expires_at: float


class TTLCache:
    def __init__(self, clock=time.monotonic) -> None:
        self._entries: dict[str, _Entry] = {}
        self._clock = clock

    def get(self, key: str) -> Any | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.expires_at <= self._clock():
            self._entries.pop(key, None)
            return None
        return entry.value

    def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        self._entries[key] = _Entry(value, self._clock() + ttl_seconds)

    def clear(self) -> None:
        self._entries.clear()
