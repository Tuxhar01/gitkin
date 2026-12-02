# Phase 9 (task 56): quota-aware preflight, rate-limit header tracking and the zero-hint fix.
# Stub clients and an injected clock only; no network calls and no real waiting.
# Validates: Requirements 52.1, 52.2, 52.3, 52.4, 52.5, 52.6, 52.7, 52.8, 52.9, 52.10, 52.11, 52.13
#
# Task 60 changes to this file (each assertion below was the old behaviour that the task 58 session
# showed to be a defect; see test_preflight_fix.py for the new behaviour):
#  1. test_property_36: the preflight is call-first. It skips only when the estimate exceeds the
#     refilled remaining by more than 15 percent, never rejects on the estimate alone, waits at most
#     20 s (was 10 s) and only when no healthy fallback exists. Old: block on any estimate > remaining,
#     wait <= 10 s even with a ready fallback, reject when the fallback was not ready.
#  2. test_long_reset_without_fallback_*: old behaviour was a 429 "reject" without calling Groq. A Groq
#     429 is fast, free and authoritative, so the primary is now called.
#  3. test_long_reset_with_fallback_in_cooldown_*: same defect (reject while the fallback cools down).
#  4. test_output_limit_setting_changes_the_estimate: a 60 s reset used to reject; it now calls. The
#     test uses a short reset so the estimate still decides between call and bounded wait.
#  5. test_endpoint_preflight_reject_*: the endpoint no longer rejects on the estimate; the primary is
#     called and its own 429 gives the Retry-After.
#  6. test_property_39: the cooldown of a role now follows the breaker (escalation from the second
#     consecutive failure), so the expected value is modelled with the streak.
from __future__ import annotations

import asyncio
import importlib
import logging
import math
import threading
import time
import types
from unittest.mock import AsyncMock, MagicMock

import openai
import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from errors import LLM_RATE_LIMITED, ServiceError
from rag.engine import RAG_Engine
from rag import provider_health as ph
from rag.provider_health import ProviderHealth
from tests.phase2_support import (alpha_commits, build_and_ingest, make_store, patch_embeddings, stub_client)
from tests.test_provider_failover import (FALLBACK_KEY, PRIMARY_KEY, QUESTION, REQUEST, Clock, ask, good_reply,
                                          make_engine, n_calls, rate_limit, settings_for, status_error)

MESSAGES = [{"role": "user", "content": "q"}]
PROFILE = settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    store = make_store(tmp_path)
    r, _, col = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    return r.sha_by_key["a1"], col


@pytest.fixture()
def clock():
    return Clock()


class Sleeper:
    """Injectable sleep that records requested delays and advances the clock instead of waiting."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.calls: list[float] = []
        self.clock = clock

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        if self.clock is not None:
            self.clock.advance(seconds)


def quota_engine(tmp_path, primary, fallback=None, clock=None, sleeper=None, **setting_overrides):
    clock = clock or Clock()
    health = ProviderHealth(clock=clock)
    s = settings_for(tmp_path, fallback=fallback is not None)
    for k, v in setting_overrides.items():
        setattr(s, k, v)
    engine = RAG_Engine(s, MagicMock(), client=primary, fallback_client=fallback, health=health,
                        sleep=sleeper or Sleeper(clock))
    return engine, health, clock


def complete(engine, messages=MESSAGES):
    return asyncio.run(engine._complete(messages))


def big_messages(chars: int = 4000) -> list[dict]:
    return [{"role": "user", "content": "x" * chars}]


# ---------------------------------------------------------------------------
# Header parsing and the tracker
# ---------------------------------------------------------------------------

def test_parse_quota_headers_tokens_and_requests():
    h = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "7500",
         "x-ratelimit-reset-tokens": "2m59.56s", "x-ratelimit-limit-requests": "1000",
         "x-ratelimit-remaining-requests": "999", "x-ratelimit-reset-requests": "1m26.4s"}
    assert ph.parse_quota_headers(h) == (8000, 7500, pytest.approx(179.56))
    assert ph.parse_quota_headers(h, ph.REQUESTS) == (1000, 999, pytest.approx(86.4))


@pytest.mark.parametrize("headers", [
    {}, None,
    {"x-ratelimit-remaining-tokens": "abc", "x-ratelimit-reset-tokens": "xx"},
    {"x-ratelimit-remaining-tokens": "-5", "x-ratelimit-reset-tokens": "-1s"},
])
def test_missing_or_malformed_headers_leave_tracker_unchanged(headers):
    health = ProviderHealth(Clock())
    health.update_quota("primary", 8000, 1000, 30.0)
    health.update_quota_from_headers("primary", headers)
    assert (health.quota_remaining("primary"), health.quota_limit("primary")) == (1000, 8000)
    assert health.quota_reset_in("primary") == 30.0


def test_quota_window_expires_with_the_clock(clock):
    health = ProviderHealth(clock)
    assert health.quota_remaining("primary") is None
    health.update_quota("primary", 8000, 100, 5.0)
    clock.advance(4.9)
    assert health.quota_remaining("primary") == 100
    clock.advance(0.2)
    assert health.quota_remaining("primary") is None and health.quota_reset_in("primary") is None


# Feature: necrocommit, Property 35: Quota header parsing round trip
# **Validates: Requirements 52.1, 52.2, 52.10**
@PROFILE
@given(limit=st.integers(0, 10**7), data=st.data(), reset=st.floats(0.01, 86400, allow_nan=False),
       dim=st.sampled_from([ph.TOKENS, ph.REQUESTS]))
def test_property_35_quota_header_round_trip(limit, data, reset, dim):
    remaining = data.draw(st.integers(0, limit))
    headers = {f"x-ratelimit-limit-{dim}": str(limit), f"x-ratelimit-remaining-{dim}": str(remaining),
               f"x-ratelimit-reset-{dim}": f"{reset:.3f}s"}
    got_limit, got_remaining, got_reset = ph.parse_quota_headers(headers, dim)
    assert (got_limit, got_remaining) == (limit, remaining) and abs(got_reset - reset) <= 0.01

    clock = Clock()
    health = ProviderHealth(clock)
    health.update_quota_from_headers("primary", headers)
    assert health.quota_remaining("primary", dim) == remaining and health.quota_limit("primary", dim) == limit

    # Any missing or malformed header leaves the state unchanged.
    before = (health.quota_remaining("primary", dim), health.quota_reset_in("primary", dim))
    broken = {k: v for k, v in headers.items() if "remaining" not in k}
    health.update_quota_from_headers("primary", broken)
    health.update_quota_from_headers("primary", {**headers, f"x-ratelimit-reset-{dim}": "soon"})
    assert (health.quota_remaining("primary", dim), health.quota_reset_in("primary", dim)) == before


# ---------------------------------------------------------------------------
# Estimate
# ---------------------------------------------------------------------------

def test_estimate_is_deterministic_and_grows_with_text():
    assert ph.approx_tokens(big_messages(4000)) == ph.approx_tokens(big_messages(4000))
    assert ph.approx_tokens(big_messages(8000)) > ph.approx_tokens(big_messages(4000)) > ph.approx_tokens([])
    assert ph.approx_tokens(big_messages(4000)) == math.ceil(4000 / 4 * 1.05) + 4


def test_expected_completion_uses_output_limit_when_set():
    assert ph.expected_completion_tokens(None) == ph.DEFAULT_EXPECTED_COMPLETION_TOKENS == 1200
    assert ph.expected_completion_tokens(700) == 700
    assert ph.expected_completion_tokens(0) == 1200 and ph.expected_completion_tokens(True) == 1200


# ---------------------------------------------------------------------------
# Raw-response header tracking
# ---------------------------------------------------------------------------

def raw_client(content: str, headers: dict):
    message = types.SimpleNamespace(content=content)
    completion = types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)], usage=None)
    raw = types.SimpleNamespace(headers=headers, parse=lambda: completion)
    create = AsyncMock(return_value=raw)
    plain = AsyncMock(side_effect=AssertionError("plain create must not be used"))
    completions = types.SimpleNamespace(create=plain, with_raw_response=types.SimpleNamespace(create=create))
    return types.SimpleNamespace(chat=types.SimpleNamespace(completions=completions)), create


def test_raw_response_headers_update_tracker_and_return_same_text(tmp_path):
    headers = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "6000",
               "x-ratelimit-reset-tokens": "12.5s"}
    primary, create = raw_client("hello", headers)
    engine, health, _ = quota_engine(tmp_path, primary)
    assert complete(engine) == "hello"
    assert create.call_count == 1
    assert (health.quota_remaining("primary"), health.quota_limit("primary")) == (6000, 8000)
    assert health.quota_reset_in("primary") == 12.5


def test_stub_without_raw_response_still_works_and_tracks_nothing(repo, tmp_path):
    sha, _ = repo
    primary = stub_client(good_reply(sha))
    engine, health, _ = quota_engine(tmp_path, primary)
    assert complete(engine) == good_reply(sha)
    assert health.quota_remaining("primary") is None


def test_raw_response_with_missing_headers_is_harmless(tmp_path):
    primary, _ = raw_client("ok", {})
    engine, health, _ = quota_engine(tmp_path, primary)
    assert complete(engine) == "ok" and health.quota_remaining("primary") is None


def test_fallback_headers_are_not_tracked(tmp_path):
    primary = stub_client(side_effect=rate_limit("30"))
    fallback = stub_client("from fallback")
    fallback.chat.completions.with_raw_response = types.SimpleNamespace(
        create=AsyncMock(side_effect=AssertionError("fallback must use the plain call")))
    engine, health, _ = quota_engine(tmp_path, primary, fallback)
    assert complete(engine) == "from fallback"
    assert health.quota_remaining("fallback") is None and health.quota_remaining("primary") is None


# ---------------------------------------------------------------------------
# Preflight decision
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 36: Preflight decision is consistent with the tracker
# **Validates: Requirements 52.3, 52.4, 52.5, 52.10**
@PROFILE
@given(remaining=st.one_of(st.none(), st.integers(0, 20000)),
       reset=st.one_of(st.none(), st.floats(0, 3600, allow_nan=False)),
       estimate=st.integers(0, 20000), fallback_ready=st.booleans())
def test_property_36_preflight_decision(remaining, reset, estimate, fallback_ready):
    decision, retry = ph.preflight_decision(remaining, reset, estimate, fallback_ready)
    if remaining is None or reset is None or estimate <= remaining * 1.15:
        assert (decision, retry) == (ph.DECISION_CALL, 0)
        return
    # Over the 15 percent margin (task 60): fallback if ready, else a bounded wait, else call.
    if fallback_ready:
        assert decision == ph.DECISION_FALLBACK and retry == max(1, math.ceil(reset))
    elif reset <= 20:
        assert decision == ph.DECISION_WAIT and retry == max(1, math.ceil(reset)) and retry <= 20
    else:
        assert (decision, retry) == (ph.DECISION_CALL, 0)  # was REJECT

@PROFILE
@given(remaining=st.integers(0, 20000), reset=st.floats(0, 3600, allow_nan=False),
       lo=st.integers(0, 20000), hi=st.integers(0, 20000), fb=st.booleans())
def test_preflight_is_monotone_in_the_estimate(remaining, reset, lo, hi, fb):
    lo, hi = sorted((lo, hi))
    blocked = lambda e: ph.preflight_decision(remaining, reset, e, fb)[0] != ph.DECISION_CALL  # noqa: E731
    assert not (blocked(lo) and not blocked(hi))  # a smaller request is never blocked when a larger one fits


def test_fits_calls_provider_without_wait(repo, tmp_path):
    sha, _ = repo
    primary = stub_client(good_reply(sha))
    sleeper = Sleeper()
    engine, health, _ = quota_engine(tmp_path, primary, sleeper=sleeper)
    health.update_quota("primary", 8000, 7000, 40.0)
    complete(engine)
    assert n_calls(primary) == 1 and sleeper.calls == []


def test_short_reset_waits_once_then_calls(repo, tmp_path, caplog):
    sha, _ = repo
    primary = stub_client(good_reply(sha))
    engine, health, clock = quota_engine(tmp_path, primary)
    sleeper = Sleeper(clock)
    engine._sleep = sleeper
    health.update_quota("primary", 8000, 100, 7.2)
    with caplog.at_level(logging.INFO, logger="rag.engine"):
        complete(engine)
    assert sleeper.calls == [8] or sleeper.calls == [pytest.approx(8)]  # rounded-up reset, at most 10
    assert n_calls(primary) == 1 and health.quota_remaining("primary") is None
    assert "fallback_reason=quota_preflight outcome=waited" in caplog.text


def test_wait_happens_once_even_if_the_call_then_fails(repo, tmp_path):
    primary = stub_client(side_effect=rate_limit("20"))
    engine, health, clock = quota_engine(tmp_path, primary)
    sleeper = Sleeper(clock)
    engine._sleep = sleeper
    health.update_quota("primary", 8000, 100, 10.0)
    with pytest.raises(ServiceError) as info:
        complete(engine)
    assert info.value.status == 429 and len(sleeper.calls) == 1 and sleeper.calls[0] <= 10
    assert n_calls(primary) == 1  # no second call and no second wait


def test_long_reset_with_fallback_routes_to_fallback_without_calling_primary(repo, tmp_path, caplog):
    sha, _ = repo
    primary, fallback = stub_client(good_reply(sha)), stub_client(good_reply(sha))
    sleeper = Sleeper()
    engine, health, _ = quota_engine(tmp_path, primary, fallback, sleeper=sleeper)
    health.update_quota("primary", 8000, 100, 45.0)
    with caplog.at_level(logging.INFO, logger="rag.engine"):
        assert complete(engine) == good_reply(sha)
    assert (n_calls(primary), n_calls(fallback)) == (0, 1) and sleeper.calls == []
    assert "fallback_reason=quota_preflight outcome=skipped_quota" in caplog.text
    assert health.remaining("primary") == 0  # a skip is not a failure: no cooldown is recorded


def test_long_reset_without_fallback_calls_the_primary_and_its_429_is_authoritative(repo, tmp_path):
    # Task 60: was a preflight reject with Retry-After 45 and no call (defect 3).
    primary = stub_client(side_effect=rate_limit("44"))
    engine, health, _ = quota_engine(tmp_path, primary)
    health.update_quota("primary", 8000, 100, 44.2)
    with pytest.raises(ServiceError) as info:
        complete(engine)
    err = info.value
    assert (err.status, err.detail, err.retry_after) == (429, LLM_RATE_LIMITED, 44)
    assert n_calls(primary) == 1


def test_long_reset_with_fallback_in_cooldown_calls_the_primary(repo, tmp_path):
    # Task 60: was a 429 reject with no call at all (defect 3).
    primary, fallback = stub_client("x"), stub_client("y")
    engine, health, _ = quota_engine(tmp_path, primary, fallback)
    health.update_quota("primary", 8000, 100, 45.0)
    health.record_failure("fallback", "rate_limited", 20)
    assert complete(engine) == "x" and (n_calls(primary), n_calls(fallback)) == (1, 0)


def test_output_limit_setting_changes_the_estimate(tmp_path):
    primary = stub_client("ok")
    # Remaining 500 fits a 100-token output limit with the tiny prompt, but not the 1200 default.
    # Task 60: the reset is short (5 s) so the estimate decides between call and bounded wait; the old
    # 60 s reset rejected, which is no longer the behaviour.
    sleeper = Sleeper()
    engine, health, _ = quota_engine(tmp_path, primary, llm_max_output_tokens=100, sleeper=sleeper)
    health.update_quota("primary", 8000, 500, 5.0)
    assert complete(engine) == "ok" and sleeper.calls == []
    sleeper2 = Sleeper()
    engine2, health2, _ = quota_engine(tmp_path, stub_client("ok"), sleeper=sleeper2)
    health2.update_quota("primary", 8000, 500, 5.0)
    assert complete(engine2) == "ok" and sleeper2.calls == [5]


def test_after_window_passes_the_call_goes_ahead(repo, tmp_path):
    sha, _ = repo
    primary = stub_client(good_reply(sha))
    engine, health, clock = quota_engine(tmp_path, primary)
    health.update_quota("primary", 8000, 100, 45.0)
    clock.advance(46)
    complete(engine)
    assert n_calls(primary) == 1


# ---------------------------------------------------------------------------
# Zero-hint fix and the final status
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 37: Zero-hint rate limit is recorded and reported as 429
# **Validates: Requirements 52.6, 52.7**
@PROFILE
@given(role=st.sampled_from(["primary", "fallback"]), zero=st.sampled_from(["0", "0.0"]),
       fallback_kind=st.sampled_from(["rate_limited", "unavailable", "timeout"]))
def test_property_37_zero_hint_is_one_second_and_final_429(role, zero, fallback_kind):
    health = ProviderHealth(Clock())
    assert health.record_failure(role, "rate_limited", 0) == 1.0
    assert health.remaining(role) == 1.0 and health.last_failure_kind(role) == "rate_limited"

    clock = Clock()
    primary = stub_client(side_effect=rate_limit(zero))
    fallback_err = {"rate_limited": rate_limit(zero), "unavailable": status_error(503),
                    "timeout": openai.APITimeoutError(request=REQUEST)}[fallback_kind]
    fallback = stub_client(side_effect=fallback_err)
    engine, h, _ = quota_engine(THREAD_TMP, primary, fallback, clock=clock)
    with pytest.raises(ServiceError) as info:
        complete(engine)
    assert info.value.status == 429 and info.value.retry_after >= 1


@pytest.fixture(scope="module", autouse=True)
def _module_tmp(tmp_path_factory):
    global THREAD_TMP
    THREAD_TMP = tmp_path_factory.mktemp("quota_props")


THREAD_TMP = None


def test_zero_hint_without_fallback_is_429_with_retry_after(repo, tmp_path):
    primary = stub_client(side_effect=rate_limit("0"))
    engine, health, _ = quota_engine(tmp_path, primary)
    with pytest.raises(ServiceError) as info:
        complete(engine)
    assert (info.value.status, info.value.detail) == (429, LLM_RATE_LIMITED) and info.value.retry_after >= 1
    assert health.remaining("primary") == 1.0 and health.last_failure_kind("primary") == "rate_limited"


def test_missing_hint_without_fallback_is_429(repo, tmp_path):
    engine, _, _ = quota_engine(tmp_path, stub_client(side_effect=rate_limit()))
    with pytest.raises(ServiceError) as info:
        complete(engine)
    assert info.value.status == 429 and info.value.retry_after == 30


def test_429_then_failing_fallback_is_still_429(repo, tmp_path):
    """The Phase 9 regression: a rate-limited primary plus an unreachable fallback gave 503."""
    primary = stub_client(side_effect=rate_limit())
    fallback = stub_client(side_effect=openai.APIConnectionError(request=REQUEST))
    engine, _, _ = quota_engine(tmp_path, primary, fallback)
    with pytest.raises(ServiceError) as info:
        complete(engine)
    assert (info.value.status, info.value.detail) == (429, LLM_RATE_LIMITED)


ERRORS = {
    "rate_limited": lambda: rate_limit("5"),
    "quota_exhausted": lambda: rate_limit("500"),
    "unavailable": lambda: status_error(503, headers={"retry-after": "7"}),
    "timeout": lambda: openai.APITimeoutError(request=REQUEST),
    "connection": lambda: openai.APIConnectionError(request=REQUEST),
}


# Feature: necrocommit, Property 38: Final error status follows the failure kinds
# **Validates: Requirements 52.7, 52.8, 52.9**
@PROFILE
@given(k1=st.sampled_from(sorted(ERRORS)), k2=st.sampled_from(sorted(ERRORS)))
def test_property_38_final_status_follows_failure_kinds(k1, k2):
    primary, fallback = stub_client(side_effect=ERRORS[k1]()), stub_client(side_effect=ERRORS[k2]())
    engine, health, _ = quota_engine(THREAD_TMP, primary, fallback)
    with pytest.raises(ServiceError) as info:
        complete(engine)
    err = info.value
    assert (health.last_failure_kind("primary"), health.last_failure_kind("fallback")) == (k1, k2)
    expected = 429 if {k1, k2} & {"rate_limited", "quota_exhausted"} else 503
    assert err.status == expected
    assert err.retry_after == max(1, math.ceil(health.soonest_reset()))


def test_both_unavailable_endpoint_returns_recoverable_error_without_content(repo, tmp_path, monkeypatch):
    from audio import receiver
    primary = stub_client(side_effect=status_error(503))
    fallback = stub_client(side_effect=openai.APITimeoutError(request=REQUEST))
    engine, health = make_engine(tmp_path, repo[1], primary, fallback)
    r = _post_rag(tmp_path, monkeypatch, engine)
    assert r.status_code == 503 and int(r.headers["Retry-After"]) >= 1
    assert set(r.json()) == {"detail"} and PRIMARY_KEY not in r.text and FALLBACK_KEY not in r.text


def _post_rag(tmp_path, monkeypatch, engine):
    from audio import receiver
    monkeypatch.setenv("GROQ_API_KEY", PRIMARY_KEY)
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "api_store"))
    import main
    main = importlib.reload(main)
    client = TestClient(main.app, raise_server_exceptions=False)
    try:
        monkeypatch.setattr(main, "resolve_engine", lambda _rid: engine)
        return client.post("/rag/answer", json={"question": QUESTION})
    finally:
        receiver.set_engine_resolver(None)


def test_endpoint_zero_hint_429_without_fallback_is_429_with_retry_after(repo, tmp_path, monkeypatch):
    engine, _ = make_engine(tmp_path, repo[1], stub_client(side_effect=rate_limit("0")))
    r = _post_rag(tmp_path, monkeypatch, engine)
    assert r.status_code == 429 and r.headers["Retry-After"] == "1"


def test_endpoint_429_with_failing_fallback_is_429(repo, tmp_path, monkeypatch):
    engine, _ = make_engine(tmp_path, repo[1], stub_client(side_effect=rate_limit("0")),
                            stub_client(side_effect=status_error(503)))
    r = _post_rag(tmp_path, monkeypatch, engine)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


def test_endpoint_low_quota_calls_the_primary_and_its_429_sets_retry_after(repo, tmp_path, monkeypatch):
    # Task 60: was a preflight reject with no call. The primary is called and its own 429 answers.
    primary = stub_client(side_effect=rate_limit("33"))
    engine, health = make_engine(tmp_path, repo[1], primary)
    health.update_quota("primary", 8000, 10, 33.0)
    r = _post_rag(tmp_path, monkeypatch, engine)
    assert r.status_code == 429 and r.headers["Retry-After"] == "33" and n_calls(primary) == 1


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 39: Concurrent quota updates stay consistent
# **Validates: Requirements 52.11**
CALL = st.one_of(
    st.tuples(st.just("quota"), st.integers(0, 8000), st.floats(1, 600, allow_nan=False)),
    st.tuples(st.just("fail"), st.sampled_from(["rate_limited", "unavailable", "timeout", "quota_exhausted"]),
              st.floats(1, 100, allow_nan=False)),
)


@PROFILE
@given(plans=st.lists(st.lists(CALL, min_size=1, max_size=12), min_size=2, max_size=6))
def test_property_39_concurrent_updates_stay_consistent(plans):
    # Task 60: the expected cooldown follows the breaker, modelled below with a per-role streak.
    health = ProviderHealth(clock=lambda: 0.0)
    barrier = threading.Barrier(len(plans))

    def run(role, plan):
        barrier.wait()
        for call in plan:
            if call[0] == "quota":
                health.update_quota(role, 8000, call[1], call[2])
            else:
                health.record_failure(role, call[1], call[2])

    threads = [threading.Thread(target=run, args=(f"r{i}", p)) for i, p in enumerate(plans)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    for i, plan in enumerate(plans):
        role = f"r{i}"
        quotas = [c for c in plan if c[0] == "quota"]
        fails = [c for c in plan if c[0] == "fail"]
        if quotas:
            assert health.quota_remaining(role) == quotas[-1][1] and health.quota_reset_in(role) == quotas[-1][2]
        else:
            assert health.quota_remaining(role) is None
        if fails:
            assert health.last_failure_kind(role) == fails[-1][1]
            expected = ph.cooldown_seconds(fails[-1][1], fails[-1][2])
            # Breaker: no success in the plan. Task 62 change: a hinted rate_limited failure (every hint
            # here is explicit) neither escalates nor counts toward the breaker (Requirement 57.4).
            breaker = len([c for c in fails if c[1] != "rate_limited"])
            if fails[-1][1] != "rate_limited" and breaker > 1:
                expected = max(expected, ph.escalated_cooldown(breaker))
            assert health.remaining(role) == expected
        else:
            assert health.remaining(role) == 0.0


def test_concurrent_requests_do_not_corrupt_quota_state(repo, tmp_path):
    sha, _ = repo
    headers = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "7000",
               "x-ratelimit-reset-tokens": "30s"}
    primary, _ = raw_client(good_reply(sha), headers)
    engine, health, _ = quota_engine(tmp_path, primary)

    async def many():
        return await asyncio.gather(*[engine._complete(MESSAGES) for _ in range(20)])

    assert set(asyncio.run(many())) == {good_reply(sha)}
    assert health.quota_remaining("primary") == 7000


# ---------------------------------------------------------------------------
# Latency instrument
# ---------------------------------------------------------------------------

def llm_call_latencies(records) -> dict[str, int]:
    """Sum of the ``latency_ms`` telemetry fields per provider role."""
    totals: dict[str, int] = {}
    for r in records:
        if r.getMessage().startswith("llm_call "):
            totals[r.provider] = totals.get(r.provider, 0) + r.latency_ms
    return totals


def test_failover_overhead_is_small_with_a_stub_fallback(repo, tmp_path, caplog, capsys):
    sha, _ = repo

    def timed(primary, fallback):
        engine, _, _ = quota_engine(tmp_path, primary, fallback)
        caplog.clear()
        started = time.perf_counter()
        with caplog.at_level(logging.INFO, logger="rag.engine"):
            complete(engine)
        return (time.perf_counter() - started) * 1000, llm_call_latencies(caplog.records)

    direct_ms, _ = timed(stub_client(good_reply(sha)), None)
    failover_ms, by_role = timed(stub_client(side_effect=rate_limit("30")), stub_client(good_reply(sha)))
    overhead = failover_ms - direct_ms
    with capsys.disabled():
        print(f"\n[failover overhead, mocked] direct={direct_ms:.2f} ms failover={failover_ms:.2f} ms "
              f"overhead={overhead:.2f} ms telemetry={by_role}")
    assert set(by_role) == {"primary", "fallback"}
    assert overhead < 250  # routing adds no wait of its own; only the two provider latencies in live use
