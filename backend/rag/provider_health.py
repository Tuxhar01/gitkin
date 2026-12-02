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
KIND_INVALID_OUTPUT = "invalid_output"
INVALID_OUTPUT_STEPS_S = (5.0, 15.0, 45.0)

DEFAULT_COOLDOWN_S = 30.0
SHORT_THROTTLE_CAP_S = 120.0
QUOTA_CAP_S = 3600.0
# Chain mode: cooldown of a provider that returned a non-transient error (400, 402, 404, 422 ...),
# and the longer one for credential and permission errors (401, 403) and billing (402).
DISABLED_COOLDOWN_S = 600.0
DISABLED_STRONG_COOLDOWN_S = 3600.0
DISABLED_STRONG_STATUSES = (401, 402, 403)


def disabled_cooldown_seconds(status: int | None) -> float:
    return DISABLED_STRONG_COOLDOWN_S if status in DISABLED_STRONG_STATUSES else DISABLED_COOLDOWN_S

_HINT_HEADERS = ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens")

_NUM = r"(\d+(?:\.\d+)?)"
_DURATION_RE = re.compile(
    rf"^(?:{_NUM}h)?(?:{_NUM}m(?!s))?(?:{_NUM}s)?(?:{_NUM}ms)?$"
)
_DAILY_RE = re.compile(r"\b(per day|daily|\bTPD\b|\bRPD\b)", re.IGNORECASE)


def is_daily_limit_message(message: str | None) -> bool:
    """True when an error message names a daily limit (TPD, RPD, "per day" or daily)."""
    return isinstance(message, str) and _DAILY_RE.search(message) is not None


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


_TOKENS_MARK_RE = re.compile(r"\b(?:TPM|TPD)\b|\btokens per\b", re.IGNORECASE)
_REQUESTS_MARK_RE = re.compile(r"\b(?:RPM|RPD)\b|\brequests per\b", re.IGNORECASE)
_TOKENS_WORD_RE = re.compile(r"\btokens?\b", re.IGNORECASE)
_REQUESTS_WORD_RE = re.compile(r"\brequests?\b", re.IGNORECASE)
_REQUESTED_RE = re.compile(r"\bRequested\s+(\d+)", re.IGNORECASE)
_TRY_AGAIN_RE = re.compile(r"try again in\s+((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)", re.IGNORECASE)


def parse_message_duration(message: str | None) -> float | None:
    """Duration from a provider message such as ``try again in 12.2s`` or ``try again in 1m30.5s``."""
    if not isinstance(message, str):
        return None
    m = _TRY_AGAIN_RE.search(message)
    return parse_reset_duration(m.group(1)) if m else None


def _header_get(headers: Any, name: str) -> str | None:
    try:
        raw = headers.get(name)
    except Exception:
        return None
    return None if raw is None else str(raw)


def _exhausted_dimension(headers: Any, message: str) -> str | None:
    """``tokens``, ``requests`` or None: the rate-limit dimension the 429 reports as hit.

    Order: remaining-tokens is 0 or below the message's "Requested N"; remaining-requests is 0; the
    message names the limit (TPM/TPD or RPM/RPD, "tokens per" or "requests per"); then any bare
    mention of tokens, then of requests."""
    rem_tokens = _count(_header_get(headers, "x-ratelimit-remaining-tokens"))
    rem_requests = _count(_header_get(headers, "x-ratelimit-remaining-requests"))
    need_match = _REQUESTED_RE.search(message)
    need = int(need_match.group(1)) if need_match else None
    if rem_tokens is not None and (rem_tokens == 0 or (need is not None and rem_tokens < need)):
        return TOKENS
    if rem_requests is not None and rem_requests == 0:
        return REQUESTS
    if _TOKENS_MARK_RE.search(message):
        return TOKENS
    if _REQUESTS_MARK_RE.search(message):
        return REQUESTS
    if _TOKENS_WORD_RE.search(message):
        return TOKENS
    if _REQUESTS_WORD_RE.search(message):
        return REQUESTS
    return None


def select_rate_limit_hint(source: Any, message: str | None = None,
                           now: Callable[[], float] = time.time) -> float | None:
    """The reset hint for a 429, taken from the limit that was actually hit.

    Order: (a) ``retry-after`` when parseable; (b) the reset header of the exhausted dimension;
    (c) a "try again in Xs" duration in *message*; (d) the smallest parseable reset header.
    It never takes the maximum across the request and token buckets. ``source`` is a headers
    mapping or an openai ``APIStatusError``."""
    headers = _headers_of(source)
    text = message if isinstance(message, str) else ""
    if headers is not None:
        retry_after = parse_retry_after(_header_get(headers, "retry-after"), now)
        if retry_after is not None:
            return retry_after
        resets: dict[str, float | None] = {}
        for dim in (TOKENS, REQUESTS):
            raw = _header_get(headers, f"x-ratelimit-reset-{dim}")
            value = parse_reset_duration(raw)
            resets[dim] = value if value is not None else parse_retry_after(raw, now)
        dim = _exhausted_dimension(headers, text)
        if dim is not None and resets.get(dim) is not None:
            return resets[dim]
    else:
        resets = {}
    from_message = parse_message_duration(text)
    if from_message is not None:
        return from_message
    available = [v for v in resets.values() if v is not None]
    return min(available) if available else None


def _error_message(error: BaseException) -> str:
    return str(getattr(error, "message", "") or error)


def failure_hint(error: BaseException, now: Callable[[], float] = time.time) -> float | None:
    """The cooldown hint for a provider error: the selected hint for a 429, ``extract_hint`` otherwise."""
    if isinstance(error, openai.APIStatusError) and getattr(error, "status_code", None) == 429:
        return select_rate_limit_hint(error, _error_message(error), now)
    return extract_hint(error, now)


def classify(error: BaseException, now: Callable[[], float] = time.time) -> str:
    """Return the failure kind for a provider error."""
    if isinstance(error, openai.APITimeoutError):
        return KIND_TIMEOUT
    if isinstance(error, openai.APIConnectionError):
        return KIND_CONNECTION
    if isinstance(error, openai.APIStatusError):
        status = getattr(error, "status_code", None)
        if status == 429:
            hint = failure_hint(error, now)
            if (hint is not None and hint > SHORT_THROTTLE_CAP_S) or is_daily_limit_message(
                _error_message(error)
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


# ---------------------------------------------------------------------------
# Token quota: header parsing, estimate and the preflight decision
# ---------------------------------------------------------------------------

ZERO_HINT_COOLDOWN_S = 1.0
MAX_PREFLIGHT_WAIT_S = 20.0
# The primary is skipped only when the estimate exceeds the refilled remaining by more than this share.
SHORTFALL_MARGIN = 0.15
# Cooldown of the n-th consecutive transient failure of one provider (the last step is the cap).
ESCALATION_STEPS_S = (30.0, 60.0, 120.0, 240.0, 600.0)

# Prompt estimate: chars/4 times 1.05. Measured on this repo's code and prose with tiktoken
# o200k_base, the text runs about 3.8 to 3.97 chars/token, so plain chars/4 under-counts by about
# 3%; offline estimates ran 0.96 to 0.99 of the live prompt_tokens. 1.05 covers that gap.
CHARS_PER_TOKEN = 4.0
ESTIMATE_CALIBRATION = 1.05
PER_MESSAGE_OVERHEAD_TOKENS = 4

# Completion tokens expected when LLM_MAX_OUTPUT_TOKENS is unset. The Phase 9 profile measured a
# mean of 654 and a maximum of 1880 completion tokens (reasoning included). 1200 is above the mean
# and below the maximum: high enough to rarely under-count, low enough not to skip calls for nothing.
DEFAULT_EXPECTED_COMPLETION_TOKENS = 1200

TOKENS = "tokens"
REQUESTS = "requests"

DECISION_CALL = "call"
DECISION_WAIT = "wait"
DECISION_FALLBACK = "fallback"
DECISION_REJECT = "reject"


def approx_tokens(messages: Any) -> int:
    """Deterministic prompt-token estimate for chat *messages* (see the constants above)."""
    chars = 0
    count = 0
    for m in messages or []:
        content = m.get("content") if isinstance(m, Mapping) else None
        chars += len(content) if isinstance(content, str) else 0
        count += 1
    return math.ceil(chars / CHARS_PER_TOKEN * ESTIMATE_CALIBRATION) + PER_MESSAGE_OVERHEAD_TOKENS * count


def expected_completion_tokens(limit: Any = None) -> int:
    """LLM_MAX_OUTPUT_TOKENS when set to a positive int, else the profiled default."""
    if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
        return limit
    return DEFAULT_EXPECTED_COMPLETION_TOKENS


def _header(headers: Any, name: str) -> str | None:
    if headers is None or not hasattr(headers, "get"):
        return None
    for key in (name, name.title()):
        try:
            value = headers.get(key)
        except Exception:
            value = None
        if value is not None:
            return value if isinstance(value, str) else str(value)
    return None


def _count(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        number = float(value.strip())
    except ValueError:
        return None
    return int(number) if math.isfinite(number) and number >= 0 else None


def parse_quota_headers(headers: Any, dimension: str = TOKENS
                        ) -> tuple[int | None, int | None, float | None]:
    """``(limit, remaining, reset_seconds)`` from ``x-ratelimit-{limit,remaining,reset}-<dimension>``.

    Each element is None when its header is missing or unparseable."""
    limit = _count(_header(headers, f"x-ratelimit-limit-{dimension}"))
    remaining = _count(_header(headers, f"x-ratelimit-remaining-{dimension}"))
    reset = parse_reset_duration(_header(headers, f"x-ratelimit-reset-{dimension}"))
    return limit, remaining, reset


def escalated_cooldown(streak: int) -> float:
    """Breaker step for the *streak*-th consecutive failure: 30, 60, 120, 240, then 600 s (cap)."""
    return ESCALATION_STEPS_S[min(max(streak, 1), len(ESCALATION_STEPS_S)) - 1]


def preflight_verdict(refilled: float | None, reset_in: float | None, estimate: int,
                      fallback_ready: bool) -> tuple[str, int, str]:
    """Call-first preflight for a primary that is NOT in a 429 cooldown.

    Returns ``(decision, retry_after_seconds, reason)``. *refilled* is the refilled remaining tokens and
    *reset_in* the seconds until the window is full again (None when there is no live window). The
    primary is skipped only when the estimate exceeds *refilled* by more than ``SHORTFALL_MARGIN``;
    then ``fallback`` if the fallback is ready, ``wait`` if the reset is at most 20 s away, else ``call``.
    Without a ready fallback the primary is never rejected on the estimate alone."""
    if refilled is None or reset_in is None:
        return DECISION_CALL, 0, "no_window"
    if estimate <= refilled * (1.0 + SHORTFALL_MARGIN):
        return DECISION_CALL, 0, "within_margin"
    retry = max(1, math.ceil(reset_in))
    if fallback_ready:
        return DECISION_FALLBACK, retry, "over_margin_fallback_ready"
    if reset_in <= MAX_PREFLIGHT_WAIT_S:
        return DECISION_WAIT, retry, "over_margin_wait"
    return DECISION_CALL, 0, "over_margin_reset_too_long"


def preflight_decision(refilled: float | None, reset_in: float | None, estimate: int,
                       fallback_ready: bool) -> tuple[str, int]:
    """``(decision, retry_after_seconds)`` of :func:`preflight_verdict`."""
    decision, retry, _ = preflight_verdict(refilled, reset_in, estimate, fallback_ready)
    return decision, retry

class ProviderHealth:
    """Cooldown end times and token-quota windows per provider role."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._until: dict[str, float] = {}
        self._kind: dict[str, str] = {}
        # (role, dimension) -> (limit, remaining, reset deadline on the injected clock)
        # Entry: (limit, remaining, reset deadline, reset_total, time recorded), all on the injected clock.
        self._quota: dict[tuple[str, str], tuple[int | None, int, float, float, float]] = {}
        # Consecutive transient failures per role since its last success (the breaker).
        self._streak: dict[str, int] = {}
        # Same, but counting only failures without a usable rate-limit hint. It drives the breaker
        # escalation and is_ready(), so a short hinted 429 does not keep a provider "not ready".
        self._breaker: dict[str, int] = {}
        # Consecutive invalid structured outputs per role (Phase 11).
        self._invalid: dict[str, int] = {}

    def update_quota(self, role: str, limit: int | None, remaining: int | None,
                     reset_seconds: float | None, dimension: str = TOKENS) -> bool:
        """Store the latest window. A missing or invalid *remaining* or *reset_seconds* leaves the
        state unchanged and returns False."""
        if (remaining is None or reset_seconds is None or remaining < 0
                or not math.isfinite(reset_seconds) or reset_seconds < 0):
            return False
        if limit is not None and limit < 0:
            limit = None
        with self._lock:
            now = self._clock()
            self._quota[(role, dimension)] = (limit, int(remaining), now + reset_seconds, float(reset_seconds), now)
        return True

    def update_quota_from_headers(self, role: str, headers: Any) -> None:
        """Update the token and request windows from a response's rate-limit headers."""
        for dim in (TOKENS, REQUESTS):
            self.update_quota(role, *parse_quota_headers(headers, dim), dimension=dim)

    def _live_quota(self, role: str, dimension: str) -> tuple[int | None, int, float, float, float] | None:
        with self._lock:
            entry = self._quota.get((role, dimension))
            now = self._clock()
        if entry is None or entry[2] <= now:
            return None
        return entry

    def quota_remaining(self, role: str, dimension: str = TOKENS) -> int | None:
        """Remaining count of the live window, or None when never seen or already reset."""
        entry = self._live_quota(role, dimension)
        return None if entry is None else entry[1]

    def refilled_remaining(self, role: str, dimension: str = TOKENS) -> float | None:
        """Estimated remaining count now, assuming a linear refill since the window was recorded:
        ``min(limit, remaining + (limit - remaining) * elapsed / reset_total)``. The last snapshot is
        returned when the limit is unknown. None when there is no live window."""
        entry = self._live_quota(role, dimension)
        if entry is None:
            return None
        limit, remaining, _deadline, total, recorded = entry
        if limit is None or total <= 0:
            return float(remaining)
        with self._lock:
            now = self._clock()
        elapsed = max(0.0, now - recorded)
        return float(min(limit, remaining + max(0, limit - remaining) * min(elapsed, total) / total)
                     if remaining <= limit else limit)

    def quota_limit(self, role: str, dimension: str = TOKENS) -> int | None:
        entry = self._live_quota(role, dimension)
        return None if entry is None else entry[0]

    def quota_reset_in(self, role: str, dimension: str = TOKENS) -> float | None:
        """Seconds until the live window resets, or None when there is no live window."""
        entry = self._live_quota(role, dimension)
        if entry is None:
            return None
        with self._lock:
            now = self._clock()
        return max(0.0, entry[2] - now)

    def clear_quota(self, role: str) -> None:
        with self._lock:
            for key in [k for k in self._quota if k[0] == role]:
                del self._quota[key]

    def record_failure(
        self, role: str, kind: str, hint_seconds: float | None = None
    ) -> float:
        """Start a cooldown. Returns the seconds applied (0 for non-transient)."""
        seconds = cooldown_seconds(kind, hint_seconds)  # the first failure of a streak keeps this value
        if kind == KIND_RATE_LIMITED and hint_seconds == 0:
            # A reset hint of exactly 0 still means "rate limited". A 1 s floor keeps the cooldown and
            # the failure kind recorded, so the final error stays a 429 instead of falling to 503.
            seconds = ZERO_HINT_COOLDOWN_S
        if kind == KIND_NON_TRANSIENT:
            return 0.0
        # A rate limit carrying a usable provider reset hint is authoritative: the cooldown is the
        # clamped hint, and neither it nor the later is_ready() check lets the breaker lengthen it.
        hinted = (kind == KIND_RATE_LIMITED and hint_seconds is not None
                  and math.isfinite(hint_seconds) and hint_seconds >= 0)
        with self._lock:
            self._streak[role] = self._streak.get(role, 0) + 1  # telemetry: every transient failure
            if hinted:
                breaker = self._breaker.get(role, 0)
            else:
                breaker = self._breaker.get(role, 0) + 1
                self._breaker[role] = breaker
                if breaker > 1:
                    # Circuit breaker: from the second consecutive unhinted failure the cooldown
                    # escalates, and a longer provider hint (already in *seconds*) still wins.
                    seconds = max(seconds, escalated_cooldown(breaker))
            if seconds > 0:  # a transient failure with a zero hint still counts toward the streak
                self._until[role] = self._clock() + seconds
                self._kind[role] = kind
        return seconds

    def failure_streak(self, role: str) -> int:
        """Consecutive transient failures of *role* since its last success."""
        with self._lock:
            return self._streak.get(role, 0)

    def is_ready(self, role: str) -> bool:
        """True when *role* is not cooling down and has no unhinted failure streak (repeated 503,
        timeout, connection or hintless 429). Hinted 429s count only toward ``failure_streak``."""
        with self._lock:
            end = self._until.get(role)
            streak = self._breaker.get(role, 0)
            now = self._clock()
        return streak == 0 and (end is None or end <= now)

    def record_success(self, role: str) -> None:
        with self._lock:
            self._until.pop(role, None)
            self._kind.pop(role, None)
            self._streak.pop(role, None)
            self._breaker.pop(role, None)
            self._invalid.pop(role, None)

    def last_kind(self, role: str) -> str | None:
        """Failure kind that started the current cooldown of *role*, if any."""
        with self._lock:
            return self._kind.get(role)

    def last_failure_kind(self, role: str) -> str | None:
        """Kind of the last transient failure of *role* since its last success, or None."""
        return self.last_kind(role)

    def reset(self) -> None:
        """Clear all cooldown and quota state (used to isolate tests)."""
        with self._lock:
            self._until.clear()
            self._kind.clear()
            self._quota.clear()
            self._streak.clear()
            self._breaker.clear()
            self._invalid.clear()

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


    # ----- Phase 11: invalid structured output and the chain helpers -----

    def record_invalid_output(self, role: str) -> float:
        """Cool *role* down after output that is not valid structured output.

        The cooldown grows with consecutive invalid outputs: 5, 15, then 45 s. It does not touch the
        transport breaker, so the provider is tried again as soon as the cooldown ends."""
        with self._lock:
            count = self._invalid.get(role, 0) + 1
            self._invalid[role] = count
            seconds = INVALID_OUTPUT_STEPS_S[min(count, len(INVALID_OUTPUT_STEPS_S)) - 1]
            self._until[role] = self._clock() + seconds
            self._kind[role] = KIND_INVALID_OUTPUT
        return seconds

    def record_disabled(self, role: str, seconds: float) -> float:
        """Take *role* out of rotation for a long, bounded time after a non-transient error
        (auth, config, billing or parameter). The transient streak and breaker are untouched."""
        seconds = float(seconds) if math.isfinite(seconds) and seconds > 0 else DISABLED_COOLDOWN_S
        seconds = min(seconds, DISABLED_STRONG_COOLDOWN_S)
        with self._lock:
            self._until[role] = self._clock() + seconds
            self._kind[role] = KIND_NON_TRANSIENT
        return seconds

    def soonest_retry_after(self, roles) -> float:
        """Smallest remaining cooldown among *roles* that are cooling down, 0 if none.

        Providers disabled by a non-transient error count only when no other provider is cooling down."""
        roles = list(roles)
        transient = [r for r in (self.remaining(x) for x in roles
                                 if self.last_kind(x) != KIND_NON_TRANSIENT) if r > 0]
        if transient:
            return min(transient)
        left = [r for r in (self.remaining(x) for x in roles) if r > 0]
        return min(left) if left else 0.0


# Providers are keyed by Provider_Id. The Legacy_Mode role names are aliases of the legacy ids, so state
# recorded under "primary" is the state of "groq_120b" and the other way round.
ROLE_ALIASES = {"primary": "groq_120b", "fallback": "gemini"}


def _with_alias(fn):
    def wrapper(self, role, *args, **kwargs):
        return fn(self, ROLE_ALIASES.get(role, role), *args, **kwargs)
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


for _name in ("update_quota", "update_quota_from_headers", "_live_quota", "quota_remaining",
              "refilled_remaining", "quota_limit", "quota_reset_in", "clear_quota", "record_failure",
              "failure_streak", "is_ready", "record_success", "last_kind", "last_failure_kind",
              "remaining", "record_invalid_output", "record_disabled"):
    setattr(ProviderHealth, _name, _with_alias(getattr(ProviderHealth, _name)))
del _name

_SHARED = ProviderHealth()


def shared_health() -> ProviderHealth:
    """Process-wide instance, so a cooldown holds across requests and engines."""
    return _SHARED
