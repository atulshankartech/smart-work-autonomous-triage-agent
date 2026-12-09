"""Thread-safe bounded LRU cache for deterministic triage responses."""

from __future__ import annotations

from collections import OrderedDict
import threading
from typing import Generic, TypeVar

from src.agent.constants import LRU_CACHE_MAX_SIZE

_V = TypeVar("_V")


class LRUCache(Generic[_V]):
    """In-memory bounded LRU cache avoiding duplicate deterministic computation."""

    def __init__(self, max_size: int = LRU_CACHE_MAX_SIZE) -> None:
        self._max_size = max(1, max_size)
        self._items: OrderedDict[str, _V] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> _V | None:
        """Retrieve a cached value and mark it as recently used."""
        with self._lock:
            value = self._items.get(key)
            if value is not None:
                self._items.move_to_end(key)
            return value

    def put(self, key: str, value: _V) -> None:
        """Store a value, evicting the least recently used entry if full."""
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
            self._items[key] = value
            while len(self._items) > self._max_size:
                self._items.popitem(last=False)

    def size(self) -> int:
        """Return current number of cached entries."""
        with self._lock:
            return len(self._items)
