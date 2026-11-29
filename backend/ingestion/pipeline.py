# backend/ingestion/pipeline.py - Ingestion_Pipeline
#
# Each commit is stored twice:
#   * one commit document (message + per-file diff with git-style headers) in the
#     repository's commit collection, keyed by SHA - used for citations and lookups;
#   * up to MAX_CHUNKS_PER_COMMIT hunk chunks (file path, status, diff window) in the
#     repository's chunk collection - so changes buried deep in large commits get
#     their own embedding instead of being cut off at the model's ~254-token limit.

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import chromadb
import git
import git.exc
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

from ingestion.models import CommitRecord
from security.redaction import redact

logger = logging.getLogger(__name__)

# Local ONNX model (all-MiniLM-L6-v2, 384 dims) bundled with ChromaDB: no API cost.
EMBEDDING_DIMS = 384
CHUNK_CHARS = 1200
MAX_CHUNKS_PER_FILE = 3
MAX_CHUNKS_PER_COMMIT = 12
# Paths that rarely carry the answer: indexed last, so they cannot crowd out real code.
_LOW_VALUE = ("_vendor/", "vendor/", "node_modules/", "third_party/", "/dist/", "dist/", "build/", ".min.",
              "package-lock.json", "yarn.lock", "poetry.lock", "pnpm-lock", "cargo.lock", "generated")

_embedding_fn: DefaultEmbeddingFunction | None = None


def get_embedding_function() -> DefaultEmbeddingFunction:
    """Return a shared ChromaDB DefaultEmbeddingFunction (model loads lazily)."""
    global _embedding_fn
    if _embedding_fn is None:
        _embedding_fn = DefaultEmbeddingFunction()
    return _embedding_fn


@dataclass
class IngestResult:
    ingested: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class FileDiff:
    path: str
    status: str            # added | deleted | renamed | modified
    patch: str
    old_path: str | None = None


def _status(d) -> str:
    if d.new_file:
        return "added"
    if d.deleted_file:
        return "deleted"
    if d.renamed_file:
        return "renamed"
    return "modified"


def _file_diffs(commit: git.Commit) -> list[FileDiff]:
    """Per-file diffs (root commits are diffed against the empty tree)."""
    try:
        diffs = (commit.parents[0].diff(commit, create_patch=True) if commit.parents
                 else commit.diff(git.NULL_TREE, create_patch=True))
    except Exception as exc:
        logger.warning("Could not extract diff for commit %s: %s", commit.hexsha, exc)
        return []
    out: list[FileDiff] = []
    for d in diffs:
        try:
            patch = d.diff
            if isinstance(patch, bytes):
                patch = patch.decode("utf-8", errors="replace")
            status = _status(d)
            path = d.b_path or d.a_path or ""
            out.append(FileDiff(path, status, patch or "", d.a_path if status == "renamed" else None))
        except Exception:
            continue
    return out


def file_header(fd: FileDiff) -> str:
    """git-style header so file names and statuses are visible to retrieval and the model."""
    old = fd.old_path or fd.path
    head = f"diff --git a/{old} b/{fd.path}\n"
    if fd.status == "added":
        head += "new file\n"
    elif fd.status == "deleted":
        head += "deleted file\n"
    elif fd.status == "renamed":
        head += f"rename from {old}\nrename to {fd.path}\n"
    return head


def _join_diffs(fds: list[FileDiff]) -> str:
    return "\n".join(file_header(fd) + fd.patch for fd in fds)


def _extract_diff(commit: git.Commit) -> str:
    """Unified diff of the commit with a git-style header before each file."""
    return _join_diffs(_file_diffs(commit))


def _get_file_paths(commit: git.Commit) -> list[str]:
    """Paths touched by the commit (kept for callers; ingestion derives paths from the diff)."""
    return [fd.path for fd in _file_diffs(commit)]


def _is_low_value(path: str) -> bool:
    low = path.lower()
    return any(h in low for h in _LOW_VALUE)


def _windows(patch: str, size: int) -> list[str]:
    windows, current = [], ""
    for line in patch.splitlines(keepends=True):
        while len(line) > size:  # pathological single line
            if current:
                windows.append(current)
                current = ""
            windows.append(line[:size])
            line = line[size:]
        if len(current) + len(line) > size and current:
            windows.append(current)
            current = ""
        current += line
    if current.strip():
        windows.append(current)
    return windows


def build_chunks(subject: str, fds: list[FileDiff]) -> list[tuple[str, dict]]:
    """Hunk-window chunks for one commit: (text, metadata), code before vendored/lock files."""
    ordered = sorted(enumerate(fds), key=lambda pair: (_is_low_value(pair[1].path), pair[0]))
    chunks: list[tuple[str, dict]] = []
    for _, fd in ordered:
        body = fd.patch if fd.patch.strip() else "(no textual changes)"
        for window in _windows(body, CHUNK_CHARS)[:MAX_CHUNKS_PER_FILE]:
            if len(chunks) >= MAX_CHUNKS_PER_COMMIT:
                return chunks
            text = f"{subject}\nFile: {fd.path} ({fd.status})\n{window}"
            chunks.append((text, {"path": fd.path, "status": fd.status}))
    return chunks


def _embed_many(texts: list[str]) -> list[list[float]]:
    """Embed texts locally in one batch with ChromaDB's DefaultEmbeddingFunction."""
    return [[float(x) for x in v] for v in get_embedding_function()(texts)]


def _embed(text: str) -> list[float]:
    return _embed_many([text])[0]


def _has_chunks(chunks: chromadb.Collection, sha: str) -> bool:
    try:
        return bool(chunks.get(where={"sha": sha}, limit=1, include=[])["ids"])
    except Exception:
        return False


def ingest_repository(repo_path: str, collection: chromadb.Collection,
                      chunks: chromadb.Collection | None = None) -> IngestResult:
    """
    Ingest all commits reachable from HEAD of the repository at repo_path into
    *collection* (and hunk chunks into *chunks* when given).

    Raises ValueError if repo_path is empty or not a valid Git repository.
    """
    # An empty path must never fall back to the server's working directory.
    if repo_path is None or not str(repo_path).strip():
        raise ValueError("repo_path is required")
    try:
        repo = git.Repo(repo_path, search_parent_directories=False)
    except (git.exc.InvalidGitRepositoryError, git.exc.NoSuchPathError):
        raise ValueError(f"Not a valid Git repository: {repo_path}")

    result = IngestResult()
    try:
        commits = list(repo.iter_commits("HEAD"))
    except git.exc.GitCommandError as exc:
        raise ValueError(f"Could not iterate commits in repository: {repo_path}: {exc}")

    for commit in commits:
        sha: str = commit.hexsha
        # Skip already-ingested commits (Requirement 1.5); backfill chunks for older stores.
        try:
            if collection.get(ids=[sha])["ids"] and (chunks is None or _has_chunks(chunks, sha)):
                result.skipped += 1
                continue
        except Exception as exc:
            logger.warning("ChromaDB get failed for SHA %s: %s", sha, exc)

        try:
            # Redact credentials before anything is embedded, stored or sent out.
            message, redactions = redact(commit.message.strip() if commit.message else "")
            fds = _file_diffs(commit)
            for fd in fds:
                fd.patch, n = redact(fd.patch)
                redactions += n
            diff_text = _join_diffs(fds)
            record = CommitRecord(
                sha=sha,
                author_name=commit.author.name or "",
                author_email=commit.author.email or "",
                timestamp=commit.authored_datetime.isoformat(),
                message=message,
                diff=diff_text,
                file_paths=[fd.path for fd in fds],
            )
            embed_text = record.message + "\n" + record.diff
            chunk_items = build_chunks(message.splitlines()[0] if message else "", fds) if chunks is not None else []
            vectors = _embed_many([embed_text] + [text for text, _ in chunk_items])

            collection.upsert(
                ids=[record.sha],
                documents=[embed_text],
                embeddings=[vectors[0]],
                metadatas=[{
                    "author_name": record.author_name,
                    "author_email": record.author_email,
                    "timestamp": record.timestamp,
                    "message": record.message,
                    "file_paths": json.dumps(record.file_paths),
                    "file_status": json.dumps({fd.path: fd.status for fd in fds}),
                    "redactions": redactions,
                }],
            )
            if chunk_items:
                chunks.upsert(
                    ids=[f"{sha}:{i:02d}" for i in range(len(chunk_items))],
                    documents=[text for text, _ in chunk_items],
                    embeddings=vectors[1:],
                    metadatas=[{"sha": sha, "timestamp": record.timestamp, **meta} for _, meta in chunk_items],
                )
            result.ingested += 1
        except Exception as exc:
            error_msg = f"Error ingesting commit {sha}: {exc}"
            logger.error(error_msg)
            result.errors.append(error_msg)

    return result