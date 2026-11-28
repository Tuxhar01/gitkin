# Property-based tests for ingestion pipeline (Properties 2, 3, 4)
# Feature: necrocommit

from __future__ import annotations

import json
import uuid

import chromadb
from hypothesis import given, settings
from hypothesis import strategies as st

from ingestion.models import CommitRecord

# ---------------------------------------------------------------------------
# Hypothesis strategies
# ---------------------------------------------------------------------------

_HEX_CHARS = "0123456789abcdef"


def sha_strategy() -> st.SearchStrategy[str]:
    """Generate a valid 40-character lowercase hex SHA."""
    return st.text(alphabet=_HEX_CHARS, min_size=40, max_size=40)


def commit_record_strategy(
    *,
    diff: st.SearchStrategy[str] | None = None,
) -> st.SearchStrategy[CommitRecord]:
    """
    Generate valid CommitRecord objects.

    Parameters
    ----------
    diff:
        Override strategy for the ``diff`` field.  Defaults to arbitrary text.
    """
    diff_st = diff if diff is not None else st.text()
    return st.builds(
        CommitRecord,
        sha=sha_strategy(),
        author_name=st.text(min_size=1, max_size=100),
        author_email=st.emails(),
        timestamp=st.datetimes().map(lambda dt: dt.isoformat()),
        message=st.text(min_size=1, max_size=500),
        diff=diff_st,
        file_paths=st.lists(st.text(min_size=1, max_size=100), max_size=10),
    )


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

FAKE_EMBEDDING = [0.0] * 1536


def _make_isolated_chroma() -> chromadb.Collection:
    """
    Return a fresh in-memory ChromaDB collection.

    Each call creates a new EphemeralClient with a UUID-named collection so
    that Hypothesis examples never share state across invocations.
    """
    client = chromadb.EphemeralClient()
    collection = client.create_collection(
        name=f"commits_{uuid.uuid4().hex}",
        metadata={"hnsw:space": "cosine"},
    )
    return collection


def _ingest_record(record: CommitRecord, collection: chromadb.Collection) -> None:
    """
    Replicate the per-commit upsert logic from ``pipeline.ingest_repository``
    without touching git or making real OpenAI calls.

    Mirrors Requirements 1.3, 1.5, 1.6:
    - Skip (don't upsert) if SHA is already present.
    - Store ``message + "\\n" + diff`` as the document text.
    - Upsert with SHA as id; all other fields go into metadata.
    """
    # Skip-if-present (Requirement 1.5)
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


# ---------------------------------------------------------------------------
# Property 2: Ingestion SHA round-trip
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 2: ingestion SHA round-trip
@given(record=commit_record_strategy())
@settings(max_examples=100, deadline=None)
def test_ingested_sha_matches_original(record: CommitRecord) -> None:
    """
    For any CommitRecord with a 40-character SHA field, after the record is
    ingested into ChromaDB the document ID stored must equal the SHA of the
    original CommitRecord exactly (character-for-character).

    Validates: Requirements 1.6, 6.2
    """
    collection = _make_isolated_chroma()
    _ingest_record(record, collection)

    result = collection.get(ids=[record.sha])
    assert result["ids"] == [record.sha], (
        f"Expected id '{record.sha}' in ChromaDB, got {result['ids']}"
    )


# ---------------------------------------------------------------------------
# Property 3: Idempotent ingestion
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 3: idempotent ingestion
@given(record=commit_record_strategy())
@settings(max_examples=100, deadline=None)
def test_reingest_does_not_grow_collection(record: CommitRecord) -> None:
    """
    For any CommitRecord, ingesting it once and then ingesting it a second time
    must leave the total document count in the ChromaDB collection unchanged.

    Validates: Requirements 1.5, 6.3
    """
    collection = _make_isolated_chroma()

    _ingest_record(record, collection)
    count_after_first = collection.count()

    _ingest_record(record, collection)
    count_after_second = collection.count()

    assert count_after_second == count_after_first, (
        f"Collection grew after re-ingesting the same record: "
        f"{count_after_first} → {count_after_second}"
    )


# ---------------------------------------------------------------------------
# Property 4: Empty-diff commits are retained
# ---------------------------------------------------------------------------

# Feature: necrocommit, Property 4: empty-diff commits are retained
@given(record=commit_record_strategy(diff=st.just("")))
@settings(max_examples=100, deadline=None)
def test_empty_diff_commit_is_stored(record: CommitRecord) -> None:
    """
    For any commit whose diff is an empty string, the Ingestion_Pipeline must
    still produce a CommitRecord and that record must appear in ChromaDB after
    ingestion (document count >= 1 and the SHA is retrievable).

    Validates: Requirements 1.2
    """
    assert record.diff == "", "Strategy must produce empty diff"

    collection = _make_isolated_chroma()
    _ingest_record(record, collection)

    result = collection.get(ids=[record.sha])
    assert len(result["ids"]) == 1, (
        f"Empty-diff commit {record.sha!r} was not stored in ChromaDB"
    )
    assert result["ids"][0] == record.sha
