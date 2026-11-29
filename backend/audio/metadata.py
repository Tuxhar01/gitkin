# backend/audio/metadata.py - voice-turn metadata carried in response headers
#
# The /audio/transcribe body stays raw audio/mpeg. The transcript, the written
# answer and the validated citations travel alongside it in headers as Base64
# of UTF-8 text (header values must be ASCII).
#
# Size discipline: Node's HTTP parser (used by the Vite dev proxy) rejects
# responses whose headers exceed 16,384 bytes. Budgets below are in BYTES of the
# encoded header value, accounting for UTF-8 and Base64 expansion, and the
# metadata headers together never exceed METADATA_HEADER_BUDGET.
#
# Remaining transport limits (Phase 3/4): headers suit a short spoken answer
# and up to 20 citation summaries. Structured forensic payloads (claim lists
# with quotes, timelines, per-claim evidence states) do not fit and should move
# to a JSON turn endpoint that returns metadata plus an audio URL or stream id
# (or an SSE / multipart response) rather than growing these headers.

from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

TRANSCRIPT_HEADER = "X-Transcript"
ANSWER_HEADER = "X-Answer"
CITATIONS_HEADER = "X-Citations"
STATUS_HEADER = "X-Answer-Status"          # ASCII: answered | partial | unknown | not_ingested
TRUNCATED_HEADER = "X-Metadata-Truncated"  # "1" when any metadata value was clipped
TIMELINE_HEADER = "X-Timeline"             # Base64 JSON: [{"order","sha","stage","basis","date"}]
VOICE_METADATA_HEADERS = [TRANSCRIPT_HEADER, ANSWER_HEADER, CITATIONS_HEADER, STATUS_HEADER, TRUNCATED_HEADER,
                          TIMELINE_HEADER]

NODE_HEADER_LIMIT = 16_384
METADATA_HEADER_BUDGET = 12_288   # leaves 4 KB for status line, content, CORS and proxy headers
TRANSCRIPT_B64_MAX = 1_600
CITATIONS_B64_MAX = 3_600
TIMELINE_B64_MAX = 1_200
ANSWER_B64_MAX = METADATA_HEADER_BUDGET - TRANSCRIPT_B64_MAX - CITATIONS_B64_MAX - TIMELINE_B64_MAX - 320
MAX_CITATIONS = 20
ELLIPSIS = "\u2026"

_STATUS = re.compile(r"^[a-z_]{1,24}$")
_PARTIAL_TAG_END = re.compile(r"\[(?:S(?:H(?:A(?::[0-9a-fA-F]{0,40})?)?)?)?$")


def encode_header_value(text: str) -> str:
    """Encode *text* as Base64 of its UTF-8 bytes (always header-safe ASCII)."""
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def decode_header_value(value: str) -> str:
    """Inverse of :func:`encode_header_value`."""
    return base64.b64decode(value.encode("ascii"), validate=True).decode("utf-8")


def raw_budget(b64_max: int) -> int:
    """Largest UTF-8 byte count whose Base64 encoding fits in *b64_max* bytes."""
    return (b64_max // 4) * 3


def clip_utf8(text: str, max_bytes: int) -> tuple[str, bool]:
    """Clip *text* to at most *max_bytes* UTF-8 bytes (ellipsis included).

    Never splits a multi-byte character and never ends inside a [SHA:...] tag.
    """
    data = (text or "").encode("utf-8")
    if len(data) <= max_bytes:
        return text or "", False
    room = max(0, max_bytes - len(ELLIPSIS.encode("utf-8")))
    cut = data[:room].decode("utf-8", errors="ignore")
    start = cut.rfind("[SHA:")
    if start != -1 and "]" not in cut[start:]:
        cut = cut[:start]
    cut = _PARTIAL_TAG_END.sub("", cut).rstrip()
    return cut + ELLIPSIS, True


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


def _encode_citations(citations: list[dict], max_b64: int) -> tuple[str, bool]:
    items = [dict(c) for c in citations[:MAX_CITATIONS]]
    truncated = len(citations) > MAX_CITATIONS

    def enc(xs: list[dict]) -> str:
        return encode_header_value(json.dumps(xs, ensure_ascii=False, separators=(",", ":")))

    value = enc(items)
    if len(value) <= max_b64:
        return value, truncated
    for c in items:  # 1) shorten commit subjects
        if isinstance(c.get("message"), str):
            c["message"] = clip_utf8(c["message"], 60)[0]
    value = enc(items)
    if len(value) > max_b64:  # 2) keep only the SHA fields
        items = [{"sha": c.get("sha"), "short_sha": c.get("short_sha")} for c in items]
        value = enc(items)
    while len(value) > max_b64 and items:  # 3) drop trailing citations
        items.pop()
        value = enc(items)
    return value, True


def _encode_timeline(timeline: list[dict] | None, max_b64: int) -> tuple[str, bool]:
    """Compact timeline for the browser; the full entries are on /rag/answer."""
    items = [{"order": e.get("order"), "sha": e.get("sha"), "stage": e.get("stage"), "basis": e.get("basis"),
              "date": str(e.get("timestamp", ""))[:10]} for e in (timeline or []) if isinstance(e, dict)]

    def enc(xs: list[dict]) -> str:
        return encode_header_value(json.dumps(xs, separators=(",", ":")))

    value, clipped = enc(items), False
    while len(value) > max_b64 and items:
        items.pop()
        value, clipped = enc(items), True
    return value, clipped


def header_bytes(headers: dict[str, str]) -> int:
    """Bytes these headers occupy on the wire ("Name: value\\r\\n" each)."""
    return sum(len(k.encode()) + len(v.encode()) + 4 for k, v in headers.items())


def build_voice_headers(transcript: str, answer: str, citations: list[dict],
                        status: str = "answered", timeline: list[dict] | None = None) -> dict[str, str]:
    """Build the metadata headers for one voice turn, within METADATA_HEADER_BUDGET bytes."""
    t, t_cut = clip_utf8(transcript, raw_budget(TRANSCRIPT_B64_MAX))
    a, a_cut = clip_utf8(answer, raw_budget(ANSWER_B64_MAX))
    c, c_cut = _encode_citations(citations, CITATIONS_B64_MAX)
    tl, tl_cut = _encode_timeline(timeline, TIMELINE_B64_MAX)
    return {
        TRANSCRIPT_HEADER: encode_header_value(t),
        ANSWER_HEADER: encode_header_value(a),
        CITATIONS_HEADER: c,
        STATUS_HEADER: status if isinstance(status, str) and _STATUS.match(status) else "answered",
        TRUNCATED_HEADER: "1" if (t_cut or a_cut or c_cut or tl_cut) else "0",
        TIMELINE_HEADER: tl,
        # Metadata is per-turn; never let a cache replay another user's turn.
        "Cache-Control": "no-store",
    }