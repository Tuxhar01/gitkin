# Shared helpers for Phase 2 tests: deterministic embeddings, tiny repos, stub LLM.

from __future__ import annotations

import hashlib
import json
import math
import re
import types
from pathlib import Path
from unittest.mock import AsyncMock

import chromadb
from chromadb.api.types import EmbeddingFunction

from ingestion.repos import RepoStore
from tests.eval.fixture_repos import Author, CommitSpec, build_repo

DIMS = 64
ALICE = Author("Alice Moss", "alice@alpha.example")
BOB = Author("Bob Reyes", "bob@bravo.example")


def hash_vector(text: str) -> list[float]:
    """Bag-of-words hashing embedding: deterministic, offline, roughly topical."""
    v = [0.0] * DIMS
    for word in re.findall(r"[a-z0-9]+", (text or "").lower()):
        v[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIMS] += 1.0
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


class HashEF(EmbeddingFunction):
    def __init__(self) -> None:
        pass

    def __call__(self, input):  # noqa: A002 (chromadb protocol name)
        return [hash_vector(t) for t in input]

    @staticmethod
    def name() -> str:
        return "test-hash"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config):  # noqa: ARG004
        return HashEF()


def alpha_commits() -> list[CommitSpec]:
    return [
        CommitSpec("a1", ALICE, "Use SQLite for ledger storage\n\nSQLite gives atomic transactions for transfers.",
                   {"alpha/storage.py": 'import sqlite3\n\nDB_PATH = "alpha.db"\n'}),
        CommitSpec("a2", ALICE, "Retry writes when the database is locked\n\nRetry up to 3 times with a 50 ms pause.",
                   {"alpha/storage.py": 'import sqlite3\nimport time\n\nDB_PATH = "alpha.db"\nRETRIES = 3\n'}),
    ]


def bravo_commits() -> list[CommitSpec]:
    return [
        CommitSpec("b1", BOB, "Move storage from SQLite to PostgreSQL\n\nPostgreSQL handles concurrent writers.",
                   {"bravo/storage.py": 'import psycopg\n\nDSN = "postgresql://bravo@localhost/bravo"\n'}),
        CommitSpec("b2", BOB, "Add a Redis cache for subscriber lists",
                   {"bravo/cache.py": 'import redis\n'}),
    ]


def hash_many(texts: list[str]) -> list[list[float]]:
    return [hash_vector(t) for t in texts]


def patch_embeddings(monkeypatch) -> None:
    """Replace the local ONNX model with deterministic hashing (single and batched paths)."""
    monkeypatch.setattr("ingestion.pipeline._embed", hash_vector)
    monkeypatch.setattr("ingestion.pipeline._embed_many", hash_many)


def make_store(tmp: Path) -> RepoStore:
    return RepoStore(chromadb.PersistentClient(path=str(tmp / "store")), HashEF())


def build_and_ingest(store: RepoStore, tmp: Path, name: str, commits: list[CommitSpec], epoch_offset: int = 0):
    """Build a repo and ingest it (commits + hunk chunks). Requires patch_embeddings()."""
    from ingestion.pipeline import ingest_repository

    repo = build_repo(name, commits, tmp / "repos", epoch_offset=epoch_offset)
    info, col = store.register(repo.path)
    ingest_repository(str(repo.path), col, store.chunks(info.repo_id))
    return repo, info, col


def stub_client(content: str | None = None, side_effect=None):
    """Fake AsyncOpenAI client whose chat completion returns *content* (or raises)."""
    message = types.SimpleNamespace(content=content)
    response = types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)], usage=None)
    create = AsyncMock(return_value=response, side_effect=side_effect)
    return types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))


def contract_reply(claims: list[dict], unknown: list[str] | None = None, status: str = "answered") -> str:
    return json.dumps({"status": status, "claims": claims, "unknown": unknown or []})


def engine_settings(tmp: Path):
    persona = tmp / "persona.txt"
    persona.write_text("You are the ghost of the repository.", encoding="utf-8")
    return types.SimpleNamespace(persona_prompt_path=str(persona), groq_api_key="test", top_k=5,
                                 llm_timeout_s=5.0, llm_max_retries=0)