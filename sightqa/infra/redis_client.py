"""Redis client and in-memory fallback for cooldown locks, cache-aside, and rate limiting."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import redis


class InMemoryRedisStore:
    """Thread-safe in-memory Redis substitute for unit tests and local fallback."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, tuple[str, float | None]] = {}

    def _purge_if_expired(self, key: str, now: float) -> None:
        entry = self._data.get(key)
        if entry is not None and entry[1] is not None and now >= entry[1]:
            del self._data[key]

    def acquire_cooldown(self, camera_id: int, rule_type: str, ttl_seconds: int = 120) -> bool:
        """Atomically acquire a per-camera cooldown lock (`SET NX EX`)."""
        key = f"cooldown:{camera_id}:{rule_type}"
        now = time.monotonic()
        with self._lock:
            self._purge_if_expired(key, now)
            if key in self._data:
                return False
            self._data[key] = ("1", now + ttl_seconds)
            return True

    def get_json(self, key: str) -> Any | None:
        """Read and deserialize a cached JSON payload if present and unexpired."""
        now = time.monotonic()
        with self._lock:
            self._purge_if_expired(key, now)
            entry = self._data.get(key)
            if entry is None:
                return None
            return json.loads(entry[0])

    def set_json(self, key: str, value: Any, ttl_seconds: int = 30) -> None:
        """Serialize and store a JSON payload with TTL."""
        now = time.monotonic()
        with self._lock:
            self._data[key] = (json.dumps(value), now + ttl_seconds)

    def delete_prefix(self, prefix: str) -> int:
        """Delete all cached keys starting with `prefix`."""
        with self._lock:
            keys = [k for k in self._data if k.startswith(prefix)]
            for k in keys:
                del self._data[k]
            return len(keys)

    def check_rate_limit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Return True if request is within `limit` for the current window."""
        now = time.monotonic()
        with self._lock:
            self._purge_if_expired(key, now)
            entry = self._data.get(key)
            if entry is None:
                self._data[key] = ("1", now + window_seconds)
                return True
            count = int(entry[0]) + 1
            self._data[key] = (str(count), entry[1])
            return count <= limit

    def ping(self) -> bool:
        """Return True (in-memory store is always reachable)."""
        return True


class RedisStore:
    """Production Redis store backing cooldown locks, cache-aside, and rate limiting."""

    def __init__(self, url: str) -> None:
        self._client = redis.Redis.from_url(url, decode_responses=True)

    def acquire_cooldown(self, camera_id: int, rule_type: str, ttl_seconds: int = 120) -> bool:
        """Atomically acquire a per-camera cooldown lock (`SET NX EX`)."""
        key = f"cooldown:{camera_id}:{rule_type}"
        acquired = self._client.set(key, "1", nx=True, ex=ttl_seconds)
        return bool(acquired)

    def get_json(self, key: str) -> Any | None:
        """Read and deserialize a cached JSON payload if present."""
        raw = self._client.get(key)
        if raw is None:
            return None
        return json.loads(str(raw))

    def set_json(self, key: str, value: Any, ttl_seconds: int = 30) -> None:
        """Serialize and store a JSON payload with TTL."""
        self._client.set(key, json.dumps(value), ex=ttl_seconds)

    def delete_prefix(self, prefix: str) -> int:
        """Delete all cached keys matching `prefix*`."""
        keys = list(self._client.scan_iter(match=f"{prefix}*"))
        if not keys:
            return 0
        return int(self._client.delete(*keys))

    def check_rate_limit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Increment a rate-limit counter and return True if within `limit`."""
        count = int(self._client.incr(key))
        if count == 1:
            self._client.expire(key, window_seconds)
        return count <= limit

    def ping(self) -> bool:
        """Return True if Redis responds to PING."""
        return bool(self._client.ping())
