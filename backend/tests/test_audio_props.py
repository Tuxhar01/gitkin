# Property-based tests for audio receiver (Properties 6, 7)
# Feature: necrocommit

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from audio.receiver import router as audio_router, set_rag_engine, set_tts_service
from rag.engine import RAGResponse
from tts.service import TTS_Service

WEBM_MAGIC = b"\x1a\x45\xdf\xa3"


async def _noop_stream(text: str):
    """Minimal no-op async TTS stream — yields one silent chunk."""
    yield b"\xff\xfb\x90\x00"


def _make_app() -> FastAPI:
    """Create a fresh minimal FastAPI app with the audio router and stubs wired in."""
    app = FastAPI()
    app.include_router(audio_router)

    mock_rag = MagicMock()
    mock_rag.answer = AsyncMock(
        return_value=RAGResponse(text="ghost response", cited_shas=[], fallback=False)
    )
    set_rag_engine(mock_rag)

    mock_tts = MagicMock()
    mock_tts.stream_speech = AsyncMock(return_value=_noop_stream("ghost response"))
    set_tts_service(mock_tts)

    return app


# ---------------------------------------------------------------------------
# Property 6: Audio byte passthrough integrity
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 6: audio byte passthrough integrity
@given(payload=st.binary(min_size=1, max_size=4096))
@settings(max_examples=100)
def test_audio_receiver_does_not_alter_bytes(payload: bytes) -> None:
    """
    For any sequence of bytes submitted as a WebM upload, the byte sequence
    received by Transcription_Service must be identical (byte-for-byte) to the
    sequence sent by the client.  Audio_Receiver must not alter, truncate, or
    pad the payload.

    Validates: Requirements 2.2
    """
    # Prepend the WebM magic header so the payload passes the receiver's
    # format check and reaches transcribe().  The property is about whether
    # the bytes that arrive at transcribe() are unchanged relative to what
    # was posted — the magic prefix is part of that contract.
    webm_payload = WEBM_MAGIC + payload

    captured: list[bytes] = []

    async def _mock_transcribe(audio_bytes: bytes) -> str:
        captured.append(audio_bytes)
        return "dummy transcription"

    app = _make_app()
    with patch("audio.receiver.transcribe", new=_mock_transcribe):
        client = TestClient(app, raise_server_exceptions=True)
        response = client.post(
            "/audio/transcribe",
            files={"file": ("audio.webm", webm_payload, "audio/webm")},
        )

    assert response.status_code == 200, (
        f"Expected 200 but got {response.status_code}: {response.text}"
    )
    assert len(captured) == 1, "transcribe() should have been called exactly once"
    assert captured[0] == webm_payload, (
        f"Byte passthrough failed: sent {len(webm_payload)} bytes, "
        f"transcribe() received {len(captured[0])} bytes"
    )

# ---------------------------------------------------------------------------
# Property 7: Malformed audio payload rejection
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 7: malformed audio payload rejection
@given(payload=st.one_of(st.just(b""), st.binary(min_size=1, max_size=512)))
@settings(max_examples=100)
def test_non_webm_or_empty_returns_400(payload: bytes) -> None:
    """
    For any upload payload that is either zero bytes or does not begin with a
    valid WebM magic header, Audio_Receiver must return HTTP 400 with a
    non-empty plain-language error message in the response body.

    Validates: Requirements 2.4
    """
    from hypothesis import assume

    # Exclude inputs that ARE valid WebM (start with the 4-byte magic header).
    assume(not payload.startswith(WEBM_MAGIC))

    app = _make_app()
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(
        "/audio/transcribe",
        files={"file": ("audio.webm", payload, "audio/webm")},
    )

    assert response.status_code == 400, (
        f"Expected HTTP 400 for invalid payload (len={len(payload)}), "
        f"got {response.status_code}"
    )
    detail = response.json().get("detail", "")
    assert len(detail) > 0, (
        "HTTP 400 response must include a non-empty 'detail' message"
    )
