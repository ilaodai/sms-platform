"""轻量级内存缓存：用于报表、看板等聚合结果的短时缓存。"""

import time
from typing import Any


class TTLCache:
    def __init__(self, ttl: int = 30, max_items: int = 256) -> None:
        self.ttl = ttl
        self.max_items = max_items
        self._data: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if not item:
            return None
        expire, value = item
        if expire < time.time():
            self._data.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        if len(self._data) >= self.max_items:
            # 简单淘汰：先清过期，再移除最早写入的一条
            now_ts = time.time()
            for k, (expire, _) in list(self._data.items()):
                if expire < now_ts:
                    self._data.pop(k, None)
            if len(self._data) >= self.max_items and self._data:
                self._data.pop(next(iter(self._data)))
        alive = self.ttl if ttl is None else ttl
        self._data[key] = (time.time() + alive, value)

    def clear(self) -> None:
        self._data.clear()


report_cache = TTLCache(ttl=20)
