# backend/rag/engine.py - RAG_Engine
#
# One engine answers questions for ONE repository: it is constructed with that
# repository's commit (and chunk) collections, so retrieval, citation checks and
# commit lookups cannot reach another repository's commits.

from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass, field

import chromadb
import openai

from config import CHAT_MODEL, GROQ_BASE_URL, Settings
from errors import (CODE_LLM_RATE_LIMITED, CODE_LLM_UNAVAILABLE, LLM_RATE_LIMITED, LLM_UNAVAILABLE,
                    ServiceError, from_llm_error, from_store_error)
from ingestion.models import CommitRecord
from rag.citation import extract_citations, validate_citations  # noqa: F401  (extract kept for callers)
from rag.contract import EVIDENCE_CONTRACT, MAX_CLAIMS, REFUSAL_TEXT, normalize, verify
from rag.fallback_check import warn_if_unlisted
from rag.provider_health import (KIND_NON_TRANSIENT, KIND_QUOTA, KIND_RATE_LIMITED, ProviderHealth, classify,
                                 extract_hint, shared_health)
from rag.retrieval import Retriever, parse_time
from rag.timeline import ORDER_NOTE, build_timeline
from security.injection import neutralize, new_nonce
from security.redaction import redact_text

logger = logging.getLogger(__name__)

# Prompt budgets (characters of diff per commit). Groq free-tier limits are tokens-per-minute.
MAX_DIFF_CHARS = 2000
HISTORY_DIFF_CHARS = 1100
HISTORY_MAX_CLAIMS = 8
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
    # Claims removed by verification: {"text", "reason", "quote"}
    dropped: list[dict] = field(default_factory=list)
    # Chronological entries for cited commits (see rag/timeline.py); never causal links.
    timeline: list[dict] = field(default_factory=list)
    timeline_note: str = ORDER_NOTE
    # What the provided commits do not show.
    unknowns: list[str] = field(default_factory=list)
    # True when the question asked about history, so evidence was expanded and ordered by date.
    history: bool = False
    # Per cited SHA: the (sanitized) excerpt shown to the model, its message and files.
    evidence: dict[str, dict] = field(default_factory=dict)
    # Every commit given to the model, in prompt order (cited or not).
    retrieved_shas: list[str] = field(default_factory=list)
    # Set by the API layer: id of the stored turn (GET /turns/{id}) and the repository answered.
    turn_id: str = ""
    repo_id: str = ""


def _load_persona(persona_path: str) -> str:
    try:
        with open(persona_path, "r", encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        raise PersonaFileNotFoundError(
            f"Persona prompt file not found: {persona_path!r}. "
            "Create the file or set PERSONA_PROMPT_PATH to a valid path."
        )


def _split_document(document: str | None, message: str) -> str:
    if not document:
        return ""
    prefix = message + "\n"
    return document[len(prefix):] if document.startswith(prefix) else document


def _diff_from_document(document: str | None, message: str) -> str:
    """Recover the diff from a stored document (``message + "\n" + diff``), truncated."""
    diff = _split_document(document, message)
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n... (diff truncated)"
    return diff


def _focused_diff(document: str | None, message: str, focus: list[str], budget: int) -> str:
    """Hunks that matched the question first, then the start of the diff, within *budget* chars."""
    diff = _split_document(document, message)
    parts: list[str] = []
    for chunk in focus:
        body = chunk.split("\n", 1)[1].strip() if "\n" in chunk else chunk.strip()  # drop subject line
        if body and body not in parts:
            parts.append(body)
    head_room = budget - sum(len(p) + 1 for p in parts)
    text = "\n".join(parts)
    if head_room > 200 or not parts:
        head = diff[: max(0, head_room if parts else budget)]
        if head and head.strip() not in text:
            text = f"{text}\n...\n{head}" if text else head
    truncated = len(text) > budget or len(diff) > len(text)
    text = text[:budget]
    return text + "\n... (diff truncated)" if truncated else text


def _evidence_body(rec: CommitRecord) -> str:
    files = ", ".join(rec.file_paths) if rec.file_paths else "(not recorded)"
    return (f"SHA: {rec.sha}\nAuthor: {rec.author_name} <{rec.author_email}>\n"
            f"Date: {rec.timestamp}\nFiles: {files}\nMessage: {rec.message}\nDiff:\n{rec.diff}")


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


def _diff_line_content(diff: str) -> str:
    """The diff with +/-/space line markers removed, so quotes spanning code lines can be verified."""
    out = []
    for line in diff.splitlines():
        if line[:1] in "+- " and not line.startswith(("+++", "---")):
            out.append(line[1:])
        else:
            out.append(line)
    return "\n".join(out)


_COMMENT_LEADER = re.compile(r"^\s*(?:#+|//+|--|/\*+|\*+|;+|%+)\s?")


def _diff_views(diff: str) -> str:
    """Readings of the same diff that a faithful quote may follow:
    post-change code (added and context lines), pre-change code (removed and context lines),
    and the post-change text with comment leaders removed."""
    added, removed = [], []
    for line in diff.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
        elif line.startswith(" "):
            added.append(line[1:])
            removed.append(line[1:])
    comment_free = [_COMMENT_LEADER.sub("", line) for line in added]
    return "\n".join(["\n".join(added), "\n".join(removed), "\n".join(comment_free)])


def _verification_text(rec: CommitRecord) -> str:
    """Everything shown to the model for *rec*, plus faithful readings of its diff, normalized.

    Only text shown to the model is used: the views rearrange its lines, never add content."""
    # The interleaved marker-free diff is NOT used: it would let a quote splice old and new lines together.
    return normalize("\n".join([_evidence_body(rec), _diff_views(rec.diff)]))


def _num(settings: object, name: str, default: float) -> float:
    value = getattr(settings, name, None)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _sanitize(text: str) -> tuple[str, int]:
    """Redact credentials, then neutralize instruction-like sentences."""
    return neutralize(redact_text(text))


class RAG_Engine:
    """Retrieval-augmented answers over one repository's commits."""

    def __init__(self, settings: Settings, collection: chromadb.Collection, client=None,
                 chunks: chromadb.Collection | None = None, fallback_client=None,
                 health: ProviderHealth | None = None) -> None:
        self._settings = settings
        # Default is the process-wide instance, so a cooldown holds across requests and engines.
        self._health = health if health is not None else shared_health()
        self._collection = collection
        self._retriever = Retriever(collection, chunks)
        self._persona = _load_persona(settings.persona_prompt_path)

        timeout = _num(settings, "llm_timeout_s", 25.0)
        retries = int(_num(settings, "llm_max_retries", 1))
        missing = list(getattr(settings, "fallback_missing", None) or [])
        key_set = bool(getattr(settings, "llm_fallback_api_key", None))
        self._fallback_enabled = getattr(settings, "fallback_enabled", False) is True
        self._fallback_model: str | None = (
            getattr(settings, "llm_fallback_model", None) if self._fallback_enabled else None)
        if key_set and missing and not self._fallback_enabled:
            # Names only; values are never logged.
            logger.warning("LLM fallback disabled: missing %s", ", ".join(missing))

        # With a fallback, the primary must not retry inside the SDK, so failover happens at once.
        primary_retries = 0 if self._fallback_enabled else retries
        self._client = client or openai.AsyncOpenAI(
            api_key=settings.groq_api_key,
            base_url=GROQ_BASE_URL,
            timeout=timeout,
            max_retries=primary_retries,
        )
        self._fallback_client = None
        if self._fallback_enabled:
            self._fallback_client = fallback_client or openai.AsyncOpenAI(
                api_key=settings.llm_fallback_api_key,
                base_url=settings.llm_fallback_base_url,
                timeout=timeout,
                max_retries=0,
            )
        self.last_retrieval = None
        if self._fallback_enabled and fallback_client is None:
            warn_if_unlisted(settings)  # no-op unless FALLBACK_MODEL_CHECK is set

    @property
    def repo_id(self) -> str | None:
        meta = getattr(self._collection, "metadata", None)
        return meta.get("repo_id") if isinstance(meta, dict) else None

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

    @staticmethod
    async def _call_provider(client, model: str, messages: list[dict]) -> str:
        """One provider call in JSON mode, with the plain-text retry. Raises raw openai errors."""
        try:
            response = await client.chat.completions.create(
                model=model, messages=messages,  # type: ignore[arg-type]
                response_format={"type": "json_object"},
            )
        except openai.BadRequestError as exc:
            # JSON mode unsupported, or the model's JSON failed validation: retry once as plain text.
            if "json" not in str(exc).lower() and "response_format" not in str(exc):
                raise
            response = await client.chat.completions.create(model=model, messages=messages)  # type: ignore[arg-type]
        return response.choices[0].message.content or ""

    @staticmethod
    def _log_call(role: str, model: str | None, started: float | None, reason: str, outcome: str) -> None:
        """One sanitized record per provider call: no key, base URL, prompt or commit text."""
        latency_ms = 0 if started is None else int((time.perf_counter() - started) * 1000)
        logger.info(
            "llm_call provider=%s model=%s latency_ms=%d fallback_reason=%s outcome=%s",
            role, model, latency_ms, reason, outcome,
            extra={"provider": role, "model": model, "latency_ms": latency_ms,
                   "fallback_reason": reason, "outcome": outcome},
        )

    def _unavailable_error(self) -> ServiceError:
        """One ServiceError when no provider can answer; Retry-After is the soonest reset, rounded up."""
        retry = max(1, math.ceil(self._health.soonest_reset()))
        kinds = [self._health.last_kind("primary")]
        if self._fallback_client is not None:
            kinds.append(self._health.last_kind("fallback"))
        if all(k in (KIND_RATE_LIMITED, KIND_QUOTA) for k in kinds):
            return ServiceError(429, LLM_RATE_LIMITED, retry, CODE_LLM_RATE_LIMITED)
        return ServiceError(503, LLM_UNAVAILABLE, retry, CODE_LLM_UNAVAILABLE)

    async def _try_provider(self, role: str, client, model: str, messages: list[dict], reason: str):
        """Call one provider. Returns (text, None) or (None, (exc, kind)); raises on non-transient errors."""
        started = time.perf_counter()
        try:
            text = await self._call_provider(client, model, messages)
        except openai.APIError as exc:
            kind = classify(exc)
            if kind == KIND_NON_TRANSIENT:
                self._log_call(role, model, started, reason, "failed")
                raise from_llm_error(exc) from exc
            self._health.record_failure(role, kind, extract_hint(exc))
            self._log_call(role, model, started, kind, "failed")
            return None, (exc, kind)
        self._health.record_success(role)
        self._log_call(role, model, started, reason, "answered")
        return text, None

    async def _complete(self, messages: list[dict]) -> str:
        fallback_ready = self._fallback_client is not None
        reason = "none"
        primary_error: openai.APIError | None = None

        if self._health.remaining("primary") > 0:
            self._log_call("primary", CHAT_MODEL, None, "cooldown", "skipped_cooldown")
            if not fallback_ready:
                raise self._unavailable_error()
            reason = "cooldown"
        else:
            text, failure = await self._try_provider("primary", self._client, CHAT_MODEL, messages, "none")
            if failure is None:
                return text  # type: ignore[return-value]
            primary_error, reason = failure[0], failure[1]
            if not fallback_ready:
                raise from_llm_error(primary_error) from primary_error

        if self._health.remaining("fallback") > 0:
            self._log_call("fallback", self._fallback_model, None, "cooldown", "skipped_cooldown")
            raise self._unavailable_error()
        text, failure = await self._try_provider(
            "fallback", self._fallback_client, self._fallback_model, messages, reason)  # type: ignore[arg-type]
        if failure is None:
            return text  # type: ignore[return-value]
        raise self._unavailable_error() from failure[0]

    def _records(self, retrieval) -> tuple[list[CommitRecord], int]:
        budget = HISTORY_DIFF_CHARS if retrieval.history else MAX_DIFF_CHARS
        records: list[CommitRecord] = []
        injections = 0
        for sha in retrieval.selected:
            meta = retrieval.meta.get(sha) or {}
            try:
                file_paths: list[str] = json.loads(meta.get("file_paths", "[]"))
            except (json.JSONDecodeError, TypeError):
                file_paths = []
            raw_message = meta.get("message", "")
            message, n_msg = _sanitize(raw_message)
            raw_diff = meta.get("diff") or _focused_diff(retrieval.documents.get(sha), raw_message,
                                                         retrieval.focus.get(sha, []), budget)
            diff, n_diff = _sanitize(raw_diff)
            injections += n_msg + n_diff
            records.append(CommitRecord(
                sha=sha,
                author_name=meta.get("author_name", ""),
                author_email=meta.get("author_email", ""),
                timestamp=meta.get("timestamp", ""),
                message=message,
                diff=diff,
                file_paths=file_paths,
            ))
        return records, injections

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
            retrieval = self._retriever.retrieve(safe_question, self._settings.top_k)
        except Exception as exc:
            raise from_store_error(exc) from exc
        self.last_retrieval = retrieval

        commits, injections = self._records(retrieval)
        if injections:
            logger.warning("Neutralized %d instruction-like passages in retrieved commits", injections)

        messages = _build_prompt(safe_question, commits, self._persona)
        response_text = await self._complete(messages)

        result = verify(
            response_text,
            retrieved=[c.sha for c in commits],
            evidence={c.sha: _verification_text(c) for c in commits},
            messages={c.sha: c.message for c in commits},
            max_claims=HISTORY_MAX_CLAIMS if retrieval.history else MAX_CLAIMS,
            chronology={c.sha: parse_time(c.timestamp) for c in commits},
        )
        # Dropped entries are model output: sanitize them before they leave the engine.
        result.dropped = [{k: (neutralize(redact_text(v))[0] if isinstance(v, str) else v) for k, v in d.items()}
                          for d in result.dropped]
        if result.dropped:
            logger.info("Dropped %d unverifiable claims: %s", len(result.dropped),
                        [(d["reason"], d.get("quote")) for d in result.dropped])

        # Belt and braces: every cited SHA must exist in this repository's collection.
        validation = validate_citations(result.cited_shas, self._collection)
        if not validation.valid:
            logger.warning("Cited SHAs missing from repository store: %s", validation.missing_shas)
            return RAGResponse(text=REFUSAL_TEXT, cited_shas=[], fallback=False, status="unknown",
                               dropped=result.dropped, history=retrieval.history)

        return RAGResponse(
            text=redact_text(result.text),
            cited_shas=result.cited_shas,
            fallback=False,
            status=result.status,
            claims=result.claims,
            dropped=result.dropped,
            timeline=build_timeline(result.claims, {c.sha: retrieval.meta.get(c.sha, {}) for c in commits}),
            unknowns=result.unknowns,
            history=retrieval.history,
            evidence={c.sha: {"excerpt": c.diff, "message": c.message, "files": c.file_paths}
                      for c in commits if c.sha in result.cited_shas},
            retrieved_shas=[c.sha for c in commits],
        )