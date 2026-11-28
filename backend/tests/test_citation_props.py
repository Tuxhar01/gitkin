# Property-based tests for citation validator (Properties 1, 5)
# Feature: necrocommit

from __future__ import annotations

import json
import sys
import os
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import chromadb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ingestion.models import CommitRecord
from rag.citation import extract_citations, validate_citations
from rag.engine import RAG_Engine

# ---------------------------------------------------------------------------
# Hypothesis strategies (reused from test_ingestion_props pattern)
# ---------------------------------------------------------------------------

_HEX_CHARS = "0123456789abcdef"


def sha_strategy() -> st.SearchStrategy[str]:
    """Generate a valid 40-character lowercase hex SHA."""
    return st.text(alphabet=_HEX_CHARS, min_size=40, max_size=40)


@st.composite
def commit_record_strategy(draw: st.DrawFn) -> CommitRecord:
    """Generate valid CommitRecord objects with a 40-char hex SHA."""
    return CommitRecord(
        sha=draw(sha_strategy()),
        author_name=draw(st.text(min_size=1, max_size=100)),
        author_email=draw(st.emails()),
        timestamp=draw(st.datetimes().map(lambda dt: dt.isoformat())),
        message=draw(st.text(min_size=1, max_size=500)),
        diff=draw(st.text(max_size=500)),
        file_paths=draw(st.lists(st.text(min_size=1, max_size=100), max_size=10)),
    )


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

FAKE_EMBEDDING = [0.0] * 1536


def _make_isolated_chroma() -> chromadb.Collection:
    """Return a fresh in-memory ChromaDB collection for isolation."""
    client = chromadb.EphemeralClient()
    return client.create_collection(
        name=f"commits_{uuid.uuid4().hex}",
        metadata={"hnsw:space": "cosine"},
    )


def _ingest_record(record: CommitRecord, collection: chromadb.Collection) -> None:
    """Upsert a CommitRecord into ChromaDB with a fake embedding."""
    existing = collection.get(ids=[record.sha])
    if existing["ids"]:
        return

    embed_text = record.message + "\n" + record.diff
    collection.upsert(
        ids=[record.sha],
        documents=[embed_text],
        embeddings=[FAKE_EMBEDDING],
        metadatas=[{
            "author_name": record.author_name,
            "author_email": record.author_email,
            "timestamp": record.timestamp,
            "message": record.message,
            "file_paths": json.dumps(record.file_paths),
        }],
    )


def _make_settings(persona_path: str) -> MagicMock:
    """Return a MagicMock satisfying Settings usage in RAG_Engine."""
    settings_mock = MagicMock()
    settings_mock.persona_prompt_path = persona_path
    settings_mock.openai_api_key = "test-key"
    settings_mock.top_k = 5
    return settings_mock


# ---------------------------------------------------------------------------
# Property 5: Citation extraction completeness
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 5: citation extraction completeness
@given(shas=st.lists(sha_strategy(), min_size=0, max_size=10), noise=st.text())
@settings(max_examples=100, deadline=None)
def test_extract_citations_finds_all_tokens(shas: list[str], noise: str) -> None:
    """
    For any list of valid SHAs embedded as [SHA:...] tokens in a text string,
    extract_citations must find every SHA and return exactly as many results
    as there are SHA tokens (duplicates aside — unique SHAs each appear once).

    Validates: Requirements 3.4
    """
    text = noise + "".join(f"[SHA:{sha}]" for sha in shas) + noise
    extracted = extract_citations(text)
    assert len(extracted) == len(shas)
    for sha in shas:
        assert sha in extracted


# ---------------------------------------------------------------------------
# Property 1: Citation grounding
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 1: citation grounding
@given(
    commit_records=st.lists(commit_record_strategy(), min_size=1, max_size=20),
    question=st.text(min_size=1, max_size=200),
)
@settings(max_examples=100, deadline=None)
def test_all_citations_are_grounded(
    commit_records: list[CommitRecord],
    question: str,
) -> None:
    """
    For any set of CommitRecords ingested into an isolated ChromaDB collection,
    when RAG_Engine.answer() is called with a mocked LLM that returns a response
    containing only SHAs from the ingested set, every [SHA:...] token extracted
    from the response must exist in ChromaDB (validate_citations returns valid=True).

    Validates: Requirements 3.4, 3.5, 6.1
    """
    import asyncio

    collection = _make_isolated_chroma()

    # Deduplicate by SHA so the collection never has collisions
    seen: set[str] = set()
    unique_records: list[CommitRecord] = []
    for rec in commit_records:
        if rec.sha not in seen:
            seen.add(rec.sha)
            unique_records.append(rec)

    for rec in unique_records:
        _ingest_record(rec, collection)

    # Build a simulated LLM response that cites every ingested SHA
    simulated_llm_response = " ".join(f"[SHA:{rec.sha}]" for rec in unique_records)

    # --- Mock: OpenAI embeddings (question embedding step) ---
    embed_data = MagicMock()
    embed_data.embedding = FAKE_EMBEDDING
    embed_response = MagicMock()
    embed_response.data = [embed_data]

    # --- Mock: OpenAI chat completions (LLM answer step) ---
    llm_message = MagicMock()
    llm_message.content = simulated_llm_response
    llm_choice = MagicMock()
    llm_choice.message = llm_message
    llm_response = MagicMock()
    llm_response.choices = [llm_choice]

    mock_openai_client = MagicMock()
    mock_openai_client.embeddings = MagicMock()
    mock_openai_client.embeddings.create = AsyncMock(return_value=embed_response)
    mock_openai_client.chat = MagicMock()
    mock_openai_client.chat.completions = MagicMock()
    mock_openai_client.chat.completions.create = AsyncMock(return_value=llm_response)

    # ChromaDB query must return the ingested SHAs so the engine builds context.
    # We return all unique records up to top_k=5.
    top_k_records = unique_records[:5]
    query_ids = [rec.sha for rec in top_k_records]
    query_metadatas = [
        {
            "author_name": rec.author_name,
            "author_email": rec.author_email,
            "timestamp": rec.timestamp,
            "message": rec.message,
            "diff": rec.diff,
            "file_paths": json.dumps(rec.file_paths),
        }
        for rec in top_k_records
    ]
    collection.query = MagicMock(
        return_value={"ids": [query_ids], "metadatas": [query_metadatas]}
    )

    import tempfile, pathlib

    with tempfile.TemporaryDirectory() as tmpdir:
        persona_path = pathlib.Path(tmpdir) / "persona.txt"
        persona_path.write_text("You are a ghost developer.", encoding="utf-8")
        engine_settings = _make_settings(str(persona_path))

        with patch("rag.engine.openai.AsyncOpenAI", return_value=mock_openai_client):
            engine = RAG_Engine(engine_settings, collection)
            rag_response = asyncio.run(engine.answer(question))

    # The mocked LLM cited only ingested SHAs, so validation must pass.
    assert rag_response.fallback is False, (
        f"RAG engine returned fallback=True unexpectedly. "
        f"cited_shas={rag_response.cited_shas}"
    )

    cited_shas = extract_citations(rag_response.text)
    result = validate_citations(cited_shas, collection)

    assert result.valid is True, (
        f"validate_citations reported invalid but all SHAs were ingested. "
        f"missing_shas={result.missing_shas}"
    )
    assert result.missing_shas == [], (
        f"Expected no missing SHAs, got: {result.missing_shas}"
    )
