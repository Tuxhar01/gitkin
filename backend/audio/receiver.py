# backend/audio/receiver.py — Audio_Receiver router

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from audio.metadata import build_voice_headers, citation_objects
from audio.transcription import TranscriptionUpstreamError, transcribe
from rag.engine import RAG_Engine
from tts.service import TTS_Service, TTSUpstreamError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audio")

WEBM_MAGIC = b"\x1a\x45\xdf\xa3"

# Sentinel text that the RAG engine sets on a bad-citation fallback.
# Must match the string in rag/engine.py exactly.
_BAD_CITATION_TEXT = "Response contained unverifiable citations; no answer produced"


class TranscribeResponse(BaseModel):
    question: str


# ---------------------------------------------------------------------------
# Dependency injectors — overridable in tests
# ---------------------------------------------------------------------------

_rag_engine: RAG_Engine | None = None
_tts_service: TTS_Service | None = None


def set_rag_engine(engine: RAG_Engine) -> None:
    """Register the application-level RAG engine (called from main.py)."""
    global _rag_engine
    _rag_engine = engine


def set_tts_service(service: TTS_Service) -> None:
    """Register the application-level TTS service (called from main.py)."""
    global _tts_service
    _tts_service = service


def get_rag_engine() -> RAG_Engine:
    if _rag_engine is None:
        raise RuntimeError("RAG engine has not been initialised")
    return _rag_engine


def get_tts_service() -> TTS_Service:
    if _tts_service is None:
        raise RuntimeError("TTS service has not been initialised")
    return _tts_service


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

@router.post("/transcribe")
async def transcribe_audio(file: UploadFile) -> StreamingResponse:
    """
    Full voice-query pipeline:
      1. Transcribe WebM audio → plain-text question (Whisper).
      2. Retrieve + generate grounded answer (RAG engine + LLM).
      3. Stream synthesised speech back to the browser (TTS).

    HTTP status codes:
    - 400  empty or non-WebM payload
    - 502  Whisper or TTS upstream failure
    - 422  LLM response contained unverifiable citations
    - 200  StreamingResponse(audio/mpeg) on success

    On 200 the X-Transcript, X-Answer and X-Citations headers carry the turn's
    question, written answer and validated citations (Base64 of UTF-8 text).
    """
    audio_bytes = await file.read()

    # Requirement 2.4 — reject empty / zero-byte payloads
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio payload is empty")

    # Requirement 2.4 — reject payloads that are not WebM
    if not audio_bytes.startswith(WEBM_MAGIC):
        raise HTTPException(
            status_code=400,
            detail="Audio payload is not a valid WebM file",
        )

    # Requirement 2.2 — pass raw bytes through without modification
    try:
        question = await transcribe(audio_bytes)
    except TranscriptionUpstreamError as exc:
        # Requirement 2.5 — log full upstream error; never expose it to the client
        logger.error("Transcription upstream error: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="Transcription service unavailable",
        )

    # Requirement 3.1–3.5 — RAG retrieval + citation validation
    rag = get_rag_engine()
    rag_response = await rag.answer(question)

    if rag_response.fallback:
        if rag_response.text == _BAD_CITATION_TEXT:
            # Requirement 3.5 — unverifiable citations → 422
            raise HTTPException(
                status_code=422,
                detail="Response contained unverifiable citations; no answer produced",
            )
        # Empty-DB fallback → surface as a 200 streaming plain-text response
        # so the browser still hears an audio message.
        # Fall through to TTS with the fallback text.

    # Requirement 4.1–4.3 — stream TTS audio
    tts = get_tts_service()
    try:
        audio_stream = await tts.stream_speech(rag_response.text)
    except TTSUpstreamError as exc:
        logger.error("TTS upstream error: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="Speech synthesis service unavailable",
        )

    # Only a non-fallback answer has validated citations worth showing.
    citations = [] if rag_response.fallback else citation_objects(rag, rag_response.cited_shas)
    headers = build_voice_headers(question, rag_response.text, citations)

    return StreamingResponse(audio_stream, media_type="audio/mpeg", headers=headers)
