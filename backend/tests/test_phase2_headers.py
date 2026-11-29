# Phase 2: voice metadata headers are byte-budgeted and never clip inside a [SHA:...] tag.

from __future__ import annotations

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from audio.metadata import (ANSWER_HEADER, CITATIONS_HEADER, ELLIPSIS, METADATA_HEADER_BUDGET, NODE_HEADER_LIMIT,
                            STATUS_HEADER, TRANSCRIPT_HEADER, TRUNCATED_HEADER, build_voice_headers, clip_utf8,
                            decode_header_value, header_bytes)

COMPLETE_TAG = re.compile(r"\[SHA:[0-9a-f]{40}\]")
PARTIAL_TAG_END = re.compile(r"\[(?:S(?:H(?:A(?::[0-9a-fA-F]{0,40})?)?)?)?$")
TYPICAL_OTHER_HEADERS = 1_200  # status line, content-type, date, server, CORS, proxy additions

_hex40 = st.text(alphabet="0123456789abcdef", min_size=40, max_size=40)
_citation = st.fixed_dictionaries({"sha": _hex40, "short_sha": st.text(min_size=7, max_size=7),
                                   "message": st.text(max_size=200), "author": st.text(max_size=60),
                                   "timestamp": st.text(max_size=32)})


@st.composite
def answers(draw):
    """Prose interleaved with citation tags, sometimes far over budget, in any script."""
    parts = []
    for _ in range(draw(st.integers(0, 120))):
        parts.append(draw(st.text(max_size=120)))
        if draw(st.booleans()):
            parts.append(f" [SHA:{draw(_hex40)}]")
    return "".join(parts)


def _metadata_bytes(headers: dict) -> int:
    return header_bytes({k: v for k, v in headers.items() if k != "Cache-Control"})


# Feature: necrocommit, Property 17: voice metadata headers fit the byte budget and stay ASCII
@given(transcript=st.text(max_size=3000), answer=answers(), citations=st.lists(_citation, max_size=30),
       status=st.sampled_from(["answered", "partial", "unknown", "not_ingested", "BAD STATUS!"]))
@settings(max_examples=100, deadline=None)
def test_headers_fit_budget_and_never_clip_mid_tag(transcript, answer, citations, status):
    h = build_voice_headers(transcript, answer, citations, status=status)
    assert _metadata_bytes(h) <= METADATA_HEADER_BUDGET
    assert header_bytes(h) + TYPICAL_OTHER_HEADERS <= NODE_HEADER_LIMIT
    for value in h.values():
        value.encode("ascii")
    decoded = decode_header_value(h[ANSWER_HEADER])
    # Clipping never cuts a real tag. (The original may itself contain stray "[SHA:" text.)
    if decoded != answer:
        body = (decoded[: -len(ELLIPSIS)] if decoded.endswith(ELLIPSIS) else decoded).rstrip()
        assert answer.startswith(body)
        last = body.rfind("[SHA:")
        if last != -1 and "]" not in body[last:]:
            assert not COMPLETE_TAG.match(answer, last)
        partial = PARTIAL_TAG_END.search(body)
        if partial:
            assert not COMPLETE_TAG.match(answer, partial.start())
    clipped = h[TRUNCATED_HEADER] == "1"
    if decoded.endswith(ELLIPSIS) and decoded != answer:
        assert answer.startswith(decoded[: -len(ELLIPSIS)])
        assert clipped
    if not clipped:
        assert decoded == answer and decode_header_value(h[TRANSCRIPT_HEADER]) == transcript
    assert h[STATUS_HEADER] in {"answered", "partial", "unknown", "not_ingested"}


@given(text=st.text(max_size=4000), limit=st.integers(min_value=3, max_value=3000))
@settings(max_examples=100, deadline=None)
def test_clip_utf8_respects_bytes_and_characters(text, limit):
    out, clipped = clip_utf8(text, limit)
    assert len(out.encode("utf-8")) <= max(limit, len(ELLIPSIS.encode()))
    assert clipped == (len(text.encode("utf-8")) > limit)


def test_worst_case_multibyte_payloads_stay_under_node_limit():
    cit = {"sha": "a" * 40, "short_sha": "a" * 7, "message": "\U0001F47B" * 120, "author": "\u754c" * 60,
           "timestamp": "2024-01-02T00:00:00+00:00"}
    for ch in ("a", "\u754c", "\U0001F47B"):
        h = build_voice_headers(ch * 5000, (ch * 50 + f" [SHA:{'b' * 40}] ") * 400, [cit] * 20)
        assert _metadata_bytes(h) <= METADATA_HEADER_BUDGET
        assert header_bytes(h) + TYPICAL_OTHER_HEADERS <= NODE_HEADER_LIMIT
        assert h[TRUNCATED_HEADER] == "1"
        decode_header_value(h[CITATIONS_HEADER])  # still valid JSON-in-Base64


def test_short_turns_are_unchanged():
    h = build_voice_headers("Why SQLite?", f"Atomic writes [SHA:{'c' * 40}].", [], status="answered")
    assert decode_header_value(h[ANSWER_HEADER]) == f"Atomic writes [SHA:{'c' * 40}]."
    assert h[TRUNCATED_HEADER] == "0" and h[STATUS_HEADER] == "answered"