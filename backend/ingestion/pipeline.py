# backend/ingestion/pipeline.py — Ingestion_Pipeline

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


def _extract_diff(commit: git.Commit) -> str:
    """Return unified diff text for the commit.

    Root commits are diffed against the empty tree so the code they introduce is
    indexed too (previously they produced an empty diff).
    """
    try:
        if commit.parents:
            diffs = commit.parents[0].diff(commit, create_patch=True)
        else:
            diffs = commit.diff(git.NULL_TREE, create_patch=True)
        parts: list[str] = []
        for diff_item in diffs:
            try:
                patch = diff_item.diff
                if isinstance(patch, bytes):
                    patch = patch.decode("utf-8", errors="replace")
                parts.append(patch)
            except Exception:
                pass
        return "\n".join(parts)
    except Exception as exc:
        logger.warning("Could not extract diff for commit %s: %s", commit.hexsha, exc)
        return ""


def _get_file_paths(commit: git.Commit) -> list[str]:
    """Return the list of file paths touched by this commit."""
    try:
        return list(commit.stats.files.keys())
    except Exception as exc:
        logger.warning("Could not get file paths for commit %s: %s", commit.hexsha, exc)
        return []


def _embed(text: str) -> list[float]:
    """Embed text locally with ChromaDB's DefaultEmbeddingFunction."""
    return [float(x) for x in get_embedding_function()([text])[0]]


def ingest_repository(repo_path: str, collection: chromadb.Collection) -> IngestResult:
    """
    Ingest all commits reachable from HEAD of the repository at repo_path
    into the given ChromaDB collection.

    Raises ValueError if repo_path is not a valid Git repository.
    Returns an IngestResult with counts of ingested, skipped, and errored commits.
    """
    # An empty path must never fall back to the server's working directory.
    if repo_path is None or not str(repo_path).strip():
        raise ValueError("repo_path is required")

    # Open the repository; raises a descriptive ValueError on an invalid path
    try:
        repo = git.Repo(repo_path, search_parent_directories=False)
    except git.exc.InvalidGitRepositoryError:
        raise ValueError(f"Not a valid Git repository: {repo_path}")
    except git.exc.NoSuchPathError:
        raise ValueError(f"Not a valid Git repository: {repo_path}")

    result = IngestResult()

    # Walk all commits reachable from HEAD
    try:
        commits = list(repo.iter_commits("HEAD"))
    except git.exc.GitCommandError as exc:
        raise ValueError(f"Could not iterate commits in repository: {repo_path}: {exc}")

    for commit in commits:
        sha: str = commit.hexsha  # full 40-char hex SHA

        # Skip already-ingested commits (Requirement 1.5)
        try:
            existing = collection.get(ids=[sha])
            if existing["ids"]:
                result.skipped += 1
                continue
        except Exception as exc:
            logger.warning("ChromaDB get failed for SHA %s: %s", sha, exc)
            # Treat as not-yet-ingested and proceed

        try:
            # Redact credentials before anything is embedded, stored or sent out.
            diff_text, diff_redactions = redact(_extract_diff(commit))
            file_paths = _get_file_paths(commit)
            message, msg_redactions = redact(commit.message.strip() if commit.message else "")
            timestamp = commit.authored_datetime.isoformat()

            record = CommitRecord(
                sha=sha,
                author_name=commit.author.name or "",
                author_email=commit.author.email or "",
                timestamp=timestamp,
                message=message,
                diff=diff_text,
                file_paths=file_paths,
            )

            # Embed message + diff (Requirement 1.3)
            embed_text = record.message + "\n" + record.diff
            embedding = _embed(embed_text)

            # Upsert into ChromaDB with SHA as document id (Requirements 1.3, 1.6)
            collection.upsert(
                ids=[record.sha],
                documents=[embed_text],
                embeddings=[embedding],
                metadatas=[{
                    "author_name": record.author_name,
                    "author_email": record.author_email,
                    "timestamp": record.timestamp,
                    "message": record.message,
                    "file_paths": json.dumps(record.file_paths),
                    "redactions": msg_redactions + diff_redactions,
                }],
            )

            result.ingested += 1

        except Exception as exc:
            error_msg = f"Error ingesting commit {sha}: {exc}"
            logger.error(error_msg)
            result.errors.append(error_msg)

    return result
