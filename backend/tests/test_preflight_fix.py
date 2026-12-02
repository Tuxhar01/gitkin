# Phase 9 (task 60): linear refill, call-first margin, healthy-fallback routing, circuit breaker and
# the bounded wait. Stub clients with raw-response headers and an injected clock; no network, no real waiting.
# Validates: Requirements 56.1, 56.2, 56.3, 56.4, 56.5, 56.6, 56.7, 56.8, 56.9, 56.10, 56.11, 56.12, 56.13,
# 56.14, 56.15, 56.16, 56.17, 56.18

from __future__ import annotations

import asyncio
import logging
import math
import threading

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from errors import ServiceError
from rag import provider_health as ph
from rag.provider_health import ProviderHealth
from tests.phase2_support import stub_client
from tests.test_provider_failover import (Clock, good_reply, make_engine, n_calls, rate_limit, status_error,
                                          ask)
from tests.test_quota_aware import Sleeper, complete, quota_engine, raw_client, repo  # noqa: F401

PROFILE = settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])

LOW_HEADERS = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "600",
               "x-ratelimit-reset-tokens": "60s"}


def big(chars: int) -> list[dict]:
    return [{"role": "user", "content": "x" * chars}]


# ---------------------------------------------------------------------------
# Linear refill
# ---------------------------------------------------------------------------

def test_refill_formula_and_snapshot_without_limit():
    clock = Clock()
    health = ProviderHealth(clock)
    health.update_quota("primary", 8000, 600, 60.0)
    assert health.refilled_remaining("primary") == 600
    clock.advance(15)
    assert health.refilled_remaining("primary") == pytest.approx(600 + 7400 * 15 / 60)
    assert health.quota_remaining("primary") == 600  # the snapshot read is unchanged
    health.update_quota("fallback", None, 300, 60.0)  # unknown limit: the snapshot
    clock.advance(30)
    assert health.refilled_remaining("fallback") == 300
    clock.advance(31)  # window passed: no live window
    assert health.refilled_remaining("primary") is None and health.refilled_remaining("never") is None


# Feature: necrocommit, Property 40: Refilled remaining is monotone and bounded
# **Validates: Requirements 56.1, 56.17**
@PROFILE
@given(limit=st.integers(1, 10**6), data=st.data(), reset=st.floats(0.5, 3600, allow_nan=False),
       times=st.lists(st.floats(0, 3600, allow_nan=False), min_size=2, max_size=8))
def test_property_40_refill_is_monotone_and_bounded(limit, data, reset, times):
    remaining = data.draw(st.integers(0, limit))
    clock = Clock()
    health = ProviderHealth(clock)
    health.update_quota("primary", limit, remaining, reset)
    start = clock.t
    last = None
    for t in sorted(times):
        clock.t = start + min(t, reset - 1e-6)  # stay inside the live window
        value = health.refilled_remaining("primary")
        assert value is not None and remaining <= value <= limit
        assert last is None or value >= last
        last = value


# ---------------------------------------------------------------------------
# Call-first margin
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 42: Call-first margin rule
# **Validates: Requirements 56.3, 56.5**
@PROFILE
@given(limit=st.integers(1, 20000), data=st.data(), elapsed=st.floats(0, 59, allow_nan=False),
       estimate=st.integers(0, 40000), fallback_ready=st.booleans())
def test_property_42_margin_rule(limit, data, elapsed, estimate, fallback_ready):
    remaining = data.draw(st.integers(0, limit))
    clock = Clock()
    health = ProviderHealth(clock)
    health.update_quota("primary", limit, remaining, 60.0)
    clock.advance(elapsed)
    refilled, reset_in = health.refilled_remaining("primary"), health.quota_reset_in("primary")
    decision, retry, _ = ph.preflight_verdict(refilled, reset_in, estimate, fallback_ready)
    if estimate <= refilled * 1.15:
        assert (decision, retry) == (ph.DECISION_CALL, 0)
    else:
        assert decision != ph.DECISION_CALL or (not fallback_ready and reset_in > 20)
        assert decision != ph.DECISION_REJECT  # an estimate alone never rejects


def test_margin_boundary():
    # refilled 1000: 1150 is within the 15 percent margin, 1151 is not.
    assert ph.preflight_verdict(1000.0, 5.0, 1150, False)[0] == ph.DECISION_CALL
    assert ph.preflight_verdict(1000.0, 5.0, 1151, False)[0] == ph.DECISION_WAIT
    assert ph.preflight_verdict(1000.0, 5.0, 1151, True)[0] == ph.DECISION_FALLBACK
    assert ph.preflight_verdict(None, None, 10**6, False)[0] == ph.DECISION_CALL  # no window never blocks


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------

def test_breaker_steps_cap_and_success_reset():
    health = ProviderHealth(Clock())
    seen = [health.record_failure("fallback", "unavailable") for _ in range(7)]
    assert seen == [30, 60, 120, 240, 600, 600, 600]  # first failure is the old 30 s default
    assert health.failure_streak("fallback") == 7 and not health.is_ready("fallback")
    health.record_success("fallback")
    assert health.failure_streak("fallback") == 0 and health.is_ready("fallback")
    assert health.record_failure("fallback", "timeout") == 30


def test_first_failure_is_unchanged_and_longer_retry_after_wins():
    health = ProviderHealth(Clock())
    assert health.record_failure("primary", "rate_limited", 5) == 5  # same as before the breaker
    assert health.record_failure("primary", "rate_limited", 100) == 100  # longer hint beats step 60
    # Task 62 change: this line used to expect 120 (step 120 beating a 7 s 429 hint). That encoded
    # escalation over an explicit 429 Retry-After (Requirement 57.4), so a hinted 429 now gets its hint.
    assert health.record_failure("primary", "rate_limited", 7) == 7
    assert health.record_failure("primary", "quota_exhausted", 1800) == 1800  # beyond the 600 s cap
    assert health.record_failure("primary", "non_transient") == 0 and health.failure_streak("primary") == 4


def test_non_transient_failure_does_not_touch_the_streak():
    health = ProviderHealth(Clock())
    health.record_failure("fallback", "unavailable")
    health.record_failure("fallback", "non_transient")
    assert health.failure_streak("fallback") == 1


OPS = st.one_of(st.just(("ok", None)),
                st.tuples(st.sampled_from(["unavailable", "timeout", "connection", "rate_limited"]),
                          st.one_of(st.none(), st.floats(0, 300, allow_nan=False))))


# Feature: necrocommit, Property 41: Breaker cooldown escalates, is capped and resets
# **Validates: Requirements 56.8, 56.9, 56.10**
@PROFILE
@given(ops=st.lists(OPS, min_size=1, max_size=25))
def test_property_41_breaker_escalates_caps_and_resets(ops):
    health = ProviderHealth(Clock())
    streak = 0  # every transient failure (telemetry)
    breaker = 0  # failures without a usable 429 hint (drives escalation)
    # Cooldown model: a failure whose cooldown is 0 s (for example a 503 with a 0 s hint) never
    # clears or shortens a cooldown that is still running, so the remaining time stays at its
    # previous value. A positive cooldown replaces it. The clock is fixed in this test.
    # Saved Hypothesis example: ops=[('rate_limited', 0.0), ('unavailable', 0.0)].
    left = 0.0

    def expect_left(applied):
        nonlocal left
        left = applied if applied > 0 else left
        return left

    for kind, hint in ops:
        if kind == "ok":
            health.record_success("fallback")
            streak = breaker = 0
            left = 0.0
            assert health.failure_streak("fallback") == 0 and health.remaining("fallback") == 0
            continue
        streak += 1
        base = ph.cooldown_seconds(kind, hint)
        if kind == "rate_limited" and hint == 0:
            base = 1.0
        applied = health.record_failure("fallback", kind, hint)
        if kind == "rate_limited" and hint is not None:
            # Task 62 change: a hinted 429 used to escalate here (Requirement 57.4); now the hint is final.
            assert applied == base and health.remaining("fallback") == pytest.approx(expect_left(applied))
            assert health.failure_streak("fallback") == streak
            continue
        breaker += 1
        expected = base if breaker == 1 else max(base, ph.ESCALATION_STEPS_S[min(breaker, 5) - 1])
        assert applied == expected and health.remaining("fallback") == pytest.approx(expect_left(applied))
        assert health.failure_streak("fallback") == streak
        if breaker >= 5 and (hint is None or hint <= 120):
            assert applied == 600  # the cap, unless a longer Retry-After wins


def test_threaded_streak_counts_every_failure():
    health = ProviderHealth(Clock())
    threads = [threading.Thread(target=lambda: [health.record_failure("fallback", "timeout") for _ in range(100)])
               for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert health.failure_streak("fallback") == 800 and health.remaining("fallback") == 600
    health.record_success("fallback")
    assert health.failure_streak("fallback") == 0


def test_threaded_roles_do_not_mix():
    health = ProviderHealth(Clock())
    roles = {"primary": 3, "fallback": 6}
    threads = [threading.Thread(target=lambda r=r, n=n: [health.record_failure(r, "unavailable") for _ in range(n)])
               for r, n in roles.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert (health.failure_streak("primary"), health.remaining("primary")) == (3, 120)
    assert (health.failure_streak("fallback"), health.remaining("fallback")) == (6, 600)


# ---------------------------------------------------------------------------
# Engine routing: unhealthy fallback, call-first and the bounded wait
# ---------------------------------------------------------------------------

def test_unhealthy_fallback_is_not_used_for_rerouting(tmp_path):
    # Fallback failed once and its 30 s cooldown lapsed, so the streak is still 1: not ready.
    primary, fallback = stub_client("from primary"), stub_client("from fallback")
    sleeper = Sleeper()
    engine, health, clock = quota_engine(tmp_path, primary, fallback, sleeper=sleeper)
    health.record_failure("fallback", "unavailable")
    clock.advance(31)
    assert health.remaining("fallback") == 0 and not health.is_ready("fallback")
    health.update_quota("primary", 8000, 100, 45.0)  # estimate far over the margin, reset > 20 s
    assert complete(engine) == "from primary"
    assert (n_calls(primary), n_calls(fallback)) == (1, 0) and sleeper.calls == []


def test_healthy_fallback_is_used_when_over_margin(tmp_path):
    primary, fallback = stub_client("p"), stub_client("f")
    engine, health, _ = quota_engine(tmp_path, primary, fallback)
    health.update_quota("primary", 8000, 100, 45.0)
    assert complete(engine) == "f" and (n_calls(primary), n_calls(fallback)) == (0, 1)


def test_fallback_recovers_after_a_success(tmp_path):
    primary, fallback = stub_client(side_effect=rate_limit("30")), stub_client("f")
    engine, health, clock = quota_engine(tmp_path, primary, fallback)
    health.record_failure("fallback", "unavailable")
    clock.advance(31)
    assert complete(engine) == "f"  # primary 429, the unready fallback is still tried as a last resort
    assert health.failure_streak("fallback") == 0 and health.is_ready("fallback")


@pytest.mark.parametrize("reset,waits", [(20.0, [20]), (19.2, [20]), (7.0, [7]), (20.5, [])])
def test_bounded_wait_once_at_most_20_seconds(tmp_path, reset, waits):
    primary = stub_client(side_effect=rate_limit("30"))  # the call after the wait fails; no second wait
    fallback = stub_client("f")
    sleeper = Sleeper()
    engine, health, clock = quota_engine(tmp_path, primary, None, sleeper=sleeper)
    sleeper.clock = clock
    health.update_quota("primary", 8000, 100, reset)
    with pytest.raises(ServiceError):
        complete(engine)
    assert [math.ceil(w) for w in sleeper.calls] == waits and all(w <= 20 for w in sleeper.calls)
    assert n_calls(primary) == 1 and n_calls(fallback) == 0


def test_wait_with_unready_fallback_then_primary_answers(tmp_path):
    primary, fallback = stub_client("from primary"), stub_client("f")
    sleeper = Sleeper()
    engine, health, clock = quota_engine(tmp_path, primary, fallback, sleeper=sleeper)
    sleeper.clock = clock
    health.record_failure("fallback", "unavailable")
    health.update_quota("primary", 8000, 100, 12.0)
    assert complete(engine) == "from primary"
    assert sleeper.calls == [12] and (n_calls(primary), n_calls(fallback)) == (1, 0)


def test_primary_429_cooldown_still_routes_to_the_fallback(tmp_path):
    primary, fallback = stub_client("p"), stub_client("f")
    engine, health, _ = quota_engine(tmp_path, primary, fallback)
    health.record_failure("primary", "rate_limited", 20)
    assert complete(engine) == "f" and (n_calls(primary), n_calls(fallback)) == (0, 1)


def test_primary_429_cooldown_without_fallback_is_a_429(tmp_path):
    engine, health, _ = quota_engine(tmp_path, stub_client("p"))
    health.record_failure("primary", "rate_limited", 20)
    with pytest.raises(ServiceError) as info:
        complete(engine)
    assert info.value.status == 429 and info.value.retry_after == 20


def test_preflight_log_line_has_decision_reason_streak_and_no_secrets(tmp_path, caplog):
    engine, health, clock = quota_engine(tmp_path, stub_client("p"), stub_client("f"))
    health.record_failure("fallback", "unavailable")
    health.record_failure("fallback", "unavailable")
    clock.advance(70)
    health.update_quota("primary", 8000, 100, 45.0)
    with caplog.at_level(logging.INFO, logger="rag.engine"):
        complete(engine)
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("preflight "))
    assert line == "preflight decision=call reason=over_margin_reset_too_long fallback_streak=2"
    assert "key" not in caplog.text.lower() and "http" not in caplog.text.lower()


# ---------------------------------------------------------------------------
# Replay of the task 58 failure sequence
# ---------------------------------------------------------------------------

def test_replay_task_58_sequence_calls_groq_and_answers(repo, tmp_path):
    sha, col = repo
    primary, create = raw_client(good_reply(sha), LOW_HEADERS)
    fallback = stub_client(side_effect=status_error(503))  # a failing fallback that must not be used
    clock = Clock()
    engine, health = make_engine(tmp_path, col, primary, fallback, clock=clock)
    engine._sleep = Sleeper(clock)

    assert ask(engine).status == "answered"  # Groq success leaves 600 of 8000 tokens
    assert health.quota_remaining("primary") == 600
    health.record_failure("fallback", "unavailable")  # the earlier Gemini failure
    clock.advance(31)  # its cooldown lapsed, streak stays 1
    assert health.remaining("fallback") == 0 and health.failure_streak("fallback") == 1

    clock.advance(15)  # the gap before the next question
    assert health.refilled_remaining("primary") > 2000
    result = ask(engine)  # old code: 600 < estimate, reset 45 s, fallback "ready" -> failing fallback
    assert result.status == "answered" and result.cited_shas == [sha]
    assert create.call_count == 2 and n_calls(fallback) == 0


def test_replay_burst_with_fallback_in_cooldown_calls_groq(repo, tmp_path):
    sha, col = repo
    primary, create = raw_client(good_reply(sha), {**LOW_HEADERS, "x-ratelimit-remaining-tokens": "100"})
    fallback = stub_client("never")
    clock = Clock()
    engine, health = make_engine(tmp_path, col, primary, fallback, clock=clock)
    health.record_failure("fallback", "unavailable")  # cooling down
    health.update_quota("primary", 8000, 100, 45.0)
    for _ in range(5):
        assert ask(engine).status == "answered"  # old code: a 429 reject for each
    assert create.call_count == 5 and n_calls(fallback) == 0


def test_replay_primary_429_during_burst_sets_cooldown_then_fallback_when_healthy(repo, tmp_path):
    sha, col = repo
    primary = stub_client(side_effect=rate_limit("20"))
    fallback = stub_client(good_reply(sha))
    engine, health = make_engine(tmp_path, col, primary, fallback)
    assert ask(engine).status == "answered" and health.remaining("primary") == 20
    assert ask(engine).status == "answered" and (n_calls(primary), n_calls(fallback)) == (1, 2)
