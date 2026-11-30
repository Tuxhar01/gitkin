"""Per-provider cooldown state and rate-limit hint parsing.

No network calls. State is guarded by one ``threading.Lock``; critical
sections are short and never await, so asyncio tasks and threads can share
one instance.
"""

from __future__ import annotations

import math
import re
import threading
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Mapping

import openai

ROLES = ("primary", "fallback")

KIND_RATE_LIMITED = "rate_limited"
KIND_QUOTA = "quota_exhausted"
KIND_UNAVAILABLE = "unavailable"
KIND_TIMEOUT = "timeout"
KIND_CONNECTION = "connection"
KIND_NON_TRANSIENT = "non_transient"

DEFAULT_COOLDOWN_S = 30.0
SHORT_THROTTLE_CAP_S = 120.0
QUOTA_CAP_S = 3600.0

_HINT_HEADERS = ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens")

_NUM = r"(\d+(?:\.\d+)?)"
_DURATION_RE = re.compile(
    rf"^(?:{_NUM}h)?(?:{_NUM}m(?!s))?(?:{_NUM}s)?(?:{_NUM}ms)?$"
)
_DAILY_RE = re.compile(r"\b(per day|daily|\bTPD\b|\bRPD\b)", re.IGNORECASE)


def _finite_nonneg(x: float) -> float | None:
    return x if math.isfinite(x) and x >= 0 else None


def parse_reset_duration(value: str | None) -> float | None:
    """Parse Groq-style durations: ``1h2m3s``, ``2m59.56s``, ``7.66s``, ``450ms``."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None
    m = _DURATION_RE.match(text)
    if not m or not any(m.groups()):
        return None
    h, mi, s, ms = (float(g) if g else 0.0 for g in m.groups())
    return _finite_nonneg(h * 3600 + mi * 60 + s + ms / 1000.0)


def parse_retry_after(
    value: str | None, now: Callable[[], float] = time.time
) -> float | None:
    """Parse ``Retry-After``: integer or decimal seconds, or an HTTP-date.

    HTTP-dates become a delta from wall time (``now``), floored at zero.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return _finite_nonneg(float(text))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, dt.timestamp() - now())


def _headers_of(source: Any) -> Mapping[str, str] | None:
    if source is None:
        return None
    response = getattr(source, "response", None)
    if response is not None and hasattr(response, "headers"):
        return response.headers
    if hasattr(source, "get"):
        return source
    return None


def extract_hint(source: Any, now: Callable[[], float] = time.time) -> float | None:
    """Largest parsed duration across the reset-hint headers, or None.

    ``source`` is a headers mapping or an openai ``APIStatusError``.
    """
    headers = _headers_of(source)
    if headers is None:
        return None
    best: float | None = None
    for name in _HINT_HEADERS:
        try:
            raw = headers.get(name)
        except Exception:
            raw = None
        if raw is None:
            continue
        if name == "retry-after":
            parsed = parse_retry_after(raw, now)
        else:
            parsed = parse_reset_duration(raw)
            if parsed is None:
                parsed = parse_retry_after(raw, now)
        if parsed is not None and (best is None or parsed > best):
            best = parsed
    return best


def classify(error: BaseException, now: Callable[[], float] = time.time) -> str:
    """Return the failure kind for a provider error."""
    if isinstance(error, openai.APITimeoutError):
        return KIND_TIMEOUT
    if isinstance(error, openai.APIConnectionError):
        return KIND_CONNECTION
    if isinstance(error, openai.APIStatusError):
        status = getattr(error, "status_code", None)
        if status == 429:
            hint = extract_hint(error, now)
            if (hint is not None and hint > SHORT_THROTTLE_CAP_S) or _DAILY_RE.search(
                str(getattr(error, "message", "") or error)
            ):
                return KIND_QUOTA
            return KIND_RATE_LIMITED
        if status == 503:
            return KIND_UNAVAILABLE
    return KIND_NON_TRANSIENT


def cooldown_seconds(kind: str, hint_seconds: float | None) -> float:
    """Cooldown for a failure kind and optional hint. Zero for non-transient kinds."""
    if kind == KIND_NON_TRANSIENT:
        return 0.0
    if kind == KIND_QUOTA:
        cap = QUOTA_CAP_S
    elif kind in (KIND_RATE_LIMITED, KIND_UNAVAILABLE, KIND_TIMEOUT, KIND_CONNECTION):
        cap = SHORT_THROTTLE_CAP_S
    else:
        return 0.0
    if hint_seconds is None or not math.isfinite(hint_seconds) or hint_seconds < 0:
        return DEFAULT_COOLDOWN_S
    return min(float(hint_seconds), cap)


class ProviderHealth:
    """Cooldown end times per provider role."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._until: dict[str, float] = {}
        self._kind: dict[str, str] = {}

    def record_failure(
        self, role: str, kind: str, hint_seconds: float | None = None
    ) -> float:
        """Start a cooldown. Returns the seconds applied (0 for non-transient)."""
        seconds = cooldown_seconds(kind, hint_seconds)
        if seconds <= 0:
            return 0.0
        with self._lock:
            self._until[role] = self._clock() + seconds
            self._kind[role] = kind
        return seconds

    def record_success(self, role: str) -> None:
        with self._lock:
            self._until.pop(role, None)
            self._kind.pop(role, None)

    def last_kind(self, role: str) -> str | None:
        """Failure kind that started the current cooldown of *role*, if any."""
        with self._lock:
            return self._kind.get(role)

    def reset(self) -> None:
        """Clear all cooldown state (used to isolate tests)."""
        with self._lock:
            self._until.clear()
            self._kind.clear()

    def remaining(self, role: str) -> float:
        with self._lock:
            end = self._until.get(role)
            now = self._clock()
        if end is None:
            return 0.0
        return max(0.0, end - now)

    def soonest_reset(self) -> float:
        """Smallest remaining cooldown among roles in cooldown, 0 if none."""
        with self._lock:
            ends = list(self._until.values())
            now = self._clock()
        left = [e - now for e in ends if e - now > 0]
        return min(left) if left else 0.0


_SHARED = ProviderHealth()


def shared_health() -> ProviderHealth:
    """Process-wide instance, so a cooldown holds across requests and engines."""
    return _SHARED
