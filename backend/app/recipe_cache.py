"""E20-03: rate limiting and caching for recipe services (Mealie, Cookidoo). Results are cached per household for
15 minutes; a refresh is allowed at most once a minute; after a failure the service is left alone for 2 minutes.
Cookidoo is an unofficial (reverse-engineered) API, so it is used gently and only after the owner says OK."""
import threading
import time
from typing import Any, Callable

TTL_S = 15 * 60
MIN_REFRESH_S = 60
FAIL_BACKOFF_S = 120
_lock = threading.Lock()
_cache: dict[tuple, dict] = {}


def clear(prefix: tuple | None = None) -> None:
    with _lock:
        for k in [k for k in _cache if prefix is None or k[:len(prefix)] == prefix]:
            del _cache[k]


def get(key: tuple, fetch: Callable[[], Any], refresh: bool = False, now: float | None = None) -> tuple[Any, float, str | None]:
    """Returns (value, fetched_at, note). Raises the fetch error only when there is nothing cached to fall back on."""
    now = time.time() if now is None else now
    with _lock:
        hit = _cache.get(key)
    if hit:
        age = now - hit["at"]
        if hit.get("error") is not None and age < FAIL_BACKOFF_S:
            if hit.get("value") is not None:
                return hit["value"], hit["value_at"], "Showing the last plan: the service didn't answer just now."
            raise hit["error"]
        if hit.get("value") is not None and hit.get("error") is None:
            if not refresh and age < TTL_S:
                return hit["value"], hit["at"], None
            if refresh and age < MIN_REFRESH_S:
                return hit["value"], hit["at"], "Updated less than a minute ago."
    try:
        value = fetch()
    except Exception as e:
        with _lock:
            prev = _cache.get(key) or {}
            _cache[key] = {"at": now, "error": e, "value": prev.get("value"), "value_at": prev.get("value_at", prev.get("at"))}
        if prev.get("value") is not None:
            return prev["value"], prev.get("value_at", prev["at"]), "Showing the last plan: the service didn't answer just now."
        raise
    with _lock:
        _cache[key] = {"at": now, "value": value, "value_at": now, "error": None}
    return value, now, None
