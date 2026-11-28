# Unit tests for ingestion pipeline edge cases
# Requirements: 1.2, 1.4, 1.5

from __future__ import annotations

import json
import os
import uuid
from unittest.mock import MagicMock, patch

import chromadb
import pytest

from ingestion.pipeline import IngestResult, ingest_repository


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FAKE_EMBEDDING = [0.0] * 384  # DefaultEmbeddingFunction (all-MiniLM-L6-v2) dimension


def _make_collection() -> chromadb.Collection:
    """Return a fresh isolated in-memory ChromaDB collection."""
    client = chromadb.EphemeralClient()
    return client.create_collection(
        name=f"commits_{uuid.uuid4().hex}",
        metadata={"hnsw:space": "cosine"},
    )


def _fake_embed(text: str) -> list[float]:
    """Stand-in for the local embedding model so tests never load ONNX weights."""
    return FAKE_EMBEDDING


# ---------------------------------------------------------------------------
# Test 1: Zero-commit repo — IngestResult(ingested=0, skipped=0, errors=[])
# Requirement 1.2: pipeline handles repos with no traversable commits
# ---------------------------------------------------------------------------

def test_zero_commit_repo_returns_empty_result(tmp_path):
    """
    When a valid Git repository has no commits reachable from HEAD,
    ingest_repository should return IngestResult(ingested=0, skipped=0, errors=[]).

    We mock iter_commits to return an empty list, isolating the loop logic
    from the actual git state (a bare repo with no HEAD would raise).
    """
    collection = _make_collection()

    with (
        patch("ingestion.pipeline._embed", side_effect=_fake_embed),
        patch("ingestion.pipeline.git.Repo") as mock_repo_cls,
    ):
        mock_repo = MagicMock()
        mock_repo.iter_commits.return_value = iter([])
        mock_repo_cls.return_value = mock_repo

        result = ingest_repository(str(tmp_path), collection)

    assert result.ingested == 0
    assert result.skipped == 0
    assert result.errors == []
    assert collection.count() == 0


# ---------------------------------------------------------------------------
# Test 2: Invalid repo path — ValueError with path in message
# Requirement 1.4: descriptive error identifying the invalid path
# ---------------------------------------------------------------------------

def test_invalid_repo_path_raises_value_error(tmp_path):
    """
    When ingest_repository is called with a path that is not a valid Git
    repository, it must raise ValueError and the error message must contain
    the supplied path string.
    """
    invalid_path = str(tmp_path / "not_a_repo")
    collection = _make_collection()

    with pytest.raises(ValueError) as exc_info:
        ingest_repository(invalid_path, collection)

    assert invalid_path in str(exc_info.value), (
        f"Expected path '{invalid_path}' in error message, got: {exc_info.value}"
    )


def test_nonexistent_path_raises_value_error():
    """
    When ingest_repository is called with a path that does not exist at all,
    it must raise ValueError containing that path in the message.
    """
    bogus_path = "/nonexistent/path/that/cannot/exist/xyz123"
    collection = _make_collection()

    with pytest.raises(ValueError) as exc_info:
        ingest_repository(bogus_path, collection)

    assert bogus_path in str(exc_info.value)


# ---------------------------------------------------------------------------
# Test 3: Known SHA already in collection — skipped increments, size unchanged
# Requirement 1.5: skip re-embedding without raising an error
# ---------------------------------------------------------------------------

def test_known_sha_is_skipped(tmp_path):
    """
    When a commit's SHA already exists in the ChromaDB collection,
    ingest_repository must increment skipped by 1 and leave the collection
    count unchanged.
    """
    collection = _make_collection()

    # Pre-populate the collection with a record whose SHA matches what git will return
    known_sha = "a" * 40  # 40-char hex SHA

    collection.upsert(
        ids=[known_sha],
        documents=["pre-existing commit message\n"],
        embeddings=[FAKE_EMBEDDING],
        metadatas=[{
            "author_name": "Ghost Dev",
            "author_email": "ghost@example.com",
            "timestamp": "2023-01-01T00:00:00",
            "message": "pre-existing commit message",
            "file_paths": json.dumps([]),
        }],
    )

    count_before = collection.count()
    assert count_before == 1

    # Build a fake git commit whose hexsha matches the pre-existing record
    fake_commit = MagicMock()
    fake_commit.hexsha = known_sha

    with (
        patch("ingestion.pipeline._embed", side_effect=_fake_embed),
        patch("ingestion.pipeline.git.Repo") as mock_repo_cls,
    ):
        mock_repo = MagicMock()
        mock_repo.iter_commits.return_value = iter([fake_commit])
        mock_repo_cls.return_value = mock_repo

        result = ingest_repository(str(tmp_path), collection)

    assert result.skipped == 1, f"Expected skipped=1, got {result.skipped}"
    assert result.ingested == 0, f"Expected ingested=0, got {result.ingested}"
    assert collection.count() == count_before, (
        f"Collection size changed: expected {count_before}, got {collection.count()}"
    )
