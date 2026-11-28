# backend/audio/transcription.py — Transcription_Service

from __future__ import annotations

import logging

from openai import AsyncOpenAI

from config import GROQ_BASE_URL, STT_MODEL, Settings

logger = logging.getLogger(__name__)


class TranscriptionUpstreamError(Exception):
    """Raised when the speech-to-text API call fails for any reason."""


async def transcribe(audio_bytes: bytes) -> str:
    """
    Transcribe raw WebM audio bytes to plain text using Groq-hosted Whisper
    (whisper-large-v3-turbo) through its OpenAI-compatible endpoint.

    Raises TranscriptionUpstreamError on any configuration, API, or network failure.
    """
    try:
        settings = Settings()
        client = AsyncOpenAI(api_key=settings.groq_api_key, base_url=GROQ_BASE_URL)
        response = await client.audio.transcriptions.create(
            model=STT_MODEL,
            file=("audio.webm", audio_bytes, "audio/webm"),
        )
        return response.text
    except Exception as exc:
        raise TranscriptionUpstreamError(str(exc)) from exc