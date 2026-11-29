# backend/ingestion/repos.py - per-repository isolation and path safety
#
# Every ingested repository gets its own ChromaDB collection, so retrieval,
# citation validation and commit lookups are scoped by construction: a query
# for one repository cannot see another repository's commits.

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

import chromadb

COLLECTION_PREFIX = "repo_"
KIND = "repository"
CHUNK_KIND = "repository_chunks"
CHUNK_SUFFIX = "_chunks"
_REPO_ID = re.compile(r"^[0-9a-f]{16}$")


class RepoPathError(ValueError):
    """The supplied repo_path is unsafe or not a git repository."""


@dataclass
class RepoInfo:
    repo_id: str
    name: str
    path: str
    commit_count: int

    def as_dict(self) -> dict:
        return {"repo_id": self.repo_id, "name": self.name, "path": self.path,
                "commit_count": self.commit_count}


def _parse_roots(raw: str | None) -> list[Path]:
    if not raw:
        return []
    parts = re.split(r"[;,\n]" if os.name == "nt" else r"[;,:\n]", raw)
    return [Path(p.strip()).resolve() for p in parts if p.strip()]


def validate_repo_path(raw: str | None, allowed_roots: str | None = None) -> Path:
    """Return the resolved repository path or raise RepoPathError.

    Rules: non-empty; no NUL bytes; absolute (never resolved against the
    server's working directory); no UNC or device paths; an existing
    directory containing a git repository at its root; and, when
    ``allowed_roots`` is configured, inside one of those roots.
    """
    if raw is None or not str(raw).strip():
        raise RepoPathError("repo_path is required")
    text = str(raw).strip()
    if "\x00" in text:
        raise RepoPathError("repo_path contains invalid characters")
    if text.startswith(("\\\\", "//")):
        raise RepoPathError("Network and device paths are not allowed")
    path = Path(text)
    if not path.is_absolute():
        raise RepoPathError(f"repo_path must be an absolute path: {text}")
    resolved = path.resolve()
    if not resolved.is_dir():
        raise RepoPathError(f"Not a valid Git repository: {text}")
    if not ((resolved / ".git").exists() or (resolved / "HEAD").is_file() and (resolved / "objects").is_dir()):
        raise RepoPathError(f"Not a valid Git repository: {text}")
    roots = _parse_roots(allowed_roots)
    if roots and not any(resolved == r or r in resolved.parents for r in roots):
        raise RepoPathError("repo_path is outside the allowed repository roots")
    return resolved


def repo_id_for(path: str | Path) -> str:
    """Stable id derived from the resolved, case-normalized repository path."""
    norm = os.path.normcase(str(Path(path).resolve()))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


class RepoStore:
    """Registry of ingested repositories, one ChromaDB collection each."""

    def __init__(self, client: chromadb.ClientAPI, embedding_function=None) -> None:
        self._client = client
        self._ef = embedding_function

    @staticmethod
    def collection_name(repo_id: str) -> str:
        return COLLECTION_PREFIX + repo_id

    @staticmethod
    def chunk_collection_name(repo_id: str) -> str:
        return COLLECTION_PREFIX + repo_id + CHUNK_SUFFIX

    def register(self, path: str | Path) -> tuple[RepoInfo, chromadb.Collection]:
        resolved = Path(path).resolve()
        repo_id = repo_id_for(resolved)
        col = self._client.get_or_create_collection(
            self.collection_name(repo_id),
            embedding_function=self._ef,
            metadata={"kind": KIND, "repo_id": repo_id, "name": resolved.name, "path": str(resolved)},
        )
        self._client.get_or_create_collection(
            self.chunk_collection_name(repo_id),
            embedding_function=self._ef,
            metadata={"kind": CHUNK_KIND, "repo_id": repo_id},
        )
        return RepoInfo(repo_id, resolved.name, str(resolved), col.count()), col

    def chunks(self, repo_id: str) -> chromadb.Collection | None:
        """Hunk-chunk collection for *repo_id* (created on demand for older stores)."""
        if not _REPO_ID.match(repo_id or "") or self.collection(repo_id) is None:
            return None
        return self._client.get_or_create_collection(
            self.chunk_collection_name(repo_id), embedding_function=self._ef,
            metadata={"kind": CHUNK_KIND, "repo_id": repo_id},
        )

    def collection(self, repo_id: str) -> chromadb.Collection | None:
        if not _REPO_ID.match(repo_id or ""):
            return None
        try:
            return self._client.get_collection(self.collection_name(repo_id), embedding_function=self._ef)
        except Exception:
            return None

    def list(self) -> list[RepoInfo]:
        repos: list[RepoInfo] = []
        for item in self._client.list_collections():
            name = item if isinstance(item, str) else item.name
            if not name.startswith(COLLECTION_PREFIX):
                continue
            col = self._client.get_collection(name, embedding_function=self._ef)
            meta = col.metadata or {}
            if meta.get("kind") != KIND:
                continue
            repos.append(RepoInfo(meta.get("repo_id", name[len(COLLECTION_PREFIX):]),
                                  meta.get("name", ""), meta.get("path", ""), col.count()))
        return sorted(repos, key=lambda r: r.name.lower())

    def get(self, repo_id: str) -> RepoInfo | None:
        return next((r for r in self.list() if r.repo_id == repo_id), None)

    def delete(self, repo_id: str) -> bool:
        if self.collection(repo_id) is None:
            return False
        self._client.delete_collection(self.collection_name(repo_id))
        try:
            self._client.delete_collection(self.chunk_collection_name(repo_id))
        except Exception:
            pass  # stores created before Phase 3 have no chunk collection
        return True