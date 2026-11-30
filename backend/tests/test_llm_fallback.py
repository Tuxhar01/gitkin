# Phase 7: optional chat-LLM provider fallback. Stub clients only; no network calls.
# Validates: Requirements 33.1, 33.2, 33.3, 33.4

from __future__ import annotations

import asyncio
import importlib
import logging

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock

import rag.engine as engine_mod
from config import CHAT_MODEL
from errors import LLM_RATE_LIMITED, LLM_UNAVAILABLE, ServiceError
from rag.contract import REFUSAL_TEXT
from rag.engine import RAG_Engine
from tests.phase2_support import (alpha_commits, build_and_ingest, contract_reply, engine_settings, make_store,
                                  patch_embeddings, stub_client)

PRIMARY_KEY = "test-primary-key-ABC"
FALLBACK_KEY = "test-fallback-key-XYZ"
FALLBACK_URL = "https://fallback.example.test/v1"
FALLBACK_MODEL = "fallback-model-1"
QUESTION = "Which database stores the ledger? zebra-marmalade-77"
REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


def _status_error(cls, status: int, message: str = "upstream says no"):
    return cls(message, response=httpx.Response(status, request=REQUEST), body=None)


def rate_limit():
    return _status_error(openai.RateLimitError, 429)


def timeout():
    return openai.APITimeoutError(request=REQUEST)


def unavailable():
    return _status_error(openai.APIStatusError, 503)


def connection():
    return openai.APIConnectionError(message="connection reset", request=REQUEST)


def settings_for(tmp_path, *, key=FALLBACK_KEY, url=FALLBACK_URL, model=FALLBACK_MODEL):
    s = engine_settings(tmp_path)
    s.groq_api_key = PRIMARY_KEY
    s.llm_fallback_api_key, s.llm_fallback_base_url, s.llm_fallback_model = key, url, model
    s.fallback_missing = [n for n, v in (("LLM_FALLBACK_API_KEY", key), ("LLM_FALLBACK_BASE_URL", url),
                                         ("LLM_FALLBACK_MODEL", model)) if not v]
    s.fallback_enabled = not s.fallback_missing
    return s


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    store = make_store(tmp_path)
    r, _, col = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    return r.sha_by_key["a1"], col


def good_reply(sha: str) -> str:
    return contract_reply([{"text": "Storage uses SQLite for atomic transactions.", "basis": "documented",
                            "commits": [sha], "quote": "SQLite gives atomic transactions for transfers"}])


def bad_quote_reply(sha: str) -> str:
    return contract_reply([{"text": "Storage uses Oracle.", "basis": "documented", "commits": [sha],
                            "quote": "Oracle gives magical transactions for everything"}])


def ask(engine):
    return asyncio.run(engine.answer(QUESTION))


def calls(client):
    return client.chat.completions.create


def test_primary_success_never_calls_fallback(repo, tmp_path):
    sha, col = repo
    primary, fallback = stub_client(good_reply(sha)), stub_client(good_reply(sha))
    result = ask(RAG_Engine(settings_for(tmp_path), col, client=primary, fallback_client=fallback))
    assert calls(fallback).call_count == 0 and calls(primary).call_count == 1
    assert result.cited_shas == [sha] and result.status == "answered"


@pytest.mark.parametrize("make_error", [rate_limit, timeout, unavailable, connection],
                         ids=["429", "timeout", "503", "connection"])
def test_transient_primary_error_fails_over(repo, tmp_path, make_error):
    sha, col = repo
    primary = stub_client(side_effect=make_error())
    fallback = stub_client(good_reply(sha))
    result = ask(RAG_Engine(settings_for(tmp_path), col, client=primary, fallback_client=fallback))

    assert calls(fallback).call_count == 1
    p_kwargs, f_kwargs = calls(primary).call_args.kwargs, calls(fallback).call_args.kwargs
    assert p_kwargs["model"] == CHAT_MODEL and f_kwargs["model"] == FALLBACK_MODEL
    assert f_kwargs["messages"] == p_kwargs["messages"]
    assert f_kwargs["response_format"] == p_kwargs["response_format"] == {"type": "json_object"}
    assert result.cited_shas == [sha] and result.status == "answered"


def test_both_providers_429_gives_clean_429(repo, tmp_path):
    sha, col = repo
    primary, fallback = stub_client(side_effect=rate_limit()), stub_client(side_effect=rate_limit())
    engine = RAG_Engine(settings_for(tmp_path), col, client=primary, fallback_client=fallback)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert (info.value.status, info.value.detail) == (429, LLM_RATE_LIMITED)
    assert calls(primary).call_count == 1 and calls(fallback).call_count == 1


def test_both_providers_429_through_rag_answer_route(repo, tmp_path, monkeypatch):
    from audio import receiver
    sha, col = repo
    engine = RAG_Engine(settings_for(tmp_path), col, client=stub_client(side_effect=rate_limit()),
                        fallback_client=stub_client(side_effect=rate_limit()))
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
    assert r.status_code == 429 and r.json()["detail"] == LLM_RATE_LIMITED
    assert "Retry-After" in r.headers
    assert FALLBACK_KEY not in r.text and PRIMARY_KEY not in r.text


def test_fallback_not_configured_gives_clean_429_and_builds_no_client(repo, tmp_path, monkeypatch):
    sha, col = repo
    built = []
    monkeypatch.setattr(engine_mod.openai, "AsyncOpenAI", lambda **kw: built.append(kw))
    primary = stub_client(side_effect=rate_limit())
    engine = RAG_Engine(settings_for(tmp_path, key=None, url=None, model=None), col, client=primary)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.status == 429 and calls(primary).call_count == 1
    assert built == []


@pytest.mark.parametrize("make_error,expected", [
    (lambda: _status_error(openai.BadRequestError, 400, "invalid request"), 503),
    (lambda: _status_error(openai.AuthenticationError, 401, "bad key"), 503),
], ids=["400", "401"])
def test_non_transient_errors_do_not_fail_over(repo, tmp_path, make_error, expected):
    sha, col = repo
    primary, fallback = stub_client(side_effect=make_error()), stub_client(good_reply(sha))
    engine = RAG_Engine(settings_for(tmp_path), col, client=primary, fallback_client=fallback)
    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.status == expected and info.value.detail == LLM_UNAVAILABLE
    assert calls(fallback).call_count == 0


def test_400_json_mode_retry_stays_on_primary(repo, tmp_path):
    sha, col = repo
    message = "response_format json_object is not supported"
    primary = stub_client()
    ok = stub_client(good_reply(sha)).chat.completions.create.return_value
    calls(primary).side_effect = [_status_error(openai.BadRequestError, 400, message), ok]
    fallback = stub_client(good_reply(sha))
    result = ask(RAG_Engine(settings_for(tmp_path), col, client=primary, fallback_client=fallback))
    assert calls(primary).call_count == 2 and "response_format" not in calls(primary).call_args.kwargs
    assert calls(fallback).call_count == 0 and result.cited_shas == [sha]


def test_unverifiable_fallback_quote_is_dropped(repo, tmp_path):
    sha, col = repo
    primary, fallback = stub_client(side_effect=rate_limit()), stub_client(bad_quote_reply(sha))
    result = ask(RAG_Engine(settings_for(tmp_path), col, client=primary, fallback_client=fallback))
    assert calls(fallback).call_count == 1
    assert result.cited_shas == [] and result.claims == [] and result.dropped
    assert "Oracle" not in result.text
    assert result.text == REFUSAL_TEXT and result.status == "unknown" and result.fallback is False


@pytest.mark.parametrize("missing", ["url", "model"])
def test_incomplete_fallback_settings_stay_primary_only(repo, tmp_path, caplog, missing):
    sha, col = repo
    kwargs = {"url": None} if missing == "url" else {"model": None}
    expected_name = "LLM_FALLBACK_BASE_URL" if missing == "url" else "LLM_FALLBACK_MODEL"
    primary, fallback = stub_client(side_effect=rate_limit()), stub_client(good_reply(sha))
    with caplog.at_level(logging.INFO):
        engine = RAG_Engine(settings_for(tmp_path, **kwargs), col, client=primary, fallback_client=fallback)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert expected_name in text
    assert FALLBACK_KEY not in caplog.text and PRIMARY_KEY not in caplog.text
    assert FALLBACK_URL not in caplog.text and FALLBACK_MODEL not in caplog.text

    with pytest.raises(ServiceError) as info:
        ask(engine)
    assert info.value.status == 429 and calls(fallback).call_count == 0


def test_logs_name_answering_provider_without_secrets_or_question(repo, tmp_path, caplog):
    sha, col = repo
    with caplog.at_level(logging.INFO):
        ask(RAG_Engine(settings_for(tmp_path), col, client=stub_client(good_reply(sha)),
                       fallback_client=stub_client(good_reply(sha))))
        primary_log = caplog.text
        caplog.clear()
        ask(RAG_Engine(settings_for(tmp_path), col, client=stub_client(side_effect=rate_limit()),
                       fallback_client=stub_client(good_reply(sha))))
        fallback_log = caplog.text
    assert f"llm_call provider=primary model={CHAT_MODEL}" in primary_log
    assert "fallback_reason=none outcome=answered" in primary_log
    assert f"llm_call provider=fallback model={FALLBACK_MODEL}" in fallback_log
    assert "fallback_reason=rate_limited outcome=failed" in fallback_log
    assert "fallback_reason=rate_limited outcome=answered" in fallback_log
    for text in (primary_log, fallback_log):
        for secret in (PRIMARY_KEY, FALLBACK_KEY, "zebra-marmalade-77"):
            assert secret not in text


def test_sdk_clients_get_explicit_timeout_and_zero_retries_when_fallback_enabled(repo, tmp_path):
    sha, col = repo
    s = settings_for(tmp_path)
    s.llm_max_retries = 2
    engine = RAG_Engine(s, col)
    assert engine._client.max_retries == 0 and engine._client.timeout == s.llm_timeout_s
    assert engine._fallback_client.max_retries == 0 and engine._fallback_client.timeout == s.llm_timeout_s


def test_primary_keeps_configured_retries_without_fallback(repo, tmp_path):
    sha, col = repo
    s = settings_for(tmp_path, key=None, url=None, model=None)
    s.llm_max_retries = 2
    engine = RAG_Engine(s, col)
    assert engine._client.max_retries == 2 and engine._client.timeout == s.llm_timeout_s
    assert engine._fallback_client is None
