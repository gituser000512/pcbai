"""Small, revision-aware cache for parsed PCB models."""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from pathlib import Path
from threading import Lock
from typing import Callable, TypeVar

T = TypeVar("T")


class ParsedPCBCache:
    def __init__(self, max_entries: int = 8):
        self.max_entries = max_entries
        self._items: OrderedDict[tuple[str, int, int], object] = OrderedDict()
        self._lock = Lock()

    def get(self, path: str | Path, loader: Callable[[Path], T]) -> T:
        target = Path(path).resolve()
        stat = target.stat()
        key = (str(target), stat.st_mtime_ns, stat.st_size)
        with self._lock:
            cached = self._items.get(key)
            if cached is not None:
                self._items.move_to_end(key)
                return deepcopy(cached)  # callers may mutate boards safely
        parsed = loader(target)
        with self._lock:
            self._items[key] = deepcopy(parsed)
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)
        return deepcopy(parsed)

    def invalidate(self, path: str | Path) -> None:
        canonical = str(Path(path).resolve())
        with self._lock:
            for key in list(self._items):
                if key[0] == canonical:
                    del self._items[key]


parsed_pcb_cache = ParsedPCBCache()
