# Phase 11 (task 70): ordered provider chain in the engine. Stub clients and an injected clock only;
# no network calls.
# Validates: Requirements 61.4-61.14, 62.1-62.8

from __future__ import annotations

import asyncio
import logging
import types

import httpx
import openai
import pytest

from errors import ServiceError
from rag.contract import REFUSAL_TEXT
from rag.engine import RAG_Engine
from rag.provider_health import ProviderHealth
from tests.phase2_support import (alpha_commits, bravo_commits, build_and_ingest, contract_reply, engine_settings,
                                  make_store, patch_embeddings, stub_client)

GROQ_KEY = "gsk-SECRET-key-123"
CF_ACCOUNT = "ACCT0123456789secret"
CF_TOKEN = "cf-TOKEN-secret-456"
QUESTION = "Which database stores the ledger? zebra-marmalade-77"
REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
CHAIN = "groq_120b,cf_120b,groq_20b"
IDS = ("groq_120b", "cf_120b", "groq_20b")


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.t += seconds


def status_error(cls, status: int, headers: dict | None = None):
    return cls("upstream says no", response=httpx.Response(status, headers=headers or {}, request=REQUEST), body=None)


def rate_limit(retry_after: str | None = None):
    return status_error(openai.RateLimitError, 429, {"retry-after": retry_after} if retry_after else None)


def unavailable():
    return status_error(openai.APIStatusError, 503)


def timeout_error():
    return openai.APITimeoutError(request=REQUEST)


def good(sha: str) -> str:
    return contract_reply([{"text": "Storage uses SQLite for atomic transactions.", "basis": "documented",
                            "commits": [sha], "quote": "SQLite gives atomic transactions for transfers"}])


def unverifiable(sha: str) -> str:
    return contract_reply([{"text": "Storage uses Oracle.", "basis": "documented", "commits": [sha],
                            "quote": "Oracle gives magical transactions for everything"}])


def reply_object(content: str):
    message = types.SimpleNamespace(content=content)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)], usage=None)


def slow_stub(clock: Clock, seconds: float, *, exc=None, content: str | None = None):
    async def respond(**_kwargs):
        clock.t += seconds
        if exc is not None:
            raise exc
        return reply_object(content or "")
    return stub_client(side_effect=respond)


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    store = make_store(tmp_path)
    r, _, col = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    build_and_ingest(store, tmp_path, "bravo", bravo_commits())
    return r.sha_by_key["a1"], col


def make_engine(tmp_path, col, stubs: dict, *, providers: str = CHAIN, clock: Clock | None = None, **overrides):
    s = engine_settings(tmp_path)
    s.groq_api_key, s.cf_account_id, s.cf_api_token = GROQ_KEY, CF_ACCOUNT, CF_TOKEN
    s.llm_providers, s.llm_timeout_s = providers, 25.0
    s.llm_request_deadline_s, s.llm_max_provider_attempts = 45.0, None
    for name, value in overrides.items():
        setattr(s, name, value)
    clock = clock or Clock()
    health = ProviderHealth(clock=clock)
    engine = RAG_Engine(s, col, clients=stubs, health=health, sleep=clock.sleep, clock=clock)
    return engine, health, clock


def stubs_for(**by_id):
    return {pid: by_id.get(pid) or stub_client("never used") for pid in IDS}


def ask(engine):
    return asyncio.run(engine.answer(QUESTION))


def count(client) -> int:
    return client.chat.completions.create.call_count


def kwargs_of(client) -> dict:
    return client.chat.completions.create.call_args.kwargs


def test_primary_success_calls_no_other_provider(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    result = ask(engine)
    assert result.cited_shas == [sha] and result.status == "answered"
    assert (count(stubs["groq_120b"]), count(stubs["cf_120b"]), count(stubs["groq_20b"])) == (1, 0, 0)


def test_primary_429_gives_verified_answer_from_second(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=rate_limit()), cf_120b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    result = ask(engine)
    assert result.cited_shas == [sha] and result.status == "answered"
    assert (count(stubs["groq_120b"]), count(stubs["cf_120b"]), count(stubs["groq_20b"])) == (1, 1, 0)


def test_two_unavailable_then_third_answers(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=rate_limit()), cf_120b=stub_client(side_effect=unavailable()),
                      groq_20b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    result = ask(engine)
    assert result.cited_shas == [sha]
    assert [count(stubs[i]) for i in IDS] == [1, 1, 1]


def test_cooldown_is_skipped_then_recovers_after_clock_advances(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=[rate_limit(), reply_object(good(sha))]), cf_120b=stub_client(good(sha)))
    engine, health, clock = make_engine(tmp_path, col, stubs)
    ask(engine)
    assert health.remaining("groq_120b") > 0
    ask(engine)                                  # still cooling down: skipped, never called again
    assert count(stubs["groq_120b"]) == 1 and count(stubs["cf_120b"]) == 2
    clock.t += 31                                # default 429 cooldown is 30 s
    result = ask(engine)
    assert count(stubs["groq_120b"]) == 2 and count(stubs["cf_120b"]) == 2
    assert result.cited_shas == [sha] and health.remaining("groq_120b") == 0


def test_invalid_json_fails_over_to_next_provider(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client("this is not json at all"), cf_120b=stub_client(good(sha)))
    engine, health, _ = make_engine(tmp_path, col, stubs)
    result = ask(engine)
    assert result.cited_shas == [sha] and result.status == "answered"
    assert count(stubs["cf_120b"]) == 1
    assert health.last_failure_kind("groq_120b") == "invalid_output" and health.remaining("groq_120b") > 0


def test_every_provider_invalid_returns_refusal(repo, tmp_path):
    sha, col = repo
    stubs = {i: stub_client("not json") for i in IDS}
    engine, _, _ = make_engine(tmp_path, col, stubs)
    result = ask(engine)
    assert result.text == REFUSAL_TEXT and result.cited_shas == [] and result.claims == []
    assert [count(stubs[i]) for i in IDS] == [1, 1, 1]


def test_valid_but_unverifiable_answer_is_final(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(unverifiable(sha)), cf_120b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    result = ask(engine)
    assert result.text == REFUSAL_TEXT and result.cited_shas == [] and result.status == "unknown"
    assert result.dropped
    assert count(stubs["cf_120b"]) == 0 and count(stubs["groq_20b"]) == 0


def test_all_unavailable_returns_429_with_soonest_retry_after(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=rate_limit("7")), cf_120b=stub_client(side_effect=unavailable()),
                      groq_20b=stub_client(side_effect=unavailable()))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.status == 429 and info.value.retry_after == 7


def test_all_503_returns_503(repo, tmp_path):
    sha, col = repo
    stubs = {i: stub_client(side_effect=unavailable()) for i in IDS}
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.status == 503 and info.value.retry_after == 30
    with pytest.raises(ServiceError) as again:   # everything cooling down: no provider is called
        ask(engine)
    assert again.value.status == 503 and [count(stubs[i]) for i in IDS] == [1, 1, 1]


def test_deadline_shrinks_attempt_timeouts_and_skips_spent_providers(repo, tmp_path):
    sha, col = repo
    clock = Clock()
    stubs = stubs_for(groq_120b=slow_stub(clock, 40, exc=timeout_error()),
                      cf_120b=slow_stub(clock, 3, exc=timeout_error()))
    engine, _, _ = make_engine(tmp_path, col, stubs, clock=clock)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.status == 503
    assert kwargs_of(stubs["groq_120b"])["timeout"] == 25.0           # the provider timeout fits the deadline
    assert kwargs_of(stubs["cf_120b"])["timeout"] == pytest.approx(5.0)  # 45 - 40 s left, below its 35 s
    assert count(stubs["groq_20b"]) == 0                              # 2 s left: below the 3 s floor


def test_preflight_wait_counts_against_the_deadline(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(good(sha)))
    engine, health, clock = make_engine(tmp_path, col, stubs, providers="groq_120b",
                                        llm_request_deadline_s=22.0)
    key = RAG_Engine._quota_key(engine._chain[0])
    health.update_quota(key, 1000, 0, 19.0)          # empty window that resets in 19 s
    ask(engine)
    # waiting 19 s would leave 3 s... exactly the floor: waits, then calls with the remaining time.
    assert count(stubs["groq_120b"]) == 1 and kwargs_of(stubs["groq_120b"])["timeout"] == pytest.approx(3.0)
    assert clock.t == pytest.approx(1019.0)


def test_groq_models_have_separate_quota_scopes(repo, tmp_path):
    sha, col = repo
    engine, health, _ = make_engine(tmp_path, col, stubs_for(), providers="groq_120b,groq_20b")
    k120, k20 = (RAG_Engine._quota_key(p) for p in engine._chain)
    assert k120 != k20

    # 120b window empty: it is skipped, 20b answers.
    stubs = stubs_for(groq_120b=stub_client(good(sha)), groq_20b=stub_client(good(sha)))
    engine, health, _ = make_engine(tmp_path, col, stubs, providers="groq_120b,groq_20b")
    health.update_quota(k120, 1000, 0, 10.0)
    ask(engine)
    assert (count(stubs["groq_120b"]), count(stubs["groq_20b"])) == (0, 1)

    # 20b window empty: 120b is unaffected.
    stubs = stubs_for(groq_120b=stub_client(good(sha)), groq_20b=stub_client(good(sha)))
    engine, health, _ = make_engine(tmp_path, col, stubs, providers="groq_120b,groq_20b")
    health.update_quota(k20, 1000, 0, 10.0)
    ask(engine)
    assert (count(stubs["groq_120b"]), count(stubs["groq_20b"])) == (1, 0)


def test_attempt_cap_limits_calls(repo, tmp_path):
    sha, col = repo
    stubs = {i: stub_client(side_effect=unavailable()) for i in IDS}
    engine, _, _ = make_engine(tmp_path, col, stubs, llm_max_provider_attempts=2)
    with pytest.raises(ServiceError):
        ask(engine)
    assert [count(stubs[i]) for i in IDS] == [1, 1, 0]


def test_exhausted_provider_is_not_retried_within_a_request(repo, tmp_path):
    sha, col = repo
    stubs = {i: stub_client(side_effect=rate_limit("5")) for i in IDS}
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert [count(stubs[i]) for i in IDS] == [1, 1, 1] and info.value.status == 429


def test_every_provider_gets_the_same_repository_evidence(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=unavailable()), cf_120b=stub_client("not json"),
                      groq_20b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    ask(engine)
    sent = [kwargs_of(stubs[i])["messages"] for i in IDS]
    assert sent[0] == sent[1] == sent[2]
    text = " ".join(m["content"] for m in sent[0])
    assert "SQLite" in text and "PostgreSQL" not in text and "Redis" not in text   # bravo never leaks in


def test_request_fields_follow_each_provider_spec(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=unavailable()), cf_120b=stub_client(side_effect=unavailable()),
                      groq_20b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs, llm_reasoning_effort="low")
    ask(engine)
    groq, cf, small = (kwargs_of(stubs[i]) for i in IDS)
    assert cf["max_tokens"] == 4096 and "reasoning_effort" not in cf
    assert "max_tokens" not in groq and groq["reasoning_effort"] == "low" == small["reasoning_effort"]
    assert groq["response_format"] == {"type": "json_object"}
    assert groq["model"] == "openai/gpt-oss-120b" and cf["model"] == "@cf/openai/gpt-oss-120b"
    assert cf["timeout"] == 35.0


def test_user_output_limit_raises_cloudflare_max_tokens_only_when_larger(repo, tmp_path):
    sha, col = repo
    for limit, expected in ((8000, 8000), (500, 4096)):
        stubs = stubs_for(groq_120b=stub_client(side_effect=unavailable()), cf_120b=stub_client(good(sha)))
        engine, _, _ = make_engine(tmp_path, col, stubs, llm_max_output_tokens=limit)
        ask(engine)
        assert kwargs_of(stubs["cf_120b"])["max_tokens"] == expected
        assert kwargs_of(stubs["groq_120b"])["max_completion_tokens"] == limit


def test_sdk_clients_in_chain_mode_have_zero_retries_and_explicit_timeout(repo, tmp_path):
    sha, col = repo
    engine, _, _ = make_engine(tmp_path, col, {})
    assert set(engine._chain_clients) == set(IDS)
    for p in engine._chain:
        client = engine._chain_clients[p.id]
        assert client.max_retries == 0 and client.timeout == p.timeout_s


def test_telemetry_has_attempt_fields_and_no_secrets(repo, tmp_path, caplog):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=rate_limit()), cf_120b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with caplog.at_level(logging.INFO):
        ask(engine)
    calls = [r for r in caplog.records if r.getMessage().startswith("llm_call")]
    assert [(r.provider, r.outcome, r.attempt) for r in calls] == [("groq_120b", "failed", 1), ("cf_120b", "answered", 2)]
    assert calls[0].fallback_reason == "rate_limited" and calls[1].fallback_reason == "rate_limited"
    assert all(isinstance(r.latency_ms, int) and r.model for r in calls)
    assert any(r.getMessage().startswith("llm_chain outcome=answered attempts=2") for r in caplog.records)
    blob = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    for secret in (GROQ_KEY, CF_ACCOUNT, CF_TOKEN, "api.cloudflare.com", "api.groq.com", "zebra-marmalade"):
        assert secret not in blob


def test_health_aliases_and_invalid_output_escalation():
    clock = Clock()
    health = ProviderHealth(clock=clock)
    health.record_failure("primary", "unavailable")
    assert health.remaining("groq_120b") == health.remaining("primary") == 30.0
    assert [health.record_invalid_output("cf_120b") for _ in range(4)] == [5.0, 15.0, 45.0, 45.0]
    assert health.last_failure_kind("cf_120b") == "invalid_output"
    assert health.soonest_retry_after(["groq_120b", "cf_120b"]) == 30.0
    assert health.soonest_retry_after(["cf_120b"]) == 45.0
    assert health.soonest_retry_after(["groq_20b"]) == 0.0
    health.record_success("cf_120b")
    assert health.remaining("cf_120b") == 0.0 and health.record_invalid_output("cf_120b") == 5.0


# ----- Non-transient errors fail over in chain mode (task 70 follow-up) -----

def http_error(status: int):
    return status_error(openai.APIStatusError, status)


@pytest.mark.parametrize("status", [401, 402])
def test_non_transient_error_fails_over_and_disables_provider(repo, tmp_path, status):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=http_error(status)),
                      cf_120b=stub_client(side_effect=[reply_object(good(sha)), reply_object(good(sha))]))
    engine, health, clock = make_engine(tmp_path, col, stubs)
    result = ask(engine)
    assert result.cited_shas == [sha] and result.status == "answered"
    assert (count(stubs["groq_120b"]), count(stubs["cf_120b"])) == (1, 1)
    assert health.remaining("groq_120b") > 600
    result = ask(engine)
    assert result.cited_shas == [sha]
    assert (count(stubs["groq_120b"]), count(stubs["cf_120b"])) == (1, 2)  # disabled provider skipped
    clock.t += 3601
    assert health.remaining("groq_120b") == 0


@pytest.mark.parametrize("status", [400, 401, 403])
def test_all_providers_non_transient_gives_legacy_mapping(repo, tmp_path, status):
    sha, col = repo
    stubs = {i: stub_client(side_effect=http_error(status)) for i in IDS}
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert (info.value.status, info.value.code, info.value.retry_after) == (503, "LLM_UNAVAILABLE", 15)
    assert [count(stubs[i]) for i in IDS] == [1, 1, 1]


def test_all_providers_404_gives_config_error(repo, tmp_path):
    sha, col = repo
    stubs = {i: stub_client(side_effect=http_error(404)) for i in IDS}
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert (info.value.status, info.value.code) == (503, "LLM_CONFIG_ERROR")


def test_mixed_401_then_429_gives_429_with_retry_after(repo, tmp_path):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=http_error(401)),
                      cf_120b=stub_client(side_effect=rate_limit("7")),
                      groq_20b=stub_client(side_effect=http_error(403)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.status == 429 and info.value.retry_after == 7


def test_disabled_diagnostic_has_no_secrets(repo, tmp_path, caplog):
    sha, col = repo
    stubs = stubs_for(groq_120b=stub_client(side_effect=http_error(401)), cf_120b=stub_client(good(sha)))
    engine, _, _ = make_engine(tmp_path, col, stubs)
    with caplog.at_level(logging.INFO):
        ask(engine)
    lines = [r for r in caplog.records if r.getMessage().startswith("llm_provider_disabled")]
    assert len(lines) == 1
    assert "provider=groq_120b status=401 code=LLM_UNAVAILABLE" in lines[0].getMessage()
    blob = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    for secret in (GROQ_KEY, CF_ACCOUNT, CF_TOKEN, "api.cloudflare.com", "api.groq.com", "zebra-marmalade"):
        assert secret not in blob
