# backend/rag/engine.py — RAG_Engine

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import chromadb
import openai

from config import CHAT_MODEL, GROQ_BASE_URL, Settings
from ingestion.models import CommitRecord
from rag.citation import extract_citations, validate_citations

logger = logging.getLogger(__name__)

# Keep prompts small: Groq free-tier limits are tokens-per-minute.
MAX_DIFF_CHARS = 2000


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class PersonaFileNotFoundError(FileNotFoundError):
    """Raised when prompts/persona.txt (or the configured path) is absent."""


# ---------------------------------------------------------------------------
# Response model
# ---------------------------------------------------------------------------

@dataclass
class RAGResponse:
    text: str
    cited_shas: list[str] = field(default_factory=list)
    fallback: bool = False


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _load_persona(persona_path: str) -> str:
    """Read the persona prompt from *persona_path*.

    Raises :class:`PersonaFileNotFoundError` if the file does not exist.
    """
    try:
        with open(persona_path, "r", encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        raise PersonaFileNotFoundError(
            f"Persona prompt file not found: {persona_path!r}. "
            "Create the file or set PERSONA_PROMPT_PATH to a valid path."
        )


def _diff_from_document(document: str | None, message: str) -> str:
    """Recover the diff from a stored document (``message + "\n" + diff``)."""
    if not document:
        return ""
    prefix = message + "\n"
    diff = document[len(prefix):] if document.startswith(prefix) else document
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n... (diff truncated)"
    return diff


def _build_prompt(
    question: str,
    commits: list[CommitRecord],
    persona: str,
) -> list[dict]:
    """Build the OpenAI-style chat message list for a RAG request.

    Returns:
        [
            {"role": "system", "content": <persona>},
            {"role": "user",   "content": <formatted commits + question>},
        ]
    """
    commit_blocks: list[str] = []
    for rec in commits:
        block = (
            f"SHA: {rec.sha}\n"
            f"Author: {rec.author_name} <{rec.author_email}>\n"
            f"Date: {rec.timestamp}\n"
            f"Message: {rec.message}\n"
            f"Diff:\n{rec.diff}"
        )
        commit_blocks.append(block)

    commit_context = "\n\n---\n\n".join(commit_blocks) if commit_blocks else "(no commit context)"

    user_content = (
        f"Commit context:\n\n{commit_context}\n\n"
        f"Question: {question}"
    )

    return [
        {"role": "system", "content": persona},
        {"role": "user", "content": user_content},
    ]


# ---------------------------------------------------------------------------
# RAG_Engine
# ---------------------------------------------------------------------------

class RAG_Engine:
    """Retrieval-augmented generation engine backed by ChromaDB and OpenAI."""

    def __init__(self, settings: Settings, collection: chromadb.Collection) -> None:
        self._settings = settings
        self._collection = collection
        self._persona = _load_persona(settings.persona_prompt_path)
        self._client = openai.AsyncOpenAI(
            api_key=settings.groq_api_key,
            base_url=GROQ_BASE_URL,
        )

    def describe_commits(self, shas: list[str]) -> list[dict]:
        """Return display details for each stored commit in *shas*, in order.

        Used for citation badges; unknown SHAs are omitted.
        """
        unique = list(dict.fromkeys(shas))
        if not unique:
            return []
        result = self._collection.get(ids=unique, include=["metadatas"])
        by_id = dict(zip(result.get("ids", []), result.get("metadatas") or []))
        details: list[dict] = []
        for sha in unique:
            if sha not in by_id:
                continue
            meta = by_id[sha] or {}
            message = str(meta.get("message", "")).strip()
            details.append({
                "sha": sha,
                "short_sha": sha[:7],
                "message": message.splitlines()[0][:120] if message else "",
                "author": str(meta.get("author_name", "")),
                "timestamp": str(meta.get("timestamp", "")),
            })
        return details

    async def answer(self, question: str) -> RAGResponse:
        """Answer *question* by retrieving relevant commits and querying the LLM.

        Returns a :class:`RAGResponse` with ``fallback=True`` when ChromaDB is
        empty or the LLM response contains unverifiable citations.
        """
        # ------------------------------------------------------------------
        # Guard: empty collection
        # ------------------------------------------------------------------
        if self._collection.count() == 0:
            return RAGResponse(
                text="The repository has not yet been ingested. "
                     "Please run the ingestion pipeline first.",
                cited_shas=[],
                fallback=True,
            )

        # ------------------------------------------------------------------
        # Query ChromaDB for top-k commits (embedded locally by the collection's
        # DefaultEmbeddingFunction, so no embedding API call is made)
        # ------------------------------------------------------------------
        k = self._settings.top_k
        query_result = self._collection.query(
            query_texts=[question],
            n_results=min(k, self._collection.count()),
        )

        commits: list[CommitRecord] = []
        ids = query_result.get("ids", [[]])[0]
        metadatas = query_result.get("metadatas", [[]])[0]
        documents = (query_result.get("documents") or [[]])[0] or [None] * len(ids)

        for doc_id, meta, document in zip(ids, metadatas, documents):
            # file_paths is stored as a JSON-serialized list in ChromaDB metadata
            raw_paths = meta.get("file_paths", "[]")
            try:
                file_paths: list[str] = json.loads(raw_paths)
            except (json.JSONDecodeError, TypeError):
                file_paths = []

            commits.append(
                CommitRecord(
                    sha=doc_id,
                    author_name=meta.get("author_name", ""),
                    author_email=meta.get("author_email", ""),
                    timestamp=meta.get("timestamp", ""),
                    message=meta.get("message", ""),
                    diff=meta.get("diff") or _diff_from_document(document, meta.get("message", "")),
                    file_paths=file_paths,
                )
            )

        # ------------------------------------------------------------------
        # Build prompt and call LLM
        # ------------------------------------------------------------------
        messages = _build_prompt(question, commits, self._persona)

        chat_response = await self._client.chat.completions.create(
            model=CHAT_MODEL,
            messages=messages,  # type: ignore[arg-type]
        )
        response_text: str = chat_response.choices[0].message.content or ""

        # ------------------------------------------------------------------
        # Validate citations
        # ------------------------------------------------------------------
        cited_shas = extract_citations(response_text)
        validation = validate_citations(cited_shas, self._collection)

        if not validation.valid:
            logger.warning(
                "LLM response contained unverifiable SHAs: %s",
                validation.missing_shas,
            )
            return RAGResponse(
                text="Response contained unverifiable citations; no answer produced",
                cited_shas=[],
                fallback=True,
            )

        return RAGResponse(text=response_text, cited_shas=cited_shas, fallback=False)
