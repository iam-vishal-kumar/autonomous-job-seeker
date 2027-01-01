"""Redis access: rate limits, distributed locks and short-lived OAuth state."""

import logging
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

import redis

from app.core.config import get_settings

log = logging.getLogger(__name__)

_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5
    )


class LockNotAcquired(Exception):
    pass


@contextmanager
def distributed_lock(name: str, ttl_seconds: int) -> Iterator[None]:
    """Hold `name` across all processes. Raises LockNotAcquired when someone else has it."""
    client = get_redis()
    key, token = f"lock:{name}", secrets.token_hex(16)
    if not client.set(key, token, nx=True, ex=ttl_seconds):
        raise LockNotAcquired(name)
    try:
        yield
    finally:
        try:
            client.eval(_RELEASE, 1, key, token)
        except redis.RedisError:
            log.warning("could not release lock %s; it expires on its own", name)


_local: dict[str, tuple[int, int]] = {}
_local_guard = threading.Lock()


def hit_rate_limit(bucket: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
    """Count one hit. Returns (allowed, seconds until the window resets).

    If Redis is down the count falls back to this process, so login stays throttled.
    """
    window = int(time.time()) // window_seconds
    reset = window_seconds - int(time.time()) % window_seconds
    key = f"rl:{bucket}:{window}"
    try:
        pipe = get_redis().pipeline()
        pipe.incr(key)
        pipe.expire(key, window_seconds + 5)
        count = int(pipe.execute()[0])
    except redis.RedisError:
        with _local_guard:
            if len(_local) > 10_000:
                _local.clear()
            seen_window, count = _local.get(bucket, (window, 0))
            count = count + 1 if seen_window == window else 1
            _local[bucket] = (window, count)
    return count <= limit, reset
