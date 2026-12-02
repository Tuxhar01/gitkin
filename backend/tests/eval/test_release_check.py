"""Offline tests for the task 66 release-check plan and injected error. No network calls.

Validates: Requirements 59.8, 59.9, 59.10
"""

from __future__ import annotations

from rag.provider_health import classify, failure_hint, KIND_RATE_LIMITED
from tests.eval import run_release_check as rc


def test_plan_mix_and_pacing():
    plan = rc.build_plan()
    qs = rc.rss.all_questions()
    assert 8 <= len([p for p in plan if p.phase in ("normal", "recovery")]) <= 10
    assert any(p.mode == "voice" for p in plan)
    assert sum(qs[p.qid]["answerability"] == "unanswerable" for p in plan if p.phase == "normal") == 2
    assert any(qs[p.qid]["repo"] == "beacon" for p in plan)
    assert [p.phase for p in plan[-3:]] == ["inject", "immediate", "recovery"]
    assert next(p for p in plan if p.phase == "immediate").gap_s == 0
    assert all(10 <= p.gap_s <= 20 for p in plan if p.phase in ("normal", "inject") and p.seq > 1)
    assert rc.build_plan() == plan


def test_injected_tpm_429_is_rate_limited_with_12s_hint():
    err = rc.injected_tpm_429()
    assert classify(err) == KIND_RATE_LIMITED
    assert failure_hint(err) == 12.0
    assert err.response.status_code == 429
