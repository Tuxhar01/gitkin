# backend/tts/router.py — TTS streaming router

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from security.redaction import redact_text

from tts.service import TTS_Service, TTSUpstreamError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tts")

# ---------------------------------------------------------------------------
# Dependency injector — overridable in tests
# ---------------------------------------------------------------------------

_tts_service: TTS_Service | None = None


def set_tts_service(service: TTS_Service) -> None:
    """Register the application-level TTS service (called from main.py)."""
    global _tts_service
    _tts_service = service


def get_tts_service() -> TTS_Service:
    if _tts_service is None:
        raise RuntimeError("TTS service has not been initialised")
    return _tts_service


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

MAX_TTS_CHARS = 6000


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TTS_CHARS)


@router.post("/stream")
async def tts_stream_post(request: SpeakRequest) -> StreamingResponse:
    """Stream speech for a JSON body ``{"text": ...}`` (no URL length limit). 502 on TTS failure."""
    return await tts_stream(redact_text(request.text))


@router.get("/stream")
async def tts_stream(text: str) -> StreamingResponse:
    """
    Stream synthesised speech for the given text.

    Accepts ``text`` as a URL-encoded query parameter.
    Returns a chunked ``audio/mpeg`` stream.

    HTTP status codes:
    - 200  StreamingResponse(audio/mpeg) on success
    - 502  TTS upstream failure (raw error never forwarded to client)

    Requirement 4.1 — stream audio bytes back to the browser.
    Requirement 4.2 — route reachable at GET /tts/stream.
    Requirement 4.4 — raise 502 before yielding any bytes on API error.
    """
    tts = get_tts_service()
    try:
        audio_stream = await tts.stream_speech(text)
    except TTSUpstreamError as exc:
        # Log full upstream error server-side; never expose it to the client.
        logger.error("TTS upstream error: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="Speech synthesis service unavailable",
        )

    return StreamingResponse(audio_stream, media_type="audio/mpeg")
