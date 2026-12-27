# backend/utils/ttl_cache.py
"""A small in-process cache with a time limit, for expensive read-only views.

Used for the dashboard overview, which every user opens and which costs
about 30 queries: under load (Phase 6 load test, 50 concurrent users) it was
the one page whose p95 went above 2 s. Each gunicorn worker keeps its own
copy, so figures can be up to `seconds` old. Only cache results that every
caller may see (the overview is organization-wide and needs an
organization-wide scope).
"""
import threading
import time

_entries = {}
_lock = threading.Lock()


def cached(key, seconds, compute):
    """compute() once per `seconds` for `key`; seconds <= 0 disables the cache."""
    if not seconds or seconds <= 0:
        return compute()
    now = time.monotonic()
    with _lock:
        hit = _entries.get(key)
        if hit and hit[0] > now:
            return hit[1]
    value = compute()
    with _lock:
        _entries[key] = (now + seconds, value)
        if len(_entries) > 256:  # bounded: drop expired entries
            for stale in [k for k, (expires, _) in _entries.items() if expires <= now]:
                _entries.pop(stale, None)
    return value


def clear():
    with _lock:
        _entries.clear()
