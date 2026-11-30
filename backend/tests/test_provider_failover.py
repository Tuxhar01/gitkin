# Phase 8: cooldown-aware routing, SDK settings, error classification and telemetry.
# Stub clients and an injected clock only; no network calls.
# Validates: Requirements 35.1, 35.2, 35.3, 35.4, 35.5, 35.6, 35.7, 35.8, 36.1, 36.2, 36.3, 37.1, 37.2, 37.3, 37.4

from __future__ import annotations

import asyncio
import importlib
import logging
from unittest.mock import MagicMock

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from config import CHAT_MODEL
from errors import (LLM_CONFIG_ERROR, LLM_RATE_LIMITED, LLM_UNAVAILABLE, ServiceError)
from rag.contract import REFUSAL_TEXT
from rag.engine import RAG_Engine
from rag.provider_health import ProviderHealth, shared_health
from tests.phase2_support import (alpha_commits, build_and_ingest, contract_reply, engine_settings, make_store,
                                  patch_embeddings, stub_client)

PRIMARY_KEY = "test-primary-key-ABC"
FALLBACK_KEY = "test-fallback-key-XYZ"
FALLBACK_URL = "https://fallback.example.test/v1?token=urlsecret"
FALLBACK_MODEL = "fallback-model-1"
QUESTION = "Which database stores the ledger? zebra-marmalade-77"
REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def status_error(status: int, message: str = "upstream says no", headers: dict | None = None):
    cls = {400: openai.BadRequestError, 401: openai.AuthenticationError, 403: openai.PermissionDeniedError,
           404: openai.NotFoundError, 422: openai.UnprocessableEntityError, 429: openai.RateLimitError,
           503: openai.APIStatusError}[status]
    return cls(message, response=httpx.Response(status, request=REQUEST, headers=headers or {}), body=None)


def rate_limit(retry_after: str | None = None, message: str = "slow down"):
    return status_error(429, message, {"retry-after": retry_after} if retry_after else None)


def settings_for(tmp_path, *, fallback: bool = True):
    s = engine_settings(tmp_path)
    s.groq_api_key = PRIMARY_KEY
    s.llm_fallback_api_key = FALLBACK_KEY if fallback else None
    s.llm_fallback_base_url = FALLBACK_URL if fallback else None
    s.llm_fallback_model = FALLBACK_MODEL if fallback else None
    s.fallback_missing = [] if fallback else ["LLM_FALLBACK_API_KEY", "LLM_FALLBACK_BASE_URL", "LLM_FALLBACK_MODEL"]
    s.fallback_enabled = fallback
    return s


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    store = make_store(tmp_path)
    r, _, col = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    return r.sha_by_key["a1"], col


@pytest.fixture()
def clock():
    return Clock()


def good_reply(sha: str) -> str:
    return contract_reply([{"text": "Storage uses SQLite for atomic transactions.", "basis": "documented",
                            "commits": [sha], "quote": "SQLite gives atomic transactions for transfers"}])


def bad_quote_reply(sha: str) -> str:
    return contract_reply([{"text": "Storage uses Oracle.", "basis": "documented", "commits": [sha],
                            "quote": "Oracle gives magical transactions for everything"}])


def make_engine(tmp_path, col, primary, fallback=None, clock=None, health=None):
    health = health or ProviderHealth(clock=clock or Clock())
    engine = RAG_Engine(settings_for(tmp_path, fallback=fallback is not None), col, client=primary,
                        fallback_client=fallback, health=health)
    return engine, health


def ask(engine):
    return asyncio.run(engine.answer(QUESTION))


def n_calls(client) -> int:
    return client.chat.completions.create.call_count


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def test_primary_success_makes_no_fallback_call(repo, tmp_path):
    sha, col = repo
    primary, fallback = stub_client(good_reply(sha)), stub_client(good_reply(sha))
    engine, health = make_engine(tmp_path, col, primary, fallback)
    result = ask(engine)
    assert (n_calls(primary), n_calls(fallback)) == (1, 0)
    assert result.cited_shas == [sha] and health.remaining("primary") == 0


def test_429_fails_over_to_verified_fallback_answer(repo, tmp_path):
    sha, col = repo
    primary, fallback = stub_client(side_effect=rate_limit()), stub_client(good_reply(sha))
    engine, health = make_engine(tmp_path, col, primary, fallback)
    result = ask(engine)
    assert (n_calls(primary), n_calls(fallback)) == (1, 1)
    assert result.cited_shas == [sha] and result.status == "answered"
    assert health.remaining("primary") == 30  # no hint: default cooldown


def test_retry_after_skips_primary_during_cooldown_then_retries_after_clock_advances(repo, tmp_path, clock):
    sha, col = repo
    primary = stub_client(side_effect=rate_limit("20"))
    fallback = stub_client(good_reply(sha))
    engine, health = make_engine(tmp_path, col, primary, fallback, clock)

    ask(engine)
    assert (n_calls(primary), n_calls(fallback)) == (1, 1)
    assert health.remaining("primary") == 20

    clock.advance(5)
    ask(engine)  # second request inside the cooldown: primary skipped
    assert (n_calls(primary), n_calls(fallback)) == (1, 2)

    clock.advance(15)  # cooldown ended exactly now
    ask(engine)
    assert n_calls(primary) == 2 and n_calls(fallback) == 3


def test_primary_success_after_cooldown_clears_it(repo, tmp_path, clock):
    sha, col = repo
    primary = stub_client(side_effect=rate_limit("10"))
    fallback = stub_client(good_reply(sha))
    engine, health = make_engine(tmp_path, col, primary, fallback, clock)
    ask(engine)
    clock.advance(11)
    primary.chat.completions.create.side_effect = None
    primary.chat.completions.create.return_value = stub_client(good_reply(sha)).chat.completions.create.return_value
    ask(engine)
    assert n_calls(primary) == 2 and n_calls(fallback) == 1 and health.last_kind("primary") is None


def test_quota_exhaustion_cools_down_longer_than_short_throttle(repo, tmp_path, clock):
    sha, col = repo
    for retry_after, message, expected_s in (("10", "slow down", 10), ("7200", "slow down", 3600),
                                             (None, "Rate limit reached for requests per day (RPD)", 30)):
        health = ProviderHealth(clock=clock)
        primary = stub_client(side_effect=rate_limit(retry_after, message))
        engine, _ = make_engine(tmp_path, col, primary, stub_client(good_reply(sha)), health=health)
        result = ask(engine)
        assert result.cited_shas == [sha]  # failed over in both cases
        kind = health.last_kind("primary")
        assert kind == ("quota_exhausted" if expected_s != 10 else "rate_limited")
        assert health.remaining("primary") == expected_s


@pytest.mark.parametrize("status", [400, 401, 403])
def test_non_transient_without_fallback_no_cooldown_no_retry(repo, tmp_path, status):
    sha, col = repo
    primary = stub_client(side_effect=status_error(status))
    engine, health = make_engine(tmp_path, col, primary)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert (info.value.status, info.value.detail) == (503, LLM_UNAVAILABLE)
    assert n_calls(primary) == 1
    assert health.remaining("primary") == 0 and health.soonest_reset() == 0


@pytest.mark.parametrize("status", [404, 422])
def test_404_and_422_map_to_config_error_code(repo, tmp_path, status):
    sha, col = repo
    primary, fallback = stub_client(side_effect=status_error(status)), stub_client(good_reply(sha))
    engine, health = make_engine(tmp_path, col, primary, fallback)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    err = info.value
    assert (err.status, err.detail, err.code) == (503, LLM_CONFIG_ERROR, "LLM_CONFIG_ERROR")
    assert n_calls(fallback) == 0 and health.soonest_reset() == 0
    assert "upstream says no" not in err.detail


# ---------------------------------------------------------------------------
# Fallback output goes through the same verifier
# ---------------------------------------------------------------------------

def test_unverified_fallback_quote_is_rejected(repo, tmp_path):
    sha, col = repo
    engine, _ = make_engine(tmp_path, col, stub_client(side_effect=rate_limit()), stub_client(bad_quote_reply(sha)))
    result = ask(engine)
    assert result.cited_shas == [] and result.claims == [] and result.dropped
    assert result.text == REFUSAL_TEXT and result.status == "unknown" and "Oracle" not in result.text


@pytest.mark.parametrize("garbage", ["not json {", '{"status": "answered", "claims": "nope"}', ""])
def test_malformed_fallback_output_is_handled_like_primary_and_never_verified(repo, tmp_path, garbage):
    sha, col = repo
    via_primary, _ = make_engine(tmp_path, col, stub_client(garbage))
    direct = ask(via_primary)
    via_fallback, _ = make_engine(tmp_path, col, stub_client(side_effect=rate_limit()), stub_client(garbage))
    failed_over = ask(via_fallback)
    for field in ("text", "status", "cited_shas", "claims", "fallback"):
        assert getattr(failed_over, field) == getattr(direct, field)
    assert failed_over.cited_shas == [] and failed_over.claims == []


# ---------------------------------------------------------------------------
# Both providers unavailable
# ---------------------------------------------------------------------------

def test_both_fail_raises_one_error_with_soonest_retry_after(repo, tmp_path, clock):
    sha, col = repo
    primary = stub_client(side_effect=rate_limit("90"))
    fallback = stub_client(side_effect=rate_limit("40.2"))
    engine, health = make_engine(tmp_path, col, primary, fallback, clock)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert (info.value.status, info.value.detail, info.value.retry_after) == (429, LLM_RATE_LIMITED, 41)
    assert (n_calls(primary), n_calls(fallback)) == (1, 1)

    clock.advance(10)  # both still cooling: neither is called, Retry-After shrinks
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.retry_after == 31 and (n_calls(primary), n_calls(fallback)) == (1, 1)


def test_both_fail_with_mixed_kinds_is_503(repo, tmp_path):
    sha, col = repo
    engine, _ = make_engine(tmp_path, col, stub_client(side_effect=status_error(503)),
                            stub_client(side_effect=openai.APITimeoutError(request=REQUEST)))
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert (info.value.status, info.value.detail) == (503, LLM_UNAVAILABLE) and info.value.retry_after == 30


def test_no_fallback_and_primary_in_cooldown_skips_primary_with_retry_after(repo, tmp_path, clock):
    sha, col = repo
    primary = stub_client(side_effect=rate_limit("12"))
    engine, health = make_engine(tmp_path, col, primary, None, clock)
    with pytest.raises(ServiceError) as first:
        ask(engine)
    assert first.value.status == 429 and first.value.retry_after == 12 and n_calls(primary) == 1

    clock.advance(4.5)
    with pytest.raises(ServiceError) as second:
        ask(engine)
    assert (second.value.status, second.value.detail, second.value.retry_after) == (429, LLM_RATE_LIMITED, 8)
    assert n_calls(primary) == 1  # not called during the cooldown


def test_fallback_non_transient_after_primary_failure_is_one_error_without_cooldown(repo, tmp_path):
    sha, col = repo
    primary, fallback = stub_client(side_effect=rate_limit()), stub_client(side_effect=status_error(401))
    engine, health = make_engine(tmp_path, col, primary, fallback)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert (info.value.status, info.value.detail) == (503, LLM_UNAVAILABLE)
    assert health.remaining("fallback") == 0 and n_calls(fallback) == 1


# ---------------------------------------------------------------------------
# Shared state and telemetry
# ---------------------------------------------------------------------------

def test_default_health_is_shared_across_engines(repo, tmp_path):
    sha, col = repo
    first = RAG_Engine(settings_for(tmp_path), col, client=stub_client(side_effect=rate_limit("60")),
                       fallback_client=stub_client(good_reply(sha)))
    ask(first)
    primary2 = stub_client(good_reply(sha))
    second = RAG_Engine(settings_for(tmp_path), col, client=primary2, fallback_client=stub_client(good_reply(sha)))
    ask(second)
    assert n_calls(primary2) == 0 and shared_health().remaining("primary") > 0


def test_shared_health_is_reset_between_tests():
    assert shared_health().remaining("primary") == 0 and shared_health().soonest_reset() == 0


def test_telemetry_one_record_per_call_with_allowed_fields_and_no_secrets(repo, tmp_path, caplog, clock):
    sha, col = repo
    primary = stub_client(side_effect=rate_limit("30"))
    fallback = stub_client(good_reply(sha))
    engine, _ = make_engine(tmp_path, col, primary, fallback, clock)
    with caplog.at_level(logging.INFO, logger="rag.engine"):
        ask(engine)  # primary fails, fallback answers
        ask(engine)  # primary skipped, fallback answers
    records = [r for r in caplog.records if r.getMessage().startswith("llm_call ")]
    got = [(r.provider, r.model, r.fallback_reason, r.outcome) for r in records]
    assert got == [
        ("primary", CHAT_MODEL, "rate_limited", "failed"),
        ("fallback", FALLBACK_MODEL, "rate_limited", "answered"),
        ("primary", CHAT_MODEL, "cooldown", "skipped_cooldown"),
        ("fallback", FALLBACK_MODEL, "cooldown", "answered"),
    ]
    assert all(isinstance(r.latency_ms, int) and r.latency_ms >= 0 for r in records)
    assert records[2].latency_ms == 0
    for secret in (PRIMARY_KEY, FALLBACK_KEY, "urlsecret", "fallback.example.test", "zebra-marmalade-77",
                   "SQLite gives atomic"):
        assert secret not in caplog.text


def test_not_configured_primary_only_telemetry_reason_none(repo, tmp_path, caplog):
    sha, col = repo
    engine, _ = make_engine(tmp_path, col, stub_client(good_reply(sha)))
    with caplog.at_level(logging.INFO, logger="rag.engine"):
        ask(engine)
    assert "provider=primary" in caplog.text and "fallback_reason=none outcome=answered" in caplog.text


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

def test_rag_answer_returns_retry_after_when_both_providers_cool_down(repo, tmp_path, monkeypatch, clock):
    from audio import receiver
    sha, col = repo
    primary, fallback = stub_client(good_reply(sha)), stub_client(good_reply(sha))
    engine, health = make_engine(tmp_path, col, primary, fallback, clock)
    health.record_failure("primary", "rate_limited", 50)
    health.record_failure("fallback", "rate_limited", 20)
    monkeypatch.setenv("GROQ_API_KEY", PRIMARY_KEY)
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "api_store"))
    import main
    main = importlib.reload(main)
    client = TestClient(main.app, raise_server_exceptions=False)
    try:
        monkeypatch.setattr(main, "resolve_engine", lambda _rid: engine)
        r = client.post("/rag/answer", json={"question": QUESTION})
    finally:
        receiver.set_engine_resolver(None)
    assert r.status_code in (429, 503) and r.headers["Retry-After"] == "20"
    assert (n_calls(primary), n_calls(fallback)) == (0, 0)
    assert PRIMARY_KEY not in r.text and FALLBACK_KEY not in r.text


# ---------------------------------------------------------------------------
# Property 23
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def bare_engine_parts(tmp_path_factory):
    return tmp_path_factory.mktemp("prop23")


# Feature: necrocommit, Property 23: Non-transient errors never cool down
# **Validates: Requirements 35.4, 35.5, 36.1**
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(status=st.sampled_from([400, 401, 403, 404, 422]), with_fallback=st.booleans())
def test_property_23_non_transient_errors_never_cool_down(bare_engine_parts, status, with_fallback):
    tmp = bare_engine_parts
    clock = Clock()
    health = ProviderHealth(clock=clock)
    primary = stub_client(side_effect=status_error(status))
    fallback = stub_client("{}") if with_fallback else None
    engine = RAG_Engine(settings_for(tmp, fallback=with_fallback), MagicMock(), client=primary,
                        fallback_client=fallback, health=health)
    with pytest.raises(ServiceError) as info:
        asyncio.run(engine._complete([{"role": "user", "content": "q"}]))
    err = info.value
    assert err.code in ("LLM_UNAVAILABLE", "LLM_CONFIG_ERROR")
    for secret in (PRIMARY_KEY, FALLBACK_KEY, "urlsecret", "upstream says no", "fallback.example.test"):
        assert secret not in err.detail
    assert health.remaining("primary") == 0 and health.remaining("fallback") == 0 and health.soonest_reset() == 0
    assert n_calls(primary) == 1
    if fallback is not None:
        assert n_calls(fallback) == 0
