# backend/tts/service.py — TTS_Service (edge-tts, no API key required)

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator

import edge_tts

from config import DEFAULT_TTS_VOICE

logger = logging.getLogger(__name__)

# Inline citation tokens are for the reader, not the listener: never speak them.
_CITATION_TOKEN = re.compile(r"\s*\[SHA:[0-9a-fA-F]{40}\]")


class TTSUpstreamError(Exception):
    """Raised when speech synthesis fails before any bytes are yielded."""


def _speakable(text: str) -> str:
    """Remove [SHA:<40-hex>] tokens so the voice does not read them aloud."""
    cleaned = _CITATION_TOKEN.sub("", text).strip()
    return cleaned or text


async def _next_audio(stream: AsyncIterator[dict]) -> bytes | None:
    """Return the next audio payload from an edge-tts stream, or None when exhausted."""
    async for message in stream:
        if message.get("type") == "audio":
            return message["data"]
    return None


class TTS_Service:
    """Streams MP3 audio produced by edge-tts (Microsoft Edge neural voices).

    Usage in a FastAPI route::

        try:
            stream = await tts_service.stream_speech(text)
        except TTSUpstreamError:
            raise HTTPException(502, "Speech synthesis service unavailable")
        return StreamingResponse(stream, media_type="audio/mpeg")
    """

    def __init__(self, voice: str = DEFAULT_TTS_VOICE) -> None:
        self._voice = voice

    async def stream_speech(self, text: str) -> AsyncIterator[bytes]:
        """Return an async iterator yielding MP3 chunks as edge-tts produces them.

        The first audio chunk is fetched *before* this coroutine returns, so a
        connection or synthesis failure raises :class:`TTSUpstreamError` here
        and the router can answer HTTP 502 with no partial audio sent.

        Requirement 4.1 — stream audio bytes back to the browser.
        Requirement 4.3 — forward each chunk as received; do not buffer.
        Requirement 4.4 — raise before yielding any bytes on error.
        Requirement 4.5 — close the stream cleanly.
        """
        communicate = edge_tts.Communicate(_speakable(text), self._voice)
        stream = communicate.stream()

        try:
            first = await _next_audio(stream)
            if first is None:
                raise RuntimeError("edge-tts returned no audio")
        except Exception as exc:
            logger.error("TTS upstream error: %s", exc)
            await self._close(stream)
            raise TTSUpstreamError("Speech synthesis service unavailable") from exc

        return self._iter_chunks(stream, first)

    @staticmethod
    async def _close(stream: AsyncIterator[dict]) -> None:
        aclose = getattr(stream, "aclose", None)
        if aclose is not None:
            try:
                await aclose()
            except Exception:  # cleanup must never mask the original error
                pass

    @classmethod
    async def _iter_chunks(cls, stream: AsyncIterator[dict], first: bytes) -> AsyncIterator[bytes]:
        """Yield the prefetched chunk, then every following audio chunk."""
        try:
            yield first
            while True:
                chunk = await _next_audio(stream)
                if chunk is None:
                    break
                yield chunk
        except Exception as exc:
            # Mid-stream error: log and stop; the response ends early.
            logger.error("TTS stream interrupted: %s", exc)
        finally:
            await cls._close(stream)