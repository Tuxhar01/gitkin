# Unit tests for TTS_Service (edge-tts backend)
# Requirements: 4.2, 4.3, 4.4, 4.5

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import tts.service as tts_service
from audio.receiver import WEBM_MAGIC, router as audio_router, set_rag_engine, set_tts_service
from rag.engine import RAGResponse
from tts.service import TTS_Service, TTSUpstreamError


# ---------------------------------------------------------------------------
# Helpers / fakes
# ---------------------------------------------------------------------------

class _FakeCommunicate:
    """Stands in for edge_tts.Communicate; records constructor args and stream lifetime."""

    instances: list["_FakeCommunicate"] = []

    def __init__(self, messages: list[dict] | None = None, error: Exception | None = None):
        self._messages = messages or []
        self._error = error
        self.text: str | None = None
        self.voice: str | None = None
        self.closed = False

    def __call__(self, text: str, voice: str) -> "_FakeCommunicate":
        self.text, self.voice = text, voice
        _FakeCommunicate.instances.append(self)
        return self

    async def stream(self):
        try:
            if self._error is not None:
                raise self._error
            for message in self._messages:
                yield message
        finally:
            self.closed = True


def _audio(*chunks: bytes) -> list[dict]:
    """edge-tts emits audio messages interleaved with metadata (WordBoundary) messages."""
    out: list[dict] = []
    for chunk in chunks:
        out.append({"type": "WordBoundary", "offset": 0, "duration": 0, "text": "x"})
        out.append({"type": "audio", "data": chunk})
    return out


def _install(monkeypatch, fake: _FakeCommunicate) -> _FakeCommunicate:
    monkeypatch.setattr(tts_service.edge_tts, "Communicate", fake)
    return fake


# ---------------------------------------------------------------------------
# Service-level tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stream_speech_yields_chunks(monkeypatch):
    """stream_speech must yield exactly the audio bytes produced by edge-tts."""
    chunks = [b"chunk1", b"chunk2", b"chunk3"]
    _install(monkeypatch, _FakeCommunicate(_audio(*chunks)))

    stream = await TTS_Service().stream_speech("hello world")
    assert [c async for c in stream] == chunks


@pytest.mark.asyncio
async def test_stream_speech_raises_before_yielding_on_api_error(monkeypatch):
    """TTSUpstreamError must be raised before any bytes are yielded (Req 4.4)."""
    _install(monkeypatch, _FakeCommunicate(error=ConnectionError("edge service down")))

    with pytest.raises(TTSUpstreamError):
        await TTS_Service().stream_speech("hello world")


@pytest.mark.asyncio
async def test_stream_speech_raises_when_no_audio_produced(monkeypatch):
    """A stream that ends without any audio message is a synthesis failure (Req 4.4)."""
    _install(monkeypatch, _FakeCommunicate([{"type": "WordBoundary"}]))

    with pytest.raises(TTSUpstreamError):
        await TTS_Service().stream_speech("hello world")


@pytest.mark.asyncio
async def test_stream_speech_closes_stream_after_exhaustion(monkeypatch):
    """The edge-tts stream must be closed once iteration finishes (Req 4.5)."""
    fake = _install(monkeypatch, _FakeCommunicate(_audio(b"data")))

    stream = await TTS_Service().stream_speech("hello")
    _ = [c async for c in stream]
    assert fake.closed, "edge-tts stream was not closed"


@pytest.mark.asyncio
async def test_stream_speech_uses_configured_voice_and_strips_citations(monkeypatch):
    """Service must pass the configured voice and never speak [SHA:...] tokens."""
    fake = _install(monkeypatch, _FakeCommunicate(_audio(b"audio")))
    sha = "a" * 40

    stream = await TTS_Service(voice="en-US-GuyNeural").stream_speech(
        f"I rewrote the loader [SHA:{sha}]."
    )
    _ = [c async for c in stream]

    assert fake.voice == "en-US-GuyNeural"
    assert "SHA" not in fake.text
    assert "I rewrote the loader" in fake.text


def test_default_voice_is_ryan():
    assert TTS_Service()._voice == "en-GB-RyanNeural"


@pytest.mark.asyncio
async def test_stream_speech_forwards_multiple_chunks_without_buffering(monkeypatch):
    """Each edge-tts audio chunk must be forwarded individually (Req 4.3)."""
    individual_chunks = [b"chunk_a", b"chunk_b", b"chunk_c"]
    _install(monkeypatch, _FakeCommunicate(_audio(*individual_chunks)))

    stream = await TTS_Service().stream_speech("hello world")
    received = [chunk async for chunk in stream]

    assert len(received) == len(individual_chunks), (
        f"Expected {len(individual_chunks)} separate chunks, got {len(received)}"
    )
    assert received == individual_chunks

# ---------------------------------------------------------------------------
# HTTP-level TTS tests (via FastAPI test client)
# Task 9.3 — Requirements 4.2, 4.4
# ---------------------------------------------------------------------------

VALID_WEBM_PREFIX = WEBM_MAGIC + b"\x00" * 16


async def _fake_stream(*chunks: bytes):
    for chunk in chunks:
        yield chunk


@pytest.fixture()
def _http_client():
    """Minimal FastAPI app with the audio router; RAG and TTS are mocked."""
    from unittest.mock import patch

    app = FastAPI()
    app.include_router(audio_router)

    mock_rag = MagicMock()
    mock_rag.answer = AsyncMock(
        return_value=RAGResponse(text="ghost speaks", cited_shas=["a" * 40], fallback=False)
    )
    set_rag_engine(mock_rag)

    # Default TTS mock — overridden per test
    mock_tts = MagicMock()
    mock_tts.stream_speech = AsyncMock(return_value=_fake_stream(b"\xff\xfb\x00"))
    set_tts_service(mock_tts)

    with patch("audio.receiver.transcribe", new=AsyncMock(return_value="hello")):
        yield TestClient(app), mock_tts

    set_rag_engine(None)   # type: ignore[arg-type]
    set_tts_service(None)  # type: ignore[arg-type]


# Test 1 — TTS API error → TTSUpstreamError raised by stream_speech, HTTP 502 with sanitized detail
# (Requirement 4.4)

def test_tts_error_returns_http_502(_http_client):
    """When TTS raises TTSUpstreamError the endpoint must return 502 with a sanitized detail."""
    client, mock_tts = _http_client
    mock_tts.stream_speech = AsyncMock(side_effect=TTSUpstreamError("upstream down"))

    response = client.post(
        "/audio/transcribe",
        files={"file": ("a.webm", VALID_WEBM_PREFIX, "audio/webm")},
    )

    assert response.status_code == 502
    body = response.json()
    assert "detail" in body
    # Sanitized — raw upstream message must NOT appear in response
    assert "upstream down" not in body["detail"]
    assert len(body["detail"]) > 0


# Test 2 — Successful TTS response has Content-Type: audio/mpeg
# (Requirement 4.2)

def test_tts_response_content_type_is_audio_mpeg(_http_client):
    """A successful TTS call must produce a 200 response with Content-Type audio/mpeg."""
    client, mock_tts = _http_client
    mock_tts.stream_speech = AsyncMock(return_value=_fake_stream(b"\xff\xfb\x90\x00"))

    response = client.post(
        "/audio/transcribe",
        files={"file": ("a.webm", VALID_WEBM_PREFIX, "audio/webm")},
    )

    assert response.status_code == 200
    assert "audio/mpeg" in response.headers["content-type"]
