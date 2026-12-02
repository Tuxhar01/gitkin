"""Tests for rag.provider_health. No network.

# Validates: Requirements 34.1 - 34.13
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from email.utils import format_datetime

import httpx
import openai
import pytest
from hypothesis import given, settings, strategies as st

from rag import provider_health as ph
from rag.provider_health import (
    ProviderHealth,
    classify,
    cooldown_seconds,
    extract_hint,
    parse_reset_duration,
    parse_retry_after,
)

REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


def _status_error(status: int, headers: dict | None = None, message: str = "no"):
    cls = {
        400: openai.BadRequestError,
        401: openai.AuthenticationError,
        403: openai.PermissionDeniedError,
        404: openai.NotFoundError,
        422: openai.UnprocessableEntityError,
        429: openai.RateLimitError,
    }.get(status, openai.APIStatusError)
    response = httpx.Response(status, request=REQUEST, headers=headers or {})
    return cls(message, response=response, body=None)


class FakeClock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


# ---------------------------------------------------------------- parsers


@pytest.mark.parametrize(
    "text,expected",
    [
        ("59.56s", 59.56),
        ("7.66s", 7.66),
        ("2m59.56s", 179.56),
        ("1h2m3s", 3723.0),
        ("450ms", 0.45),
        ("5m", 300.0),
        ("0s", 0.0),
    ],
)
def test_parse_reset_duration_forms(text, expected):
    assert parse_reset_duration(text) == pytest.approx(expected, abs=1e-6)


@pytest.mark.parametrize("text", [None, "", "abc", "-5s", "1x", "s", "nans"])
def test_parse_reset_duration_rejects_garbage(text):
    assert parse_reset_duration(text) is None


def test_parse_retry_after_integer_and_decimal():
    assert parse_retry_after("30") == 30.0
    assert parse_retry_after("1.5") == 1.5
    assert parse_retry_after("-3") is None
    assert parse_retry_after("nan") is None
    assert parse_retry_after("inf") is None


def test_parse_retry_after_http_date():
    when = datetime(2030, 1, 1, 0, 1, 40, tzinfo=timezone.utc)
    header = format_datetime(when, usegmt=True)
    now = lambda: when.timestamp() - 100  # noqa: E731
    assert parse_retry_after(header, now) == pytest.approx(100.0)
    past = lambda: when.timestamp() + 50  # noqa: E731
    assert parse_retry_after(header, past) == 0.0


def test_parse_retry_after_garbage():
    assert parse_retry_after("not a date") is None
    assert parse_retry_after("") is None
    assert parse_retry_after(None) is None


# ------------------------------------------------------------- extract_hint


def test_extract_hint_takes_largest_from_exception_headers():
    err = _status_error(
        429,
        {
            "Retry-After": "10",
            "x-ratelimit-reset-requests": "2m59.56s",
            "x-ratelimit-reset-tokens": "7.66s",
        },
    )
    assert extract_hint(err) == pytest.approx(179.56)


def test_extract_hint_from_plain_mapping_and_missing():
    assert extract_hint({"retry-after": "5"}) == 5.0
    assert extract_hint({}) is None
    assert extract_hint(None) is None
    assert extract_hint({"retry-after": "garbage"}) is None


def test_extract_hint_ignores_unparseable_but_uses_others():
    assert extract_hint({"retry-after": "x", "x-ratelimit-reset-tokens": "3s"}) == 3.0


# ----------------------------------------------------------------- classify


def test_classify_429_short_and_quota():
    assert classify(_status_error(429)) == ph.KIND_RATE_LIMITED
    assert classify(_status_error(429, {"retry-after": "120"})) == ph.KIND_RATE_LIMITED
    assert classify(_status_error(429, {"retry-after": "121"})) == ph.KIND_QUOTA
    assert (
        classify(_status_error(429, {"x-ratelimit-reset-tokens": "1h2m3s"}))
        == ph.KIND_QUOTA
    )
    assert (
        classify(_status_error(429, message="Rate limit reached: tokens per day (TPD)"))
        == ph.KIND_QUOTA
    )


def test_classify_unavailable_timeout_connection():
    assert classify(_status_error(503)) == ph.KIND_UNAVAILABLE
    assert classify(openai.APITimeoutError(request=REQUEST)) == ph.KIND_TIMEOUT
    err = openai.APIConnectionError(message="reset", request=REQUEST)
    assert classify(err) == ph.KIND_CONNECTION


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_non_transient_never_cools_down(status):
    err = _status_error(status, {"retry-after": "60"})
    kind = classify(err)
    assert kind == ph.KIND_NON_TRANSIENT
    health = ProviderHealth(FakeClock())
    assert health.record_failure("primary", kind, extract_hint(err)) == 0.0
    assert health.remaining("primary") == 0.0
    assert health.soonest_reset() == 0.0


def test_classify_other_exceptions_non_transient():
    assert classify(ValueError("x")) == ph.KIND_NON_TRANSIENT


# ----------------------------------------------------------------- cooldowns


@pytest.mark.parametrize(
    "kind,hint,expected",
    [
        (ph.KIND_RATE_LIMITED, None, 30.0),
        (ph.KIND_RATE_LIMITED, 45.0, 45.0),
        (ph.KIND_RATE_LIMITED, 500.0, 120.0),
        (ph.KIND_UNAVAILABLE, None, 30.0),
        (ph.KIND_UNAVAILABLE, 900.0, 120.0),
        (ph.KIND_TIMEOUT, None, 30.0),
        (ph.KIND_CONNECTION, 5.0, 5.0),
        (ph.KIND_QUOTA, 1800.0, 1800.0),
        (ph.KIND_QUOTA, 99999.0, 3600.0),
        (ph.KIND_QUOTA, None, 30.0),
        (ph.KIND_NON_TRANSIENT, 10.0, 0.0),
    ],
)
def test_cooldown_seconds(kind, hint, expected):
    assert cooldown_seconds(kind, hint) == expected


def test_roles_are_independent_and_success_clears():
    clock = FakeClock()
    health = ProviderHealth(clock)
    health.record_failure("primary", ph.KIND_RATE_LIMITED, 60.0)
    assert health.remaining("primary") == 60.0
    assert health.remaining("fallback") == 0.0
    health.record_failure("fallback", ph.KIND_QUOTA, 1000.0)
    clock.t += 10
    assert health.remaining("primary") == 50.0
    assert health.soonest_reset() == 50.0
    health.record_success("primary")
    assert health.remaining("primary") == 0.0
    assert health.soonest_reset() == 990.0
    clock.t += 5000
    assert health.remaining("fallback") == 0.0
    assert health.soonest_reset() == 0.0


def test_default_clock_is_monotonic_and_usable():
    health = ProviderHealth()
    health.record_failure("primary", ph.KIND_TIMEOUT, None)
    assert 0 < health.remaining("primary") <= 30.0


# --------------------------------------------------------------- properties


def _fmt(total_ms: int, form: str) -> tuple[str, float]:
    secs = total_ms / 1000.0
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s = rem / 1000.0
    if form == "hms":
        return f"{h}h{m}m{s:.3f}s", secs
    if form == "ms":
        m_all = total_ms // 60_000
        return f"{m_all}m{(total_ms % 60_000) / 1000.0:.3f}s", secs
    return f"{secs:.3f}s", secs


# Feature: necrocommit, Property 19: Reset duration round trip
@settings(max_examples=100)
@given(
    total_ms=st.integers(min_value=0, max_value=24 * 3600 * 1000),
    form=st.sampled_from(["hms", "ms", "s"]),
)
def test_property_19_reset_duration_round_trip(total_ms, form):
    text, expected = _fmt(total_ms, form)
    parsed = parse_reset_duration(text)
    assert parsed is not None
    assert abs(parsed - expected) <= 0.01


_hints = st.one_of(
    st.none(),
    st.floats(min_value=-10, max_value=1e7),
    st.sampled_from([float("nan"), float("inf")]),
)


# Feature: necrocommit, Property 20: Cooldown bounds
@settings(max_examples=100)
@given(
    kind=st.sampled_from(
        [
            ph.KIND_RATE_LIMITED,
            ph.KIND_UNAVAILABLE,
            ph.KIND_TIMEOUT,
            ph.KIND_CONNECTION,
            ph.KIND_QUOTA,
        ]
    ),
    hint=_hints,
)
def test_property_20_cooldown_bounds(kind, hint):
    result = cooldown_seconds(kind, hint)
    cap = 3600.0 if kind == ph.KIND_QUOTA else 120.0
    assert 0 <= result <= cap
    if hint is None or hint != hint or hint < 0 or hint == float("inf"):
        assert result == 30.0
    else:
        assert result == min(hint, cap)


# Feature: necrocommit, Property 21: Cooldown expiry follows the clock
@settings(max_examples=100)
@given(
    start=st.floats(min_value=0, max_value=1e6),
    hint=st.floats(min_value=0.001, max_value=3600),
    later=st.floats(min_value=0, max_value=1e4),
)
def test_property_21_cooldown_expiry_follows_clock(start, hint, later):
    clock = FakeClock(start)
    health = ProviderHealth(clock)
    applied = health.record_failure("primary", ph.KIND_QUOTA, hint)
    end = start + applied
    clock.t = start + later
    assert health.remaining("primary") == pytest.approx(max(0.0, end - clock.t))
    health.record_success("primary")
    assert health.remaining("primary") == 0.0


# Feature: necrocommit, Property 22: Concurrent updates stay consistent
@settings(max_examples=100, deadline=None)
@given(
    primary_ops=st.lists(st.one_of(st.none(), st.floats(1, 100)), min_size=1, max_size=15),
    fallback_ops=st.lists(st.one_of(st.none(), st.floats(1, 100)), min_size=1, max_size=15),
)
def test_property_22_concurrent_updates_consistent(primary_ops, fallback_ops):
    clock = FakeClock()
    health = ProviderHealth(clock)
    barrier = threading.Barrier(2)

    def run(role, ops):
        barrier.wait()
        for op in ops:
            if op is None:
                health.record_success(role)
            else:
                health.record_failure(role, ph.KIND_RATE_LIMITED, op)

    threads = [
        threading.Thread(target=run, args=("primary", primary_ops)),
        threading.Thread(target=run, args=("fallback", fallback_ops)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    for role, ops in (("primary", primary_ops), ("fallback", fallback_ops)):
        # Task 60 change: the old expectation was the last hint alone; the breaker escalated from the
        # second consecutive failure. Task 62 change: every op here is a 429 with an explicit hint, which
        # overrides escalation (Requirement 57.4), so the expectation is the last hint again.
        expected = 0.0
        for op in ops:
            expected = 0.0 if op is None else min(op, 120.0)
        assert health.remaining(role) == pytest.approx(expected)


def test_many_threads_hammering_one_instance():
    health = ProviderHealth(FakeClock())

    def work(i):
        role = "primary" if i % 2 == 0 else "fallback"
        for _ in range(200):
            health.record_failure(role, ph.KIND_TIMEOUT, 10.0)
            health.remaining(role)
            health.soonest_reset()
        if i < 2:
            health.record_success(role)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # Threads 0 and 1 cleared their roles, but threads 2-7 may have re-failed them.
    # Task 60 change: the breaker escalates repeated failures, so the cooldown is 0 or any step up to the cap.
    assert health.remaining("primary") in (0.0, 10.0, *ph.ESCALATION_STEPS_S)
    assert health.remaining("fallback") in (0.0, 10.0, *ph.ESCALATION_STEPS_S)
