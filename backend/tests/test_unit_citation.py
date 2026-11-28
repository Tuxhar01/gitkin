# Unit tests for Citation_Validator edge cases
# Requirements: 3.4, 3.5

from __future__ import annotations

import uuid

import chromadb

from rag.citation import validate_citations

FAKE_EMBEDDING = [0.0] * 384


def _collection_with(*shas: str) -> chromadb.Collection:
    col = chromadb.EphemeralClient().create_collection(name=f"commits_{uuid.uuid4().hex}")
    for sha in shas:
        col.upsert(ids=[sha], documents=["msg"], embeddings=[FAKE_EMBEDDING], metadatas=[{"message": "msg"}])
    return col


def test_repeated_citation_of_same_sha_is_valid():
    """An answer citing one commit several times must validate, not raise DuplicateIDError."""
    sha = "a" * 40
    result = validate_citations([sha, sha, sha], _collection_with(sha))
    assert result.valid is True
    assert result.missing_shas == []


def test_repeated_unknown_sha_reported_once():
    known, unknown = "a" * 40, "b" * 40
    result = validate_citations([unknown, known, unknown], _collection_with(known))
    assert result.valid is False
    assert result.missing_shas == [unknown]