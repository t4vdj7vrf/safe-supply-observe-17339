"""Redis cache for processed supply summaries and order indexes.

When REDIS_HOST is present in the environment this module talks to a
real Redis server over TCP through the pinned redis client: ping for
health, setex for summary payloads with a bounded lifetime, get for
read back, delete for invalidation, and sadd for the per run order
index. Every helper that opens a client closes it in a finally block,
so a failed command cannot leak a connection into the next batch.

When REDIS_HOST is absent, an in process mapping honours the same
contract so offline unit work exercises identical call sites. The
fallback is selected only by the missing environment variable, never
by a failed live connection: a configured server that refuses a
command raises, which keeps failure isolation honest in deployment.
"""

import json
import os
import time

import redis

from .errors import StorageError

SUMMARY_TTL_SEC = 3600
KEY_PREFIX = "supply-observe"


def summary_key(name):
    """Cache key for one named processed summary."""
    return "%s:summary:%s" % (KEY_PREFIX, name)


def order_index_key(name):
    """Cache key for the order index of one named run."""
    return "%s:orders:%s" % (KEY_PREFIX, name)


class RedisCache:
    """Summary cache backed by Redis, or by memory when unconfigured."""

    def __init__(self, host=None, port=6379, db=0, client=None):
        self._host = host
        self._port = int(port)
        self._db = int(db)
        self._client = client
        self._memory = {}
        self._memory_sets = {}
        self._memory_expiry = {}

    @classmethod
    def from_env(cls, environ=None):
        """Build from REDIS_HOST and friends, or return memory mode."""
        env = os.environ if environ is None else environ
        host = env.get("REDIS_HOST") or None
        if host is None:
            return cls()
        return cls(
            host=host,
            port=int(env.get("REDIS_PORT") or 6379),
            db=int(env.get("REDIS_DB") or 0),
        )

    @property
    def live(self):
        """True when a real Redis server is configured."""
        return self._host is not None or self._client is not None

    def _connect(self):
        if self._client is not None:
            return self._client, False
        client = redis.Redis(
            host=self._host,
            port=self._port,
            db=self._db,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
        )
        return client, True

    def ping(self):
        """True when the configured server answers, memory otherwise."""
        if not self.live:
            return True
        client, owned = self._connect()
        try:
            return bool(client.ping())
        finally:
            if owned:
                client.close()

    def setex(self, key, ttl_sec, value):
        """Store a string value with a bounded lifetime in seconds."""
        if int(ttl_sec) <= 0:
            raise StorageError("cache ttl must be positive")
        if not self.live:
            self._memory[key] = str(value)
            self._memory_expiry[key] = time.monotonic() + int(ttl_sec)
            return True
        client, owned = self._connect()
        try:
            return bool(client.setex(key, int(ttl_sec), str(value)))
        finally:
            if owned:
                client.close()

    def get(self, key):
        """Read a string value, or None when absent or expired."""
        if not self.live:
            expiry = self._memory_expiry.get(key)
            if expiry is not None and expiry < time.monotonic():
                self._memory.pop(key, None)
                self._memory_expiry.pop(key, None)
                return None
            return self._memory.get(key)
        client, owned = self._connect()
        try:
            return client.get(key)
        finally:
            if owned:
                client.close()

    def delete(self, *keys):
        """Remove keys and report how many were present."""
        if not keys:
            return 0
        if not self.live:
            removed = 0
            for key in keys:
                if self._memory.pop(key, None) is not None:
                    removed += 1
                if self._memory_sets.pop(key, None) is not None:
                    removed += 1
                self._memory_expiry.pop(key, None)
            return removed
        client, owned = self._connect()
        try:
            return int(client.delete(*keys))
        finally:
            if owned:
                client.close()

    def sadd(self, key, *members):
        """Add members to a set and report how many were new."""
        if not members:
            return 0
        if not self.live:
            bucket = self._memory_sets.setdefault(key, set())
            before = len(bucket)
            bucket.update(str(member) for member in members)
            return len(bucket) - before
        client, owned = self._connect()
        try:
            return int(client.sadd(key, *[str(member) for member in members]))
        finally:
            if owned:
                client.close()

    def smembers(self, key):
        """Sorted members of one set, empty when the key is absent."""
        if not self.live:
            return sorted(self._memory_sets.get(key, ()))
        client, owned = self._connect()
        try:
            return sorted(client.smembers(key))
        finally:
            if owned:
                client.close()

    def ttl(self, key):
        """Remaining lifetime in seconds, negative when unset."""
        if not self.live:
            expiry = self._memory_expiry.get(key)
            if expiry is None:
                return -1 if key in self._memory else -2
            return max(0, int(expiry - time.monotonic()))
        client, owned = self._connect()
        try:
            return int(client.ttl(key))
        finally:
            if owned:
                client.close()

    def store_summary(self, name, payload, ttl_sec=SUMMARY_TTL_SEC):
        """Cache one processed summary and index its order ids."""
        encoded = json.dumps(payload, sort_keys=True, default=str)
        self.setex(summary_key(name), ttl_sec, encoded)
        order_ids = payload.get("order_ids") or []
        if order_ids:
            self.sadd(order_index_key(name), *order_ids)
        return {
            "key": summary_key(name),
            "orders_key": order_index_key(name),
            "ttl_sec": int(ttl_sec),
            "live": self.live,
        }

    def load_summary(self, name):
        """Read back a cached summary mapping, or None."""
        raw = self.get(summary_key(name))
        if raw is None:
            return None
        return json.loads(raw)

    def invalidate(self, name):
        """Drop a cached summary and its order index together."""
        return self.delete(summary_key(name), order_index_key(name))

    def describe(self):
        """Operator readable summary of the cache configuration."""
        if self.live:
            return "redis://%s:%d/%d" % (self._host, self._port, self._db)
        return "memory cache (REDIS_HOST unset)"
