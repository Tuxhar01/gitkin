"""Offline tests for the task 72 chain-acceptance runner wiring. No network calls.

Validates: Requirements 64.2, 64.7, 64.8
"""

from __future__ import annotations

import asyncio
import types

from rag.provider_health import KIND_RATE_LIMITED, classify, failure_hint
from tests.eval import run_chain_acceptance as ca


def test_scenarios_are_wired_to_known_questions_and_chain_ids():
    qs = ca.rss.all_questions()
    ids = [s.sid for s in ca.SCENARIOS]
    assert len(ids) == len(set(ids))
    for s in ca.SCENARIOS:
        assert s.qid in qs and qs[s.qid]["answerability"] == "answerable"
        assert set(s.inject) <= set(ca.CHAIN) and set(s.expect_fired) <= set(s.inject)
        assert s.expect_provider in (None, *ca.CHAIN)
    assert {s.expect_provider for s in ca.SCENARIOS} >= set(ca.CHAIN)
    assert {qs[s.qid]["repo"] for s in ca.SCENARIOS if s.sid.startswith("7")} == {"beacon"}


def test_injected_429_carries_the_hint_and_503_is_transient():
    err = ca.injected_error(("429", 3))
    assert classify(err) == KIND_RATE_LIMITED and failure_hint(err) == 3.0
    assert ca.injected_error(("503",)).status_code == 503


def _fake_real(content="{}"):
    calls = []

    async def create(**kw):
        calls.append(kw)
        resp = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content))],
                                     usage=types.SimpleNamespace(total_tokens=10, prompt_tokens=7, completion_tokens=3))
        return types.SimpleNamespace(headers={"cf-ai-neurons": "5.5"}, parse=lambda: resp)

    real = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(
        with_raw_response=types.SimpleNamespace(create=create))))
    return real, calls


def test_proxy_injects_once_then_forwards_and_meters():
    led = ca.Ledger()
    real, calls = _fake_real()
    proxy = ca.ChainProxy("cf_120b", real, led)
    create = proxy.chat.completions.with_raw_response.create
    assert asyncio.iscoroutinefunction(create)
    led.arm({"cf_120b": ("503",)})
    try:
        asyncio.run(create(model="m"))
        raise AssertionError("expected the injected error")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 503
    assert led.fired == ["cf_120b"] and not calls
    raw = asyncio.run(create(model="m"))
    raw.parse()
    assert len(calls) == 1 and led.calls[0]["neurons"] == 5.5 and led.calls[0]["tokens"] == 10


def test_proxy_invalid_reply_is_non_json_without_a_real_call():
    led = ca.Ledger()
    real, calls = _fake_real()
    proxy = ca.ChainProxy("groq_120b", real, led)
    led.arm({"groq_120b": ("invalid",)})
    raw = asyncio.run(proxy.chat.completions.with_raw_response.create(model="m"))
    content = raw.parse().choices[0].message.content
    assert not content.lstrip().startswith("{") and not calls and led.fired == ["groq_120b"]


def test_parse_log_line_and_genuine_vs_injected():
    rec = ca.parse_log_line("llm_call provider=groq_120b model=m latency_ms=5 fallback_reason=rate_limited outcome=failed attempt=1")
    assert rec["kind"] == "llm_call" and rec["outcome"] == "failed"
    assert ca.parse_log_line("something else") is None
    recs = [rec, dict(rec, provider="cf_120b")]
    assert ca.genuine_failures(recs, ["groq_120b"]) == [{"provider": "cf_120b", "outcome": "failed", "reason": "rate_limited"}]


def _ok_rec(**kw):
    base = {"http_status": 200, "status": "answered", "verified_claims": 2, "answered_by": "cf_120b",
            "citations_in_asked_repo": True, "retrieved_other_repo": 0, "injected_fired": ["groq_120b"],
            "telemetry_raw": [], "genuine_failures": []}
    base.update(kw)
    return base


def test_evaluate_requires_verified_answer_from_expected_provider():
    sc = next(s for s in ca.SCENARIOS if s.sid == "2")
    assert ca.evaluate(sc, _ok_rec())[0]
    assert not ca.evaluate(sc, _ok_rec(answered_by="groq_20b"))[0]
    assert not ca.evaluate(sc, _ok_rec(verified_claims=0))[0]          # HTTP 200 alone is not success
    assert not ca.evaluate(sc, _ok_rec(status="unknown"))[0]
    assert not ca.evaluate(sc, _ok_rec(injected_fired=[]))[0]
    assert not ca.evaluate(sc, _ok_rec(citations_in_asked_repo=False))[0]


def test_evaluate_all_unavailable_needs_retry_after_and_no_real_calls():
    sc = next(s for s in ca.SCENARIOS if s.sid == "6")
    good = {"http_status": 429, "retry_after_s": 5, "injected_fired": list(ca.CHAIN), "real_calls": [], "genuine_failures": []}
    assert ca.evaluate(sc, good)[0]
    assert not ca.evaluate(sc, dict(good, http_status=200))[0]
    assert not ca.evaluate(sc, dict(good, retry_after_s=None))[0]
    assert not ca.evaluate(sc, dict(good, real_calls=["groq_20b"]))[0]


def test_budget_guards_and_wait():
    assert ca.neuron_guard(0, None, 1) and not ca.neuron_guard(5950, None, 1)
    assert ca.groq_guard(0, 1) and not ca.groq_guard(39_000, 1)
    slept = []
    health = types.SimpleNamespace(remaining=lambda i: 2.0 if i == "groq_120b" else 0.0)
    assert ca.wait_cleared(health, ca.CHAIN, sleep=slept.append) == 2.5 and slept == [2.5]
    assert ca.wait_cleared(health, (), sleep=slept.append) == 0.0


def test_scrub_masks_account_id_and_keys():
    acct = "a" * 32
    text = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1 key gsk_abc123 {acct}"
    out = ca.scrub(text, [(acct, ca.ACCOUNT_PLACEHOLDER)])
    assert acct not in out and "gsk_abc123" not in out and ca.ACCOUNT_PLACEHOLDER in out
