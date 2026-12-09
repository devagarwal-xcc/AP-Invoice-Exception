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


def record_failure(key: str) -> None:
    _recent(key).append(time.monotonic())


def reset(key: str | None = None) -> None:
    if key is None:
        _failures.clear()
    else:
        _failures.pop(key, None)
