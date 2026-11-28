# backend/audio/metadata.py — voice-turn metadata carried in response headers
#
# The /audio/transcribe body stays raw audio/mpeg. The transcript, the written
# answer, and the validated citations travel alongside it in headers. Header
# values must be ASCII, so each value is UTF-8 text encoded as standard Base64.

from __future__ import annotations

import base64
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

TRANSCRIPT_HEADER = "X-Transcript"
ANSWER_HEADER = "X-Answer"
CITATIONS_HEADER = "X-Citations"
VOICE_METADATA_HEADERS = [TRANSCRIPT_HEADER, ANSWER_HEADER, CITATIONS_HEADER]

# Keep the combined headers well under the 16 KB limit of Node's HTTP parser
# (used by the Vite dev proxy). Spoken answers are a few sentences, far below this.
MAX_TRANSCRIPT_CHARS = 1000
MAX_ANSWER_CHARS = 6000
MAX_CITATIONS = 20


def encode_header_value(text: str) -> str:
    """Encode *text* as Base64 of its UTF-8 bytes (always header-safe ASCII)."""
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def decode_header_value(value: str) -> str:
    """Inverse of :func:`encode_header_value`."""
    return base64.b64decode(value.encode("ascii"), validate=True).decode("utf-8")


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def citation_objects(rag: Any, shas: list[str]) -> list[dict]:
    """Return one ``{"sha", "short_sha", ...}`` object per unique cited SHA.

    Commit details come from ``rag.describe_commits`` when available. Any
    failure degrades to SHA-only objects so the audio turn is never lost.
    """
    unique = list(dict.fromkeys(shas))[:MAX_CITATIONS]
    if not unique:
        return []
    basic = [{"sha": sha, "short_sha": sha[:7]} for sha in unique]

    describe = getattr(rag, "describe_commits", None)
    if describe is None:
        return basic
    try:
        details = describe(unique)
        if not isinstance(details, list) or not all(
            isinstance(item, dict) and isinstance(item.get("sha"), str) for item in details
        ):
            return basic
        json.dumps(details)  # must be serialisable
        by_sha = {item["sha"]: item for item in details}
        return [by_sha.get(item["sha"], item) for item in basic]
    except Exception as exc:  # metadata must never break the voice turn
        logger.warning("Could not describe cited commits: %s", exc)
        return basic


def build_voice_headers(transcript: str, answer: str, citations: list[dict]) -> dict[str, str]:
    """Build the Base64-encoded metadata headers for one voice turn."""
    return {
        TRANSCRIPT_HEADER: encode_header_value(_clip(transcript, MAX_TRANSCRIPT_CHARS)),
        ANSWER_HEADER: encode_header_value(_clip(answer, MAX_ANSWER_CHARS)),
        CITATIONS_HEADER: encode_header_value(json.dumps(citations, ensure_ascii=False)),
        # Metadata is per-turn; never let a cache replay another user's turn.
        "Cache-Control": "no-store",
    }