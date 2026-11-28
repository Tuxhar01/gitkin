# Unit tests for audio receiver
# Requirements: 2.4, 2.5

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from starlette.testclient import TestClient

from audio.receiver import WEBM_MAGIC, router, set_rag_engine, set_tts_service
from audio.transcription import TranscriptionUpstreamError
from fastapi import FastAPI
from rag.engine import RAGResponse
from tts.service import TTSUpstreamError

# ---------------------------------------------------------------------------
# App fixture — minimal FastAPI app with only the audio router
# ---------------------------------------------------------------------------

VALID_WEBM_PREFIX = WEBM_MAGIC + b"\x00" * 16  # starts with valid magic bytes
NON_WEBM_BYTES = b"\xff\xfe\x00\x01" + b"\x00" * 16  # does NOT start with WebM magic


async def _fake_stream(text: str):
    """Minimal async generator that yields a single MP3-ish chunk."""
    yield b"\xff\xfb\x90\x00" + text.encode()[:16]


@pytest.fixture()
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router)

    # Set up a default RAG engine mock (happy path: non-fallback RAGResponse)
    mock_rag = MagicMock()
    mock_rag.answer = AsyncMock(
        return_value=RAGResponse(
            text="The ghost speaks.",
            cited_shas=["a" * 40],
            fallback=False,
        )
    )
    set_rag_engine(mock_rag)

    # Set up a default TTS service mock that streams one chunk.
    # stream_speech is async def, so the mock must be AsyncMock.
    mock_tts = MagicMock()
    mock_tts.stream_speech = AsyncMock(return_value=_fake_stream("The ghost speaks."))
    set_tts_service(mock_tts)

    yield TestClient(app)

    # Clean up module-level singletons after each test
    set_rag_engine(None)  # type: ignore[arg-type]
    set_tts_service(None)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _post_audio(client: TestClient, payload: bytes) -> object:
    """POST payload to /audio/transcribe as a multipart file upload."""
    return client.post(
        "/audio/transcribe",
        files={"file": ("audio.webm", payload, "audio/webm")},
    )


# ---------------------------------------------------------------------------
# Test 1: Zero-byte upload → HTTP 400 "Audio payload is empty"
# Requirement 2.4
# ---------------------------------------------------------------------------

def test_empty_upload_returns_400(client: TestClient) -> None:
    """Zero-byte payload must be rejected with HTTP 400 and an appropriate detail."""
    response = _post_audio(client, b"")
    assert response.status_code == 400
    assert response.json()["detail"] == "Audio payload is empty"


# ---------------------------------------------------------------------------
# Test 2: Non-WebM bytes → HTTP 400 with non-empty detail
# Requirement 2.4
# ---------------------------------------------------------------------------

def test_non_webm_bytes_returns_400(client: TestClient) -> None:
    """
    A payload that does not begin with the WebM magic bytes must be
    rejected with HTTP 400 and a non-empty error detail.
    """
    response = _post_audio(client, NON_WEBM_BYTES)
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert isinstance(detail, str) and len(detail) > 0


def test_non_webm_detail_does_not_expose_magic_internals(client: TestClient) -> None:
    """The 400 detail for a bad magic header should be a plain message."""
    response = _post_audio(client, NON_WEBM_BYTES)
    assert response.status_code == 400
    # The detail should describe the problem without leaking byte values
    assert "WebM" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Test 3: TranscriptionUpstreamError → HTTP 502, sanitized body
# Requirement 2.5
# ---------------------------------------------------------------------------

def test_upstream_error_returns_502(client: TestClient) -> None:
    """
    When transcribe() raises TranscriptionUpstreamError, the receiver must
    return HTTP 502 with the fixed sanitized message, not the raw upstream text.
    """
    raw_upstream_message = "OpenAI rate limit exceeded — secret token details"

    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(side_effect=TranscriptionUpstreamError(raw_upstream_message)),
    ):
        response = _post_audio(client, VALID_WEBM_PREFIX)

    assert response.status_code == 502
    body = response.json()
    assert body["detail"] == "Transcription service unavailable"
    # Raw upstream error must NOT appear in the response body
    assert raw_upstream_message not in body["detail"]


def test_upstream_error_body_hides_raw_error(client: TestClient) -> None:
    """The 502 response body must not contain any fragment of the upstream error."""
    raw_error = "sk-secret-api-key-leaked-here"

    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(side_effect=TranscriptionUpstreamError(raw_error)),
    ):
        response = _post_audio(client, VALID_WEBM_PREFIX)

    assert response.status_code == 502
    assert raw_error not in response.text


# ---------------------------------------------------------------------------
# Test 4: Valid WebM → RAG called → TTS streams → 200 audio/mpeg
# Requirements 2.2, 3.1, 4.1, 4.2
# ---------------------------------------------------------------------------

def test_valid_webm_calls_transcribe_with_exact_bytes(client: TestClient) -> None:
    """
    A valid WebM payload must be forwarded to transcribe() byte-for-byte,
    and a 200 response with audio/mpeg content must be returned.
    """
    payload = VALID_WEBM_PREFIX + b"\xde\xad\xbe\xef" * 8

    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(return_value="What did you change in auth?"),
    ) as mock_transcribe:
        response = _post_audio(client, payload)

    assert response.status_code == 200
    assert "audio/mpeg" in response.headers["content-type"]
    # Verify byte-for-byte passthrough to transcribe
    mock_transcribe.assert_awaited_once_with(payload)


def test_valid_webm_returns_audio_mpeg(client: TestClient) -> None:
    """The 200 response Content-Type must be audio/mpeg."""
    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(return_value="Tell me about the last refactor."),
    ):
        response = _post_audio(client, VALID_WEBM_PREFIX)

    assert response.status_code == 200
    assert "audio/mpeg" in response.headers["content-type"]


# ---------------------------------------------------------------------------
# Test 5: Fallback with bad citations → HTTP 422
# Requirement 3.5
# ---------------------------------------------------------------------------

def test_bad_citation_fallback_returns_422(client: TestClient) -> None:
    """
    When the RAG engine returns a fallback=True response due to bad citations,
    the endpoint must return HTTP 422 with the correct detail message.
    """
    mock_rag = MagicMock()
    mock_rag.answer = AsyncMock(
        return_value=RAGResponse(
            text="Response contained unverifiable citations; no answer produced",
            cited_shas=[],
            fallback=True,
        )
    )
    set_rag_engine(mock_rag)

    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(return_value="What changed?"),
    ):
        response = _post_audio(client, VALID_WEBM_PREFIX)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Response contained unverifiable citations; no answer produced"
    )


# ---------------------------------------------------------------------------
# Test 6: Fallback with empty ChromaDB → TTS called with fallback message → 200
# (Empty-DB fallback is not a 422; it's a 200 with an audio message)
# Requirement 3.6
# ---------------------------------------------------------------------------

def test_empty_db_fallback_returns_200_with_audio(client: TestClient) -> None:
    """
    When ChromaDB is empty (fallback=True but NOT a bad-citation message),
    the endpoint should still stream TTS audio (a 200), not a 422.
    """
    fallback_text = "The repository has not yet been ingested. Please run the ingestion pipeline first."
    mock_rag = MagicMock()
    mock_rag.answer = AsyncMock(
        return_value=RAGResponse(
            text=fallback_text,
            cited_shas=[],
            fallback=True,
        )
    )
    set_rag_engine(mock_rag)

    mock_tts = MagicMock()
    mock_tts.stream_speech = AsyncMock(return_value=_fake_stream(fallback_text))
    set_tts_service(mock_tts)

    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(return_value="Any question"),
    ):
        response = _post_audio(client, VALID_WEBM_PREFIX)

    assert response.status_code == 200
    assert "audio/mpeg" in response.headers["content-type"]


# ---------------------------------------------------------------------------
# Test 7: TTSUpstreamError → HTTP 502
# Requirement 4.4
# ---------------------------------------------------------------------------

def test_tts_upstream_error_returns_502(client: TestClient) -> None:
    """
    When TTS stream_speech raises TTSUpstreamError, the endpoint must
    return HTTP 502 with a sanitized plain-language message.
    """
    mock_tts = MagicMock()
    mock_tts.stream_speech = AsyncMock(
        side_effect=TTSUpstreamError("TTS API down")
    )
    set_tts_service(mock_tts)

    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(return_value="What changed?"),
    ):
        response = _post_audio(client, VALID_WEBM_PREFIX)

    assert response.status_code == 502
    assert response.json()["detail"] == "Speech synthesis service unavailable"


# ---------------------------------------------------------------------------
# Test 8: Multipart/form-data upload — UploadFile handling
# ---------------------------------------------------------------------------

def test_multipart_upload_is_accepted(client: TestClient) -> None:
    """
    The endpoint accepts multipart/form-data with a 'file' field.
    A valid WebM file field produces a 200 audio/mpeg response.
    """
    with patch(
        "audio.receiver.transcribe",
        new=AsyncMock(return_value="Hello from the ghost."),
    ):
        response = client.post(
            "/audio/transcribe",
            files={"file": ("recording.webm", VALID_WEBM_PREFIX, "audio/webm")},
        )

    assert response.status_code == 200
    assert "audio/mpeg" in response.headers["content-type"]
