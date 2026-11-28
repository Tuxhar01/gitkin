# Property-based tests for RAG engine (Properties 8, 9)
# Feature: necrocommit

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from hypothesis import given, settings
import hypothesis.strategies as st

from rag.engine import _build_prompt
from ingestion.models import CommitRecord

# ---------------------------------------------------------------------------
# Hypothesis strategies
# ---------------------------------------------------------------------------

_HEX_CHARS = "0123456789abcdef"


@st.composite
def commit_record_strategy(draw: st.DrawFn) -> CommitRecord:
    """Generate valid CommitRecord objects with a 40-char hex SHA."""
    return CommitRecord(
        sha=draw(st.text(alphabet=_HEX_CHARS, min_size=40, max_size=40)),
        author_name=draw(st.text(min_size=1, max_size=100)),
        author_email=draw(st.emails()),
        timestamp=draw(st.datetimes().map(lambda dt: dt.isoformat())),
        message=draw(st.text(min_size=1, max_size=500)),
        diff=draw(st.text(max_size=500)),
        file_paths=draw(st.lists(st.text(min_size=1, max_size=100), max_size=10)),
    )


# ---------------------------------------------------------------------------
# Property 8: Prompt includes all retrieved commit fields
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 8: prompt includes all retrieved commit fields
@given(st.lists(commit_record_strategy(), min_size=1, max_size=10))
@settings(max_examples=100, deadline=None)
def test_build_prompt_contains_all_commit_fields(commits: list[CommitRecord]) -> None:
    """
    For any non-empty list of CommitRecords, the prompt produced by
    _build_prompt must contain the SHA, message, and diff (when non-empty)
    of every record in the user-content message.

    Validates: Requirements 3.2
    """
    question = "What changed?"
    persona = "You are a helpful assistant."

    prompt = _build_prompt(question, commits, persona)

    # Join all message content fields into a single searchable string
    full_text = " ".join(m["content"] for m in prompt)

    for rec in commits:
        assert rec.sha in full_text, (
            f"SHA {rec.sha!r} not found in prompt text"
        )
        assert rec.message in full_text, (
            f"Message {rec.message!r} not found in prompt text"
        )
        # Only assert diff presence when non-empty
        if rec.diff != "":
            assert rec.diff in full_text, (
                f"Diff {rec.diff!r} not found in prompt text"
            )


# ---------------------------------------------------------------------------
# Property 9: Persona prompt is always the first system message
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 9: persona prompt is always the first system message
@given(persona_text=st.text(min_size=1, max_size=500))
@settings(max_examples=100)
def test_persona_is_first_system_message(persona_text: str) -> None:
    """Validates: Requirements 5.4"""
    messages = _build_prompt("any question", commits=[], persona=persona_text)
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == persona_text
