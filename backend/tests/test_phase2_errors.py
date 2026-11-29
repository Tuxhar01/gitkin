# Phase 2: upstream failures become clean 429/503 responses, never unhandled 500s.

from __future__ import annotations

import asyncio
import importlib
import types
from unittest.mock import AsyncMock, MagicMock

import httpx
import openai
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from audio import receiver
from audio.transcription import TranscriptionUpstreamError
from errors import LLM_RATE_LIMITED, LLM_UNAVAILABLE, STORE_UNAVAILABLE, ServiceError
from rag.engine import RAG_Engine
from tests.phase2_support import (alpha_commits, build_and_ingest, contract_reply, engine_settings,
                                  hash_vector, make_store, stub_client)

REQ = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
WEBM = b"\x1a\x45\xdf\xa3" + b"\0" * 16


def rate_limit(retry_after: str | None = "7"):
    headers = {"retry-after": retry_after} if retry_after else {}
    return openai.RateLimitError("Rate limit reached", response=httpx.Response(429, request=REQ, headers=headers), body=None)


FAILURES = [
    (rate_limit(), 429, LLM_RATE_LIMITED, "7"),
    (openai.APITimeoutError(request=REQ), 503, LLM_UNAVAILABLE, "15"),
    (openai.APIConnectionError(request=REQ), 503, LLM_UNAVAILABLE, "15"),
    (openai.InternalServerError("boom", response=httpx.Response(500, request=REQ), body=None), 503, LLM_UNAVAILABLE, "15"),
    (openai.AuthenticationError("bad key", response=httpx.Response(401, request=REQ), body=None), 503, LLM_UNAVAILABLE, "15"),
]


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr("ingestion.pipeline._embed", hash_vector)
    store = make_store(tmp_path)
    return build_and_ingest(store, tmp_path, "alpha", alpha_commits())


@pytest.mark.parametrize("exc,status,detail,retry", FAILURES)
def test_engine_maps_llm_failures(repo, tmp_path, exc, status, detail, retry):
    _, _, col = repo
    engine = RAG_Engine(engine_settings(tmp_path), col, client=stub_client(side_effect=exc))
    with pytest.raises(ServiceError) as info:
        asyncio.run(engine.answer("Which database?"))
    assert (info.value.status, info.value.detail, str(info.value.retry_after)) == (status, detail, retry)


def test_rate_limit_without_retry_after_gets_a_default(repo, tmp_path):
    _, _, col = repo
    engine = RAG_Engine(engine_settings(tmp_path), col, client=stub_client(side_effect=rate_limit(None)))
    with pytest.raises(ServiceError) as info:
        asyncio.run(engine.answer("q"))
    assert info.value.status == 429 and info.value.retry_after == 30


def test_store_failures_map_to_503(tmp_path):
    col = MagicMock()
    col.count.side_effect = RuntimeError("sqlite disk I/O error")
    engine = RAG_Engine(engine_settings(tmp_path), col, client=stub_client(""))
    with pytest.raises(ServiceError) as info:
        asyncio.run(engine.answer("q"))
    assert (info.value.status, info.value.detail) == (503, STORE_UNAVAILABLE)


def test_json_mode_rejection_retries_once_as_plain_text(repo, tmp_path):
    a_repo, _, col = repo
    a1 = a_repo.sha_by_key["a1"]
    rejected = openai.BadRequestError("response_format json_object is not supported",
                                      response=httpx.Response(400, request=REQ), body=None)
    ok = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
        content=f"Storage uses SQLite [SHA:{a1}]."))])
    client = stub_client()
    client.chat.completions.create = AsyncMock(side_effect=[rejected, ok])
    result = asyncio.run(RAG_Engine(engine_settings(tmp_path), col, client=client).answer("Which database?"))
    assert result.cited_shas == [a1]
    calls = client.chat.completions.create.await_args_list
    assert "response_format" in calls[0].kwargs and "response_format" not in calls[1].kwargs


def test_timeouts_and_retries_are_bounded_on_the_real_client(tmp_path):
    col = MagicMock()
    engine = RAG_Engine(engine_settings(tmp_path), col)
    assert engine._client.max_retries == 0 and engine._client.timeout == 5.0


# ---------------------------------------------------------------------------
# HTTP mapping
# ---------------------------------------------------------------------------

@pytest.fixture()
def voice_app():
    app = FastAPI()
    app.include_router(receiver.router)
    tts = MagicMock()

    async def one_chunk():
        yield b"\xff\xfb\x90\x00"

    tts.stream_speech = AsyncMock(side_effect=lambda *_: one_chunk())
    receiver.set_tts_service(tts)
    yield TestClient(app, raise_server_exceptions=False)
    receiver.set_engine_resolver(None)
    receiver.set_rag_engine(None)  # type: ignore[arg-type]
    receiver.set_tts_service(None)  # type: ignore[arg-type]


@pytest.mark.parametrize("status,detail,retry", [(429, LLM_RATE_LIMITED, 7), (503, LLM_UNAVAILABLE, 15),
                                                 (503, STORE_UNAVAILABLE, 15)])
def test_voice_route_returns_clean_status_and_retry_after(voice_app, monkeypatch, status, detail, retry):
    engine = MagicMock()
    engine.answer = AsyncMock(side_effect=ServiceError(status, detail, retry))
    receiver.set_rag_engine(engine)
    monkeypatch.setattr("audio.receiver.transcribe", AsyncMock(return_value="Which database?"))
    r = voice_app.post("/audio/transcribe", files={"file": ("a.webm", WEBM, "audio/webm")})
    assert (r.status_code, r.json()["detail"], r.headers.get("retry-after")) == (status, detail, str(retry))


def test_transcription_rate_limit_is_429(voice_app, monkeypatch):
    receiver.set_rag_engine(MagicMock())
    monkeypatch.setattr("audio.receiver.transcribe",
                        AsyncMock(side_effect=TranscriptionUpstreamError("slow down", status=429, retry_after=12)))
    r = voice_app.post("/audio/transcribe", files={"file": ("a.webm", WEBM, "audio/webm")})
    assert r.status_code == 429 and r.headers["retry-after"] == "12" and "slow down" not in r.text


def test_oversized_recording_is_413(voice_app, monkeypatch):
    receiver.set_rag_engine(MagicMock())
    monkeypatch.setattr(receiver, "MAX_UPLOAD_BYTES", 64)
    r = voice_app.post("/audio/transcribe", files={"file": ("a.webm", WEBM + b"\0" * 100, "audio/webm")})
    assert r.status_code == 413


def test_rag_answer_route_maps_service_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "api_store"))
    import main
    main = importlib.reload(main)
    client = TestClient(main.app, raise_server_exceptions=False)
    try:
        for status, detail, retry in [(429, LLM_RATE_LIMITED, 7), (503, LLM_UNAVAILABLE, 15)]:
            engine = MagicMock()
            engine.answer = AsyncMock(side_effect=ServiceError(status, detail, retry))
            monkeypatch.setattr(main, "resolve_engine", lambda _rid, e=engine: e)
            r = client.post("/rag/answer", json={"question": "q"})
            assert (r.status_code, r.json()["detail"], r.headers["retry-after"]) == (status, detail, str(retry))
    finally:
        receiver.set_engine_resolver(None)  # main registers a global resolver; do not leak it