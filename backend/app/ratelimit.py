"""Sign-in lockout: too many failures for one email+client within the window locks it for a while.
In-memory (per process). Move to Redis/Postgres if the API runs as several processes."""
import time
from collections import defaultdict

from .config import settings

_failures: dict[str, list[float]] = defaultdict(list)


def _recent(key: str) -> list[float]:
    cutoff = time.monotonic() - settings.login_lockout_minutes * 60
    _failures[key] = [t for t in _failures[key] if t > cutoff]
    return _failures[key]


def retry_after(key: str) -> int:
    """Seconds until the key may try again, 0 if not locked."""
    hits = _recent(key)
    if len(hits) < settings.login_max_failures:
        return 0
    return max(1, int(hits[0] + settings.login_lockout_minutes * 60 - time.monotonic()))


def record_failure(key: str) -> int:
    """Count a failed attempt; returns how many are inside the window now."""
    hits = _recent(key)
    hits.append(time.monotonic())
    return len(hits)


_hits: dict[str, list[float]] = defaultdict(list)


def allow(key: str, limit: int, window_seconds: float) -> bool:
    """Sliding-window counter: True (and counts the call) while fewer than `limit` calls happened in the window."""
    now = time.monotonic()
    _hits[key] = [t for t in _hits[key] if t > now - window_seconds]
    if len(_hits[key]) >= limit:
        return False
    _hits[key].append(now)
    return True


def reset(key: str | None = None) -> None:
    if key is None:
        _failures.clear()
        _hits.clear()
    else:
        _failures.pop(key, None)
