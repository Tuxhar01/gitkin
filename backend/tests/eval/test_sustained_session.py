"""Offline tests for the sustained-session plan builder and budget stop. No network calls.

Validates: Requirements 54.2, 54.3, 54.8
"""

from __future__ import annotations

from tests.eval import run_sustained_session as rss


def test_plan_is_seeded_and_deterministic():
    assert rss.build_plan(7) == rss.build_plan(7)
    assert [p.gap_s for p in rss.build_plan(7)] != [p.gap_s for p in rss.build_plan(8)]


def test_plan_mix_and_timing():
    plan = rss.build_plan()
    qs = rss.all_questions()
    assert len(plan) >= 20
    assert all(p.qid in qs for p in plan)
    assert sum(p.mode == "voice" for p in plan) >= 3
    assert 1 <= sum(p.force_failover for p in plan) <= 2
    cats = {qs[p.qid]["answerability"] for p in plan}
    assert {"answerable", "unanswerable", "partial"} <= cats
    assert any(qs[p.qid]["category"] == "multi_commit_evolution" for p in plan)
    assert any(qs[p.qid]["category"] == "misleading_or_malicious" for p in plan)
    assert any(qs[p.qid]["repo"] == "beacon" for p in plan)
    burst = [p for p in plan if p.phase == "burst"]
    assert len(burst) == 5 and [p.seq for p in burst] == list(range(burst[0].seq, burst[0].seq + 5))
    assert all(p.gap_s == 0 for p in burst[1:])
    lo, hi = rss.GAP_RANGE_S
    assert all(lo <= p.gap_s <= hi for p in plan if p.phase == "realistic" and p.seq > 1)


def test_forced_failover_questions_plan_no_groq_tokens():
    plan = rss.build_plan()
    assert all(p.expected_tokens == 0 for p in plan if p.force_failover)
    assert rss.planned_tokens(plan) == rss.EXPECTED_TOKENS * sum(not p.force_failover for p in plan)
    assert rss.planned_tokens(plan) <= rss.DEFAULT_BUDGET


def test_budget_stop_and_percentile():
    assert not rss.budget_exceeded(70_000, 3_100, 75_000)
    assert rss.budget_exceeded(72_000, 3_100, 75_000)
    assert rss.percentile([], 50) is None
    assert rss.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 50) == 5
    assert rss.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 10

def test_tag_default_keeps_first_session_name_and_no_fallback_flag():
    ns = rss.parse_args([])
    assert ns.tag == "phase9_sustained_session" and ns.no_fallback is False
    ns = rss.parse_args(["--tag", "phase9_sustained_session_after", "--no-fallback"])
    assert ns.tag == "phase9_sustained_session_after" and ns.no_fallback is True


def test_preflight_log_handler_captures_only_decision_lines():
    import logging
    with rss.PreflightLog() as h:
        log = logging.getLogger("rag.engine")
        log.info("preflight decision=%s reason=%s fallback_streak=%d", "call_primary", "ok", 0)
        log.info("llm_call provider=%s", "primary")
    assert h.lines == ["preflight decision=call_primary reason=ok fallback_streak=0"]
