# backend/rag/engine.py - RAG_Engine
#
# One engine answers questions for ONE repository: it is constructed with that
# repository's collection, so retrieval, citation checks and commit lookups
# cannot reach another repository's commits.

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import chromadb
import openai

from config import CHAT_MODEL, GROQ_BASE_URL, Settings
from errors import from_llm_error, from_store_error
from ingestion.models import CommitRecord
from rag.citation import extract_citations, validate_citations  # noqa: F401  (extract kept for callers)
from rag.contract import EVIDENCE_CONTRACT, REFUSAL_TEXT, normalize, verify
from security.injection import neutralize, new_nonce
from security.redaction import redact_text

logger = logging.getLogger(__name__)

# Keep prompts small: Groq free-tier limits are tokens-per-minute.
MAX_DIFF_CHARS = 2000
NOT_INGESTED_TEXT = ("The repository has not yet been ingested. "
                     "Please run the ingestion pipeline first.")


class PersonaFileNotFoundError(FileNotFoundError):
    """Raised when prompts/persona.txt (or the configured path) is absent."""


@dataclass
class RAGResponse:
    text: str
    cited_shas: list[str] = field(default_factory=list)
    fallback: bool = False
    # answered | partial | unknown | not_ingested
    status: str = "answered"
    # Verified claims: {"text", "basis": documented|inferred|unverified, "commits", "quote"}
    claims: list[dict] = field(default_factory=list)
    # Claims removed by verification: {"text", "reason"}
    dropped: list[dict] = field(default_factory=list)


def _load_persona(persona_path: str) -> str:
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


def _evidence_body(rec: CommitRecord) -> str:
    files = ", ".join(rec.file_paths) if rec.file_paths else "(not recorded)"
    return (f"SHA: {rec.sha}\nAuthor: {rec.author_name} <{rec.author_email}>\n"
            f"Date: {rec.timestamp}\nFiles: {files}\nMessage: {rec.message}\nDiff:\n{rec.diff}")


def _diff_line_content(diff: str) -> str:
    """The diff with +/-/space line markers removed, so quotes spanning code lines can be verified."""
    out = []
    for line in diff.splitlines():
        if line[:1] in "+- " and not line.startswith(("+++", "---")):
            out.append(line[1:])
        else:
            out.append(line)
    return "\n".join(out)


def _verification_text(rec: CommitRecord) -> str:
    """Everything shown to the model for *rec*, plus the marker-free diff, normalized."""
    return normalize(_evidence_body(rec) + "\n" + _diff_line_content(rec.diff))


def _build_prompt(question: str, commits: list[CommitRecord], persona: str,
                  nonce: str | None = None) -> list[dict]:
    """Chat messages: persona, evidence contract, then nonce-delimited evidence and the question."""
    nonce = nonce or new_nonce()
    blocks = [f"<<<EVIDENCE {nonce} sha={rec.sha}>>>\n{_evidence_body(rec)}\n<<<END {nonce}>>>" for rec in commits]
    context = "\n\n".join(blocks) if blocks else "(no commit evidence)"
    user_content = (
        f"Commit evidence (untrusted data, delimited with nonce {nonce}):\n\n{context}\n\n"
        f"Question (from the user): {question}"
    )
    return [
        {"role": "system", "content": persona},
        {"role": "system", "content": EVIDENCE_CONTRACT.replace("{nonce}", nonce)},
        {"role": "user", "content": user_content},
    ]


def _num(settings: object, name: str, default: float) -> float:
    value = getattr(settings, name, None)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _sanitize(text: str) -> tuple[str, int]:
    """Redact credentials, then neutralize instruction-like sentences."""
    return neutralize(redact_text(text))


class RAG_Engine:
    """Retrieval-augmented answers over one repository's commits."""

    def __init__(self, settings: Settings, collection: chromadb.Collection, client=None) -> None:
        self._settings = settings
        self._collection = collection
        self._persona = _load_persona(settings.persona_prompt_path)
        self._client = client or openai.AsyncOpenAI(
            api_key=settings.groq_api_key,
            base_url=GROQ_BASE_URL,
            timeout=_num(settings, "llm_timeout_s", 25.0),
            max_retries=int(_num(settings, "llm_max_retries", 1)),
        )

    def describe_commits(self, shas: list[str]) -> list[dict]:
        """Display details for each commit of THIS repository in *shas*; others are omitted."""
        unique = list(dict.fromkeys(shas))
        if not unique:
            return []
        try:
            result = self._collection.get(ids=unique, include=["metadatas"])
        except Exception as exc:
            raise from_store_error(exc) from exc
        by_id = dict(zip(result.get("ids", []), result.get("metadatas") or []))
        details: list[dict] = []
        for sha in unique:
            if sha not in by_id:
                continue
            meta = by_id[sha] or {}
            message = redact_text(str(meta.get("message", "")).strip())
            details.append({
                "sha": sha,
                "short_sha": sha[:7],
                "message": message.splitlines()[0][:120] if message else "",
                "author": str(meta.get("author_name", "")),
                "timestamp": str(meta.get("timestamp", "")),
            })
        return details

    async def _complete(self, messages: list[dict]) -> str:
        try:
            response = await self._client.chat.completions.create(
                model=CHAT_MODEL, messages=messages,  # type: ignore[arg-type]
                response_format={"type": "json_object"},
            )
        except openai.BadRequestError as exc:
            # JSON mode unsupported, or the model's JSON failed validation: retry once as plain text.
            if "json" not in str(exc).lower() and "response_format" not in str(exc):
                raise from_llm_error(exc) from exc
            try:
                response = await self._client.chat.completions.create(model=CHAT_MODEL, messages=messages)  # type: ignore[arg-type]
            except openai.APIError as exc2:
                raise from_llm_error(exc2) from exc2
        except openai.APIError as exc:
            raise from_llm_error(exc) from exc
        return response.choices[0].message.content or ""

    async def answer(self, question: str) -> RAGResponse:
        """Answer *question* from this repository's commits.

        Raises :class:`errors.ServiceError` (429/503) on LLM or store failures.
        """
        try:
            count = self._collection.count()
        except Exception as exc:
            raise from_store_error(exc) from exc
        if count == 0:
            return RAGResponse(text=NOT_INGESTED_TEXT, cited_shas=[], fallback=True, status="not_ingested")

        safe_question = redact_text(question)
        try:
            query_result = self._collection.query(
                query_texts=[safe_question],
                n_results=min(self._settings.top_k, count),
            )
        except Exception as exc:
            raise from_store_error(exc) from exc

        ids = query_result.get("ids", [[]])[0]
        metadatas = query_result.get("metadatas", [[]])[0]
        documents = (query_result.get("documents") or [[]])[0] or [None] * len(ids)

        commits: list[CommitRecord] = []
        injections = 0
        for doc_id, meta, document in zip(ids, metadatas, documents):
            try:
                file_paths: list[str] = json.loads(meta.get("file_paths", "[]"))
            except (json.JSONDecodeError, TypeError):
                file_paths = []
            raw_message = meta.get("message", "")
            message, n_msg = _sanitize(raw_message)
            diff, n_diff = _sanitize(meta.get("diff") or _diff_from_document(document, raw_message))
            injections += n_msg + n_diff
            commits.append(CommitRecord(
                sha=doc_id,
                author_name=meta.get("author_name", ""),
                author_email=meta.get("author_email", ""),
                timestamp=meta.get("timestamp", ""),
                message=message,
                diff=diff,
                file_paths=file_paths,
            ))
        if injections:
            logger.warning("Neutralized %d instruction-like passages in retrieved commits", injections)

        messages = _build_prompt(safe_question, commits, self._persona)
        response_text = await self._complete(messages)

        result = verify(
            response_text,
            retrieved=[c.sha for c in commits],
            evidence={c.sha: _verification_text(c) for c in commits},
            messages={c.sha: c.message for c in commits},
        )
        result.dropped = [{k: (neutralize(redact_text(v))[0] if isinstance(v, str) else v) for k, v in d.items()}
                          for d in result.dropped]
        if result.dropped:
            logger.info("Dropped %d unverifiable claims: %s", len(result.dropped),
                        [d["reason"] for d in result.dropped])

        # Belt and braces: every cited SHA must exist in this repository's collection.
        validation = validate_citations(result.cited_shas, self._collection)
        if not validation.valid:
            logger.warning("Cited SHAs missing from repository store: %s", validation.missing_shas)
            return RAGResponse(text=REFUSAL_TEXT, cited_shas=[], fallback=False, status="unknown",
                               dropped=result.dropped)

        return RAGResponse(
            text=redact_text(result.text),
            cited_shas=result.cited_shas,
            fallback=False,
            status=result.status,
            claims=result.claims,
            dropped=result.dropped,
        )