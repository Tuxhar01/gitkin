# Unit and property tests for voice-turn metadata headers
# (X-Transcript, X-Answer, X-Citations on POST /audio/transcribe)

from __future__ import annotations

import json
import pathlib
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import chromadb
import pytest
from fastapi import FastAPI
from hypothesis import given, settings
from hypothesis import strategies as st
from starlette.testclient import TestClient

from audio.metadata import (
    ANSWER_HEADER,
    CITATIONS_HEADER,
    TRANSCRIPT_HEADER,
    VOICE_METADATA_HEADERS,
    decode_header_value,
    encode_header_value,
)
from audio.receiver import WEBM_MAGIC, router, set_rag_engine, set_tts_service
from cors import configure_cors
from rag.engine import RAG_Engine, RAGResponse

VALID_WEBM = WEBM_MAGIC + b"\x00" * 16
SHA_A = "a1" * 20
SHA_B = "b2" * 20
AUDIO = [b"\xff\xfb\x90\x00", b"\x11" * 32, b"\x22" * 32]


def _make_app(rag_response: RAGResponse, describe=None) -> tuple[TestClient, MagicMock]:
    app = FastAPI()
    configure_cors(app)
    app.include_router(router)

    rag = MagicMock()
    rag.answer = AsyncMock(return_value=rag_response)
    if describe is not None:
        rag.describe_commits = describe
    set_rag_engine(rag)

    async def _stream():
        for chunk in AUDIO:
            yield chunk

    tts = MagicMock()
    tts.stream_speech = AsyncMock(return_value=_stream())
    set_tts_service(tts)
    return TestClient(app), tts


@pytest.fixture(autouse=True)
def _reset_singletons():
    yield
    set_rag_engine(None)  # type: ignore[arg-type]
    set_tts_service(None)  # type: ignore[arg-type]


def _post(client: TestClient):
    return client.post("/audio/transcribe", files={"file": ("a.webm", VALID_WEBM, "audio/webm")})


def _decoded(response) -> tuple[str, str, list]:
    h = response.headers
    return (
        decode_header_value(h[TRANSCRIPT_HEADER]),
        decode_header_value(h[ANSWER_HEADER]),
        json.loads(decode_header_value(h[CITATIONS_HEADER])),
    )


def test_headers_decode_to_the_spoken_turn():
    """Headers must decode to the exact transcript, the exact answer that was
    spoken, and one citation object per unique cited SHA. The body stays audio."""
    question = "Why did you rewrite the loader — and who signed off? ünïcødé 👻"
    answer = f"I gutted the loader at 2 a.m. [SHA:{SHA_A}] and regretted it [SHA:{SHA_B}] [SHA:{SHA_A}]."
    details = [
        {"sha": SHA_A, "short_sha": SHA_A[:7], "message": "Rewrite loader", "author": "Ghost", "timestamp": "2024-01-01"},
        {"sha": SHA_B, "short_sha": SHA_B[:7], "message": "Revert half of it", "author": "Ghost", "timestamp": "2024-01-02"},
    ]
    client, tts = _make_app(
        RAGResponse(text=answer, cited_shas=[SHA_A, SHA_B, SHA_A], fallback=False),
        describe=MagicMock(return_value=details),
    )

    with patch("audio.receiver.transcribe", new=AsyncMock(return_value=question)):
        response = _post(client)

    assert response.status_code == 200
    assert "audio/mpeg" in response.headers["content-type"]
    assert response.content == b"".join(AUDIO)

    transcript, written, citations = _decoded(response)
    assert transcript == question
    assert written == answer
    # The written answer is exactly what was handed to speech synthesis.
    tts.stream_speech.assert_awaited_once_with(answer)
    assert [c["sha"] for c in citations] == [SHA_A, SHA_B]
    assert citations == details
    assert response.headers["cache-control"] == "no-store"


def test_header_values_are_ascii():
    client, _ = _make_app(RAGResponse(text="Ça marche 👻", cited_shas=[], fallback=False))
    with patch("audio.receiver.transcribe", new=AsyncMock(return_value="Ça va?")):
        response = _post(client)
    for name in VOICE_METADATA_HEADERS:
        response.headers[name].encode("ascii")  # raises if not ASCII


def test_citations_fall_back_to_sha_objects_when_details_unavailable():
    """A RAG engine without usable describe_commits still yields SHA-only citations."""
    client, _ = _make_app(
        RAGResponse(text=f"Done [SHA:{SHA_A}]", cited_shas=[SHA_A], fallback=False),
        describe=MagicMock(side_effect=RuntimeError("chroma down")),
    )
    with patch("audio.receiver.transcribe", new=AsyncMock(return_value="q")):
        response = _post(client)
    assert response.status_code == 200
    assert _decoded(response)[2] == [{"sha": SHA_A, "short_sha": SHA_A[:7]}]


def test_empty_db_fallback_has_no_citations():
    fallback = "The repository has not yet been ingested. Please run the ingestion pipeline first."
    client, _ = _make_app(RAGResponse(text=fallback, cited_shas=[], fallback=True))
    with patch("audio.receiver.transcribe", new=AsyncMock(return_value="Anyone home?")):
        response = _post(client)
    assert response.status_code == 200
    transcript, written, citations = _decoded(response)
    assert (transcript, written, citations) == ("Anyone home?", fallback, [])


def test_error_responses_carry_no_metadata():
    client, _ = _make_app(
        RAGResponse(text="Response contained unverifiable citations; no answer produced", cited_shas=[], fallback=True)
    )
    with patch("audio.receiver.transcribe", new=AsyncMock(return_value="q")):
        response = _post(client)
    assert response.status_code == 422
    assert TRANSCRIPT_HEADER not in response.headers


def test_cors_exposes_voice_metadata_headers():
    client, _ = _make_app(RAGResponse(text="hi", cited_shas=[], fallback=False))
    with patch("audio.receiver.transcribe", new=AsyncMock(return_value="q")):
        response = client.post(
            "/audio/transcribe",
            files={"file": ("a.webm", VALID_WEBM, "audio/webm")},
            headers={"Origin": "http://localhost:5173"},
        )
    exposed = {h.strip().lower() for h in response.headers["access-control-expose-headers"].split(",")}
    assert {"x-transcript", "x-answer", "x-citations"} <= exposed


def test_describe_commits_reads_stored_metadata(tmp_path: pathlib.Path):
    persona = tmp_path / "persona.txt"
    persona.write_text("ghost", encoding="utf-8")
    settings_mock = MagicMock(persona_prompt_path=str(persona), groq_api_key="k", top_k=5)
    col = chromadb.EphemeralClient().create_collection(name=f"c_{uuid.uuid4().hex}")
    col.upsert(
        ids=[SHA_A],
        documents=["Rewrite loader\n\nLong body"],
        embeddings=[[0.0] * 384],
        metadatas=[{"message": "Rewrite loader\n\nLong body", "author_name": "Ghost", "timestamp": "2024-01-01"}],
    )
    engine = RAG_Engine(settings_mock, col)

    assert engine.describe_commits([SHA_A, SHA_B, SHA_A]) == [
        {"sha": SHA_A, "short_sha": SHA_A[:7], "message": "Rewrite loader", "author": "Ghost", "timestamp": "2024-01-01"}
    ]


# Feature: necrocommit, Property 12: voice metadata header round-trip
@given(text=st.text(max_size=500))
@settings(max_examples=100)
def test_header_encoding_round_trips_any_text(text: str) -> None:
    encoded = encode_header_value(text)
    encoded.encode("ascii")
    assert decode_header_value(encoded) == text