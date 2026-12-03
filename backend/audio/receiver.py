# backend/audio/receiver.py - Audio_Receiver router

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from demo import auth as demo_auth
from demo import limits as demo_limits
from audio.metadata import build_voice_headers, citation_objects
from audio.transcription import TranscriptionUpstreamError, transcribe
from errors import ServiceError, to_http
from rag.engine import NOT_INGESTED_TEXT, RAG_Engine, RAGResponse
from rag.turns import TurnStore, turn_record
from security.redaction import redact_text
from tts.service import TTS_Service, TTSUpstreamError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audio")

WEBM_MAGIC = b"\x1a\x45\xdf\xa3"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # Groq's free-tier audio file limit

# Sentinel text for a bad-citation fallback. The Phase 2 engine drops invalid
# citations instead of producing it, but the 422 contract is kept for callers.
_BAD_CITATION_TEXT = "Response contained unverifiable citations; no answer produced"


class TranscribeResponse(BaseModel):
    question: str


# ---------------------------------------------------------------------------
# Dependency injectors - overridable in tests
# ---------------------------------------------------------------------------

_rag_engine: RAG_Engine | None = None
_engine_resolver: Callable[[str | None], RAG_Engine | None] | None = None
_tts_service: TTS_Service | None = None
_turn_store: TurnStore | None = None


def set_turn_store(store: TurnStore | None) -> None:
    """Register the store that keeps each turn's structured evidence (GET /turns/{id})."""
    global _turn_store
    _turn_store = store


def set_rag_engine(engine: RAG_Engine) -> None:
    """Register a single engine (tests, or single-repository deployments)."""
    global _rag_engine
    _rag_engine = engine


def set_engine_resolver(resolver: Callable[[str | None], RAG_Engine | None] | None) -> None:
    """Register ``resolver(repo_id) -> engine | None`` (None: nothing ingested yet)."""
    global _engine_resolver
    _engine_resolver = resolver


def set_tts_service(service: TTS_Service) -> None:
    global _tts_service
    _tts_service = service


def get_rag_engine(repo_id: str | None = None) -> RAG_Engine | None:
    if _engine_resolver is not None:
        return _engine_resolver(repo_id)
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

def _upload_cap() -> int:
    """25 MB locally; about 2 MB in the hosted demo (the body-cap middleware also stops the stream earlier)."""
    return demo_limits.demo_audio_cap(MAX_UPLOAD_BYTES)


async def _stt(audio_bytes: bytes) -> str:
    """Transcribe, bounded by the demo STT timeout (no extra bound locally)."""
    if not demo_limits.demo_limits_active():
        return await transcribe(audio_bytes)
    try:
        return await asyncio.wait_for(transcribe(audio_bytes), demo_limits.current_settings().stt_timeout_s)
    except asyncio.TimeoutError as exc:
        raise TranscriptionUpstreamError("Transcription timed out") from exc


async def _read_webm(file: UploadFile) -> bytes:
    cap = _upload_cap()
    audio_bytes = await file.read(cap + 1)   # never more than cap + 1 bytes in memory
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio payload is empty")
    if len(audio_bytes) > cap:
        raise HTTPException(status_code=413, detail="Audio recording is too large")
    if not audio_bytes.startswith(WEBM_MAGIC):
        raise HTTPException(status_code=400, detail="Audio payload is not a valid WebM file")
    return audio_bytes


async def _transcribe_or_raise(audio_bytes: bytes) -> str:
    try:
        question = await _stt(audio_bytes)
    except TranscriptionUpstreamError as exc:
        logger.error("Transcription upstream error: %s", exc)
        if getattr(exc, "status", 502) == 429:
            raise HTTPException(status_code=429, detail="Transcription is rate-limited. Try again shortly.",
                                headers={"Retry-After": str(exc.retry_after or 30)})
        raise HTTPException(status_code=502, detail="Transcription service unavailable")
    return redact_text(question)


@router.post("/stt", response_model=TranscribeResponse)
async def speech_to_text(file: UploadFile) -> TranscribeResponse:
    """Transcribe a WebM recording only. The browser then asks POST /rag/answer and
    POST /tts/stream itself, so it can show transcribing / investigating / speaking."""
    return TranscribeResponse(question=await _transcribe_or_raise(await _read_webm(file)))


@router.post("/transcribe")
async def transcribe_audio(file: UploadFile, request: Request, repo_id: str | None = Form(None)) -> StreamingResponse:
    """
    Full voice-query pipeline for one repository (``repo_id`` form field; optional
    when exactly one repository is ingested):
      1. Transcribe WebM audio to a plain-text question (Whisper).
      2. Retrieve and verify a grounded answer (RAG engine + evidence contract).
      3. Stream synthesised speech back to the browser (TTS).

    HTTP status codes:
    - 400  empty or non-WebM payload, or repo_id required
    - 404  unknown repo_id
    - 413  recording larger than 25 MB
    - 422  unverifiable-citation sentinel (legacy contract)
    - 429  transcription or language model rate-limited (Retry-After set)
    - 502  Whisper or TTS upstream failure
    - 503  language model or commit store unavailable (Retry-After set)
    - 200  StreamingResponse(audio/mpeg) with X-Transcript, X-Answer,
           X-Citations, X-Answer-Status and X-Metadata-Truncated headers
    """
    audio_bytes = await _read_webm(file)

    # Raw bytes are passed through unmodified (Requirement 2.2).
    try:
        question = await _stt(audio_bytes)
    except TranscriptionUpstreamError as exc:
        logger.error("Transcription upstream error: %s", exc)
        status = getattr(exc, "status", 502)
        if status == 429:
            raise HTTPException(status_code=429, detail="Transcription is rate-limited. Try again shortly.",
                                headers={"Retry-After": str(exc.retry_after or 30)})
        raise HTTPException(status_code=502, detail="Transcription service unavailable")

    question = redact_text(question)

    try:
        rag = get_rag_engine(repo_id)
        if rag is None:
            rag_response = RAGResponse(text=NOT_INGESTED_TEXT, fallback=True, status="not_ingested")
        else:
            rag_response = await rag.answer(question)
    except ServiceError as err:
        raise to_http(err)

    if rag_response.fallback and rag_response.text == _BAD_CITATION_TEXT:
        raise HTTPException(status_code=422, detail=_BAD_CITATION_TEXT)

    tts = get_tts_service()
    try:
        audio_stream = await tts.stream_speech(rag_response.text)
    except TTSUpstreamError as exc:
        logger.error("TTS upstream error: %s", exc)
        raise HTTPException(status_code=502, detail="Speech synthesis service unavailable")

    citations = [] if rag_response.fallback else citation_objects(rag, rag_response.cited_shas)
    headers = build_voice_headers(question, rag_response.text, citations,
                                  status=getattr(rag_response, "status", "answered"),
                                  timeline=getattr(rag_response, "timeline", None))
    if _turn_store is not None:
        repo_id = getattr(rag, "repo_id", None) if rag is not None else None
        headers["X-Turn-Id"] = _turn_store.put(turn_record(
            question, rag_response, repo_id if isinstance(repo_id, str) else None,
            demo_auth.session_id_of(request) if demo_limits.demo_limits_active() else None))
        if isinstance(repo_id, str):
            headers["X-Repo-Id"] = repo_id
    return StreamingResponse(audio_stream, media_type="audio/mpeg", headers=headers)