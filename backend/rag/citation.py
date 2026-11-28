# backend/rag/citation.py — Citation_Validator

from __future__ import annotations

import re
from dataclasses import dataclass

import chromadb

SHA_PATTERN = re.compile(r'\[SHA:([0-9a-f]{40})\]')


@dataclass
class ValidationResult:
    valid: bool
    missing_shas: list[str]  # SHAs cited in the response but absent from ChromaDB


def extract_citations(text: str) -> list[str]:
    """Return all 40-char hex SHAs found in [SHA:<sha>] tokens within *text*."""
    return SHA_PATTERN.findall(text)


def validate_citations(shas: list[str], collection: chromadb.Collection) -> ValidationResult:
    """Check that every SHA in *shas* exists as a document ID in *collection*.

    Calls ``collection.get`` once with the de-duplicated SHAs and compares the returned IDs
    against the input list.  Any SHA absent from the result set is recorded as
    missing.
    """
    if not shas:
        return ValidationResult(valid=True, missing_shas=[])

    # A response may cite the same commit several times; ChromaDB rejects duplicate IDs.
    unique_shas = list(dict.fromkeys(shas))
    result = collection.get(ids=unique_shas)
    found: set[str] = set(result["ids"])
    missing = [sha for sha in unique_shas if sha not in found]
    return ValidationResult(valid=len(missing) == 0, missing_shas=missing)
