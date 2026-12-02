"""Task 64: rate-limit hint selection, quota classification and the runner stop rule. No network.

Existing-test changes (Requirement 58.4): none. ``extract_hint`` keeps its largest-of-headers
behaviour for non-429 uses, so ``test_provider_health.py`` is unchanged; the 429 path now goes
through ``select_rate_limit_hint`` / ``failure_hint``.

# Validates: Requirements 58.1 - 58.9
"""

from __future__ import annotations

import httpx
import openai
import pytest
from hypothesis import given, settings, strategies as st

from rag import provider_health as ph
from rag.provider_health import (
    ProviderHealth,
    classify,
    cooldown_seconds,
    failure_hint,
    is_daily_limit_message,
    parse_message_duration,
    select_rate_limit_hint,
)

REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

TPM_MESSAGE = (
    "Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service tier "
    "`on_demand` on tokens per minute (TPM): Limit 8000, Used 3481, Requested 6144. "
    "Please try again in 12.1875s. Need more tokens? Upgrade to Dev Tier today."
)
TPD_MESSAGE = (
    "Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service tier "
    "`on_demand` on tokens per day (TPD): Limit 200000, Used 199000, Requested 3000. "
    "Please try again in 20m10s. Need more tokens? Upgrade to Dev Tier today."
)
RPM_MESSAGE = ("Rate limit reached for model `m` on requests per minute (RPM): Limit 30, Used 30, "
               "Requested 1. Please try again in 1m30.5s.")


def _429(headers: dict | None = None, message: str = "rate limited") -> openai.RateLimitError:
    response = httpx.Response(429, request=REQUEST, headers=headers or {})
    return openai.RateLimitError(message, response=response, body=None)


class FakeClock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


Q20_HEADERS = {
    "retry-after": "13",
    "x-ratelimit-reset-tokens": "12.2s",
    "x-ratelimit-reset-requests": "21m36s",
    "x-ratelimit-remaining-tokens": "4519",
    "x-ratelimit-remaining-requests": "985",
}


# ------------------------------------------------------------ the q20 replay


def test_q20_replay_is_rate_limited_with_a_short_cooldown():
    err = _429(Q20_HEADERS, TPM_MESSAGE)
    kind = classify(err)
    assert kind == ph.KIND_RATE_LIMITED
    hint = failure_hint(err)
    assert hint == 13.0
    health = ProviderHealth(FakeClock())
    seconds = health.record_failure("primary", kind, hint)
    assert 12.0 <= seconds <= 13.0
    assert health.last_kind("primary") == ph.KIND_RATE_LIMITED


def test_q20_without_retry_after_uses_the_tokens_reset_not_the_longer_requests_reset():
    headers = {k: v for k, v in Q20_HEADERS.items() if k != "retry-after"}
    err = _429(headers, TPM_MESSAGE)
    assert failure_hint(err) == pytest.approx(12.2)
    assert classify(err) == ph.KIND_RATE_LIMITED


# ------------------------------------------------------------ quota classification


def test_tpd_message_is_quota_exhausted():
    err = _429({"retry-after": "30"}, TPD_MESSAGE)
    assert classify(err) == ph.KIND_QUOTA
    assert is_daily_limit_message(TPD_MESSAGE)
    assert not is_daily_limit_message(TPM_MESSAGE)


@pytest.mark.parametrize("text", ["requests per day (RPD)", "limit per day", "Daily quota", "TPD", "RPD"])
def test_daily_wording_variants(text):
    assert classify(_429({"retry-after": "5"}, f"Rate limit: {text}")) == ph.KIND_QUOTA


def test_long_hint_over_the_cap_is_quota_without_a_daily_message():
    assert classify(_429({"retry-after": "121"}, TPM_MESSAGE)) == ph.KIND_QUOTA
    assert classify(_429({"retry-after": "120"}, TPM_MESSAGE)) == ph.KIND_RATE_LIMITED


def test_only_requests_bucket_exhausted_with_a_long_reset_follows_the_design():
    # remaining-requests 0 selects the requests reset (21m36s = 1296 s > 120 s): quota with the long hint.
    headers = {
        "x-ratelimit-remaining-requests": "0",
        "x-ratelimit-reset-requests": "21m36s",
        "x-ratelimit-remaining-tokens": "7000",
        "x-ratelimit-reset-tokens": "3s",
    }
    err = _429(headers, "Rate limit reached on requests per minute (RPM)")
    assert failure_hint(err) == pytest.approx(1296.0)
    assert classify(err) == ph.KIND_QUOTA
    assert cooldown_seconds(ph.KIND_QUOTA, failure_hint(err)) == pytest.approx(1296.0)


def test_requests_bucket_with_a_short_reset_stays_rate_limited():
    headers = {
        "x-ratelimit-remaining-requests": "0",
        "x-ratelimit-reset-requests": "1m30s",
        "x-ratelimit-remaining-tokens": "7000",
        "x-ratelimit-reset-tokens": "3s",
    }
    err = _429(headers, RPM_MESSAGE)
    assert failure_hint(err) == pytest.approx(90.0)
    assert classify(err) == ph.KIND_RATE_LIMITED


# ------------------------------------------------------------ order of the selection


def test_remaining_tokens_below_the_request_selects_the_tokens_reset():
    headers = {
        "x-ratelimit-remaining-tokens": "4519",
        "x-ratelimit-reset-tokens": "12.2s",
        "x-ratelimit-reset-requests": "21m36s",
    }
    assert select_rate_limit_hint(headers, "Requested 6144") == pytest.approx(12.2)


def test_remaining_tokens_zero_selects_tokens_even_if_the_message_names_requests():
    headers = {
        "x-ratelimit-remaining-tokens": "0",
        "x-ratelimit-reset-tokens": "9s",
        "x-ratelimit-reset-requests": "50s",
    }
    assert select_rate_limit_hint(headers, "on requests per minute") == 9.0


def test_message_names_the_dimension_when_remaining_headers_are_absent():
    headers = {"x-ratelimit-reset-tokens": "9s", "x-ratelimit-reset-requests": "50s"}
    assert select_rate_limit_hint(headers, TPM_MESSAGE) == 9.0
    assert select_rate_limit_hint(headers, RPM_MESSAGE) == 50.0


def test_message_duration_is_used_when_the_dimension_reset_is_missing():
    headers = {"x-ratelimit-reset-requests": "21m36s"}
    assert select_rate_limit_hint(headers, TPM_MESSAGE) == pytest.approx(12.1875)


def test_smallest_reset_header_is_the_last_resort():
    headers = {"x-ratelimit-reset-tokens": "40s", "x-ratelimit-reset-requests": "21m36s"}
    assert select_rate_limit_hint(headers, "rate limited") == 40.0
    assert select_rate_limit_hint({}, "rate limited") is None
    assert select_rate_limit_hint(None, None) is None


def test_unparseable_retry_after_falls_through():
    headers = {"retry-after": "soon", "x-ratelimit-reset-tokens": "8s"}
    assert select_rate_limit_hint(headers, TPM_MESSAGE) == 8.0


def test_non_429_keeps_the_largest_header_behaviour():
    response = httpx.Response(503, request=REQUEST, headers={
        "retry-after": "10", "x-ratelimit-reset-requests": "2m59.56s", "x-ratelimit-reset-tokens": "7.66s"})
    err = openai.InternalServerError("down", response=response, body=None)
    assert failure_hint(err) == pytest.approx(179.56)


# ------------------------------------------------------------ message parsing


@pytest.mark.parametrize("message,expected", [
    ("Please try again in 12.2s.", 12.2),
    ("Please try again in 1m30.5s. Need more tokens?", 90.5),
    ("try again in 450ms", 0.45),
    ("Try again in 2h1m", 7260.0),
    ("no duration here", None),
    (None, None),
])
def test_message_duration_parsing(message, expected):
    got = parse_message_duration(message)
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected)


# ------------------------------------------------------------ Property 44

_secs = st.integers(min_value=0, max_value=100_000)
_reset = st.one_of(st.none(), _secs.map(lambda n: f"{n}s"), st.tuples(st.integers(0, 90), st.integers(0, 59))
                   .map(lambda t: f"{t[0]}m{t[1]}s"))
_count = st.one_of(st.none(), st.integers(min_value=0, max_value=10_000).map(str))
_message = st.one_of(
    st.text(max_size=80),
    st.sampled_from([TPM_MESSAGE, TPD_MESSAGE, RPM_MESSAGE, "Requested 99999 try again in 1h"]),
)


# Feature: necrocommit, Property 44: Selected hint never exceeds Retry-After
@settings(max_examples=100)
@given(retry=_secs, reset_tokens=_reset, reset_requests=_reset, rem_tokens=_count, rem_requests=_count,
       message=_message)
def test_property_44_selected_hint_never_exceeds_retry_after(retry, reset_tokens, reset_requests,
                                                             rem_tokens, rem_requests, message):
    """**Validates: Requirements 58.1, 58.2, 58.6**"""
    headers = {"retry-after": str(retry)}
    for name, value in (("x-ratelimit-reset-tokens", reset_tokens), ("x-ratelimit-reset-requests", reset_requests),
                        ("x-ratelimit-remaining-tokens", rem_tokens), ("x-ratelimit-remaining-requests", rem_requests)):
        if value is not None:
            headers[name] = value
    err = _429(headers, message)
    assert select_rate_limit_hint(headers, message) <= retry
    assert failure_hint(err) <= retry
    if retry <= ph.SHORT_THROTTLE_CAP_S and not is_daily_limit_message(message):
        assert classify(err) == ph.KIND_RATE_LIMITED


# ------------------------------------------------------------ runner stop rule (offline)


def _attempt(daily: bool | None) -> dict:
    call: dict = {"role": "primary", "latency_s": 1.0, "error": "RateLimitError"}
    if daily is not None:
        call["daily_limit"] = daily
    return {"http_status": 429, "retry_after_s": 1296,
            "telemetry": [{"provider": "primary", "outcome": "failed", "fallback_reason": "quota_exhausted"}],
            "provider_calls": [call]}


def test_runner_ignores_a_tpm_429_even_with_a_long_retry_after_and_quota_kind():
    from tests.eval.run_sustained_session import daily_limit_hit
    assert daily_limit_hit([_attempt(False)]) is False
    assert daily_limit_hit([_attempt(None)]) is False
    assert daily_limit_hit([{"http_status": 200, "provider_calls": []}]) is False


def test_runner_stops_on_a_daily_limit_message():
    from tests.eval.run_sustained_session import daily_limit_hit
    assert daily_limit_hit([_attempt(False), _attempt(True)]) is True


def test_meter_flags_a_daily_limit_message_without_storing_it():
    import asyncio
    from types import SimpleNamespace

    from tests.eval.run_provider_compare import Meter

    def client_raising(message: str):
        async def create(**_kw):
            raise _429({"retry-after": "5"}, message)
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    for message, flag in ((TPM_MESSAGE, False), (TPD_MESSAGE, True)):
        meter, client = Meter(), client_raising(message)
        meter.wrap(client, "primary")
        with pytest.raises(openai.RateLimitError):
            asyncio.run(client.chat.completions.create())
        assert meter.calls[0]["daily_limit"] is flag
        assert "org_x" not in str(meter.calls[0])
