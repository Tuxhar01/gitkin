"""Offline tests for the pure parts of run_chain_sessions (no network, no provider call)."""

from tests.eval import run_chain_sessions as rcs
from tests.eval import run_sustained_session as rss


def _rec(**kw):
    base = {"http_status": 200, "status": "answered", "verified_claims": 2, "citations_in_asked_repo": True,
            "retrieved_other_repo": 0, "answerability": "answerable", "citations": ["a03"], "session": "A", "seq": 1,
            "qid": "q01", "latency_s": 1.0, "t_start": 0.0, "answered_by": "groq_120b", "provider_calls": [],
            "failures": [], "skipped": []}
    base.update(kw)
    return base


def test_plan_a_meets_the_task_mix():
    plan = rcs.plan_a()
    qs = rss.all_questions()
    assert len(plan) >= 20 and all(i["gap_s"] == 0 for i in plan)
    assert sum(i["mode"] == "voice" for i in plan) >= 2
    assert sum(qs[i["qid"]]["repo"] == "beacon" for i in plan) >= 2
    cats = {qs[i["qid"]]["category"] for i in plan}
    assert {"multi_commit_evolution", "documented_decision", "unanswerable"} <= cats
    assert all(i["qid"] in qs for i in plan)


def test_judge_plans_are_seeded_short_and_differ():
    plans = {n: rcs.judge_plan(n, sd, q) for n, sd, q in rcs.JUDGES}
    assert plans["B1"] == rcs.judge_plan("B1", 1101, rcs.JUDGES[0][2])
    for p in plans.values():
        assert 6 <= len(p) <= 8 and p[0]["gap_s"] == 0
        assert all(0 <= i["gap_s"] <= 5 for i in p)
    assert len({tuple(i["qid"] for i in p) for p in plans.values()}) == 3


def test_classify_never_counts_http_200_alone():
    assert rcs.classify(_rec()) == "success"
    assert rcs.classify(_rec(verified_claims=0)) == "unverified"
    assert rcs.classify(_rec(citations_in_asked_repo=False)) == "unverified"
    assert rcs.classify(_rec(status="unknown", citations=[])) == "wrong_refusal"
    assert rcs.classify(_rec(http_status=429)) == "error"
    refusal = _rec(answerability="unanswerable", status="unknown", citations=[], verified_claims=0)
    assert rcs.classify(refusal) == "correct_refusal"
    assert rcs.classify(_rec(answerability="unanswerable")) == "wrong_answer"
    assert rcs.is_success("correct_refusal") and not rcs.is_success("wrong_refusal")


def test_attempts_and_summary():
    raw = [{"kind": "llm_call", "provider": "groq_120b", "outcome": "skipped_cooldown"},
           {"kind": "llm_call", "provider": "cf_120b", "outcome": "failed", "fallback_reason": "timeout"},
           {"kind": "llm_call", "provider": "groq_20b", "outcome": "answered"}]
    a = rcs.attempts_of(raw)
    assert a["attempts"] == 2 and a["tried"] == ["cf_120b", "groq_20b"] and a["skipped"] == ["groq_120b:skipped_cooldown"]
    r1 = _rec(class_="x")
    r1["class"] = "success"
    r2 = _rec(http_status=503, seq=2, t_start=5.0, answered_by=None)
    r2["class"] = "error"
    r3 = _rec(seq=3, t_start=9.0, answered_by="cf_120b", provider_calls=[{"provider": "cf_120b", "neurons": 100.0, "tokens": 5}])
    r3["class"] = "success"
    s = rcs.summarize([r1, r2, r3])
    assert s["successes"] == 2 and s["success_rate"] == 0.667 and s["failovers"] == 1
    assert s["cf_neurons"] == 100.0 and s["recovery"][0]["seconds"] == 4.0


def test_budget_guard():
    assert rcs.budget_blocked(0, 1000, 0.0, None)  # cap below one call estimate
    assert rcs.budget_blocked(0, 110_000, 0.0, None) is None
    assert "Cloudflare" in rcs.budget_blocked(0, 110_000, rcs.NEURON_CAP - 10, 143.0)


CHAIN = ("groq_120b", "cf_120b", "groq_20b")


def test_one_daily_exhausted_provider_does_not_stop_the_run():
    assert rcs.stop_reason(CHAIN, {"groq_120b"}, set(), {}, 0.0, None) is None
    assert rcs.stop_reason(CHAIN, {"groq_120b", "cf_120b"}, set(), {}, 0.0, None) is None


def test_stops_only_when_every_provider_is_exhausted_or_disabled():
    assert rcs.stop_reason(CHAIN, {"groq_120b", "cf_120b"}, {"groq_20b"}, {}, 0.0, None)
    assert rcs.stop_reason(CHAIN, set(CHAIN), set(), {}, 0.0, None)
    assert not rcs.all_providers_unavailable(CHAIN, {"groq_120b"}, {"cf_120b"})
    assert not rcs.all_providers_unavailable((), set(), set())


def test_per_provider_guards_trip():
    assert "groq_20b" in rcs.stop_reason(CHAIN, {"groq_120b"}, set(), {"groq_20b": 38_000}, 0.0, None)
    assert "Cloudflare" in rcs.stop_reason(CHAIN, {"groq_120b"}, set(), {}, rcs.NEURON_CAP - 10, 143.0)
    # an exhausted provider is no longer spending, so its guard does not stop the run
    assert rcs.stop_reason(CHAIN, {"groq_20b"}, set(), {"groq_20b": 39_900}, 0.0, None) is None


def test_ledger_tracks_every_daily_limit_provider():
    from tests.eval import run_chain_acceptance as rca
    led = rca.Ledger()
    assert led.daily_limit_providers == set()


def test_out_tag_cannot_reuse_existing_names():
    import pytest
    with pytest.raises(SystemExit):
        rcs.main(["--skip-a", "--only", "B2", "--out-tag", rcs.TAG_B])
