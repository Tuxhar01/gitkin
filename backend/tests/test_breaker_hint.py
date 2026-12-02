# Phase 9 (task 62): an explicit 429 reset hint sets the cooldown and breaker escalation never lengthens
# it. Injected clock and stub clients; no network, no real waiting.
# Validates: Requirements 57.1, 57.2, 57.3, 57.5, 57.6

from __future__ import annotations

import types

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from errors import ServiceError
from rag import provider_health as ph
from rag.provider_health import ProviderHealth
from tests.phase2_support import stub_client
from tests.test_provider_failover import Clock, ask, good_reply, make_engine, n_calls, rate_limit, repo  # noqa: F401

PROFILE = settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


def clamp(hint: float) -> float:
    """The expected cooldown of a hinted rate limit: the hint under the short-throttle cap, 1 s floor for 0."""
    return max(ph.ZERO_HINT_COOLDOWN_S, min(hint, ph.SHORT_THROTTLE_CAP_S)) if hint == 0 else min(hint, ph.SHORT_THROTTLE_CAP_S)


# Feature: necrocommit, Property 43: Rate-limit hint sets the cooldown regardless of streak
# **Validates: Requirements 57.1, 57.6**
@PROFILE
@given(hint=st.floats(0, 120, allow_nan=False), prior=st.lists(st.sampled_from(
    ["unavailable", "timeout", "connection", "rate_limited"]), max_size=8))
def test_property_43_hint_sets_cooldown_regardless_of_streak(hint, prior):
    health = ProviderHealth(Clock())
    for kind in prior:
        health.record_failure("primary", kind, None)  # any earlier streak, escalated or not
    streak_before = health.failure_streak("primary")
    applied = health.record_failure("primary", "rate_limited", hint)
    assert applied == clamp(hint)
    assert health.remaining("primary") == pytest.approx(clamp(hint))
    assert health.failure_streak("primary") == streak_before + 1  # still recorded for telemetry


@pytest.mark.parametrize("streak", [1, 2, 3, 6])
def test_429_retry_after_1_is_one_second_at_any_streak(streak):
    health = ProviderHealth(Clock())
    for _ in range(streak):
        assert health.record_failure("primary", "rate_limited", 1.0) == 1.0
    assert health.remaining("primary") == 1.0 and health.failure_streak("primary") == streak


def test_429_retry_after_1_after_503_streak_is_still_one_second():
    health = ProviderHealth(Clock())
    for _ in range(3):
        health.record_failure("primary", "unavailable")
    assert health.record_failure("primary", "rate_limited", 1.0) == 1.0


def test_zero_hint_keeps_the_one_second_floor_at_any_streak():
    health = ProviderHealth(Clock())
    for _ in range(4):
        assert health.record_failure("primary", "rate_limited", 0) == 1.0


def test_hinted_429_is_clamped_to_the_short_throttle_cap():
    health = ProviderHealth(Clock())
    health.record_failure("primary", "unavailable")
    assert health.record_failure("primary", "rate_limited", 500) == 120.0


def test_503_streak_still_escalates():
    health = ProviderHealth(Clock())
    assert [health.record_failure("primary", "unavailable") for _ in range(3)] == [30, 60, 120]


@pytest.mark.parametrize("kind", ["timeout", "connection"])
def test_timeout_and_connection_streaks_still_escalate(kind):
    health = ProviderHealth(Clock())
    assert [health.record_failure("primary", kind) for _ in range(3)] == [30, 60, 120]


def test_429_without_a_hint_still_escalates():
    health = ProviderHealth(Clock())
    assert [health.record_failure("primary", "rate_limited", None) for _ in range(3)] == [30, 60, 120]


def test_quota_exhausted_is_unchanged():
    health = ProviderHealth(Clock())
    assert health.record_failure("primary", "quota_exhausted", 1800) == 1800
    assert health.record_failure("primary", "quota_exhausted", 5000) == 3600  # quota cap


def test_hinted_429_does_not_leave_the_provider_not_ready_after_cooldown():
    clock = Clock()
    health = ProviderHealth(clock)
    health.record_failure("fallback", "rate_limited", 1.0)
    health.record_failure("fallback", "rate_limited", 1.0)
    assert not health.is_ready("fallback")  # cooling down
    clock.advance(1.5)
    assert health.is_ready("fallback") and health.failure_streak("fallback") == 2


def test_repeated_503_still_leaves_the_provider_not_ready_after_cooldown():
    clock = Clock()
    health = ProviderHealth(clock)
    health.record_failure("fallback", "unavailable")
    clock.advance(31)
    assert health.remaining("fallback") == 0 and not health.is_ready("fallback")


def test_hinted_429s_do_not_feed_a_later_503_escalation():
    health = ProviderHealth(Clock())
    for _ in range(3):
        health.record_failure("primary", "rate_limited", 1.0)
    assert health.record_failure("primary", "unavailable") == 30  # first unhinted failure


# ---------------------------------------------------------------------------
# Replay of the task 61 sequence
# ---------------------------------------------------------------------------

def test_replay_task_61_primary_hint_then_next_question_calls_groq(repo, tmp_path):  # noqa: F811
    sha, col = repo
    ok = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=good_reply(sha)))],
                               usage=None)
    primary = stub_client(side_effect=[rate_limit("1"), ok])
    fallback = stub_client("never")
    clock = Clock()
    engine, health = make_engine(tmp_path, col, primary, fallback, clock=clock)

    health.record_failure("primary", "unavailable")  # an earlier primary failure: the streak was 1
    clock.advance(31)
    for _ in range(4):  # the fallback failing repeatedly: 30, 60, 120, 240 s
        health.record_failure("fallback", "unavailable")
    assert health.remaining("fallback") == 240.0

    with pytest.raises(ServiceError) as info:  # injected 429 with a 1 s hint, fallback cooling down
        ask(engine)
    assert info.value.status == 429
    assert health.remaining("primary") == pytest.approx(1.0)  # old code: 60 s
    assert health.failure_streak("primary") == 2

    clock.advance(2)  # the next question, 2 s later
    result = ask(engine)
    assert result.status == "answered" and result.cited_shas == [sha]
    assert n_calls(primary) == 2 and n_calls(fallback) == 0
    assert health.remaining("fallback") > 200
