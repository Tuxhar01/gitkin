# backend/audio/transcription.py - Transcription_Service

from __future__ import annotations

import logging

import openai
from openai import AsyncOpenAI

from config import GROQ_BASE_URL, STT_MODEL, Settings

logger = logging.getLogger(__name__)


class TranscriptionUpstreamError(Exception):
    """Raised when the speech-to-text call fails. ``status`` is the HTTP code to return."""

    def __init__(self, message: str, status: int = 502, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


async def transcribe(audio_bytes: bytes) -> str:
    """Transcribe WebM audio with Groq-hosted Whisper (whisper-large-v3-turbo).

    Timeouts and retries are bounded by LLM_TIMEOUT_S and LLM_MAX_RETRIES.
    Raises TranscriptionUpstreamError on any configuration, API or network failure.
    """
    try:
        settings = Settings()
        client = AsyncOpenAI(api_key=settings.groq_api_key, base_url=GROQ_BASE_URL,
                             timeout=settings.llm_timeout_s, max_retries=settings.llm_max_retries)
        response = await client.audio.transcriptions.create(
            model=STT_MODEL,
            file=("audio.webm", audio_bytes, "audio/webm"),
        )
        return response.text
    except openai.RateLimitError as exc:
        raise TranscriptionUpstreamError(str(exc), status=429, retry_after=30) from exc
    except Exception as exc:
        raise TranscriptionUpstreamError(str(exc)) from exc