# backend/rag/engine.py - RAG_Engine
#
# One engine answers questions for ONE repository: it is constructed with that
# repository's commit (and chunk) collections, so retrieval, citation checks and
# commit lookups cannot reach another repository's commits.

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field

import chromadb
import openai

from config import CHAT_MODEL, GROQ_BASE_URL, Settings
from errors import (CODE_LLM_CONFIG_ERROR, CODE_LLM_RATE_LIMITED, CODE_LLM_UNAVAILABLE, LLM_RATE_LIMITED, LLM_UNAVAILABLE,
                    ServiceError, from_llm_error, from_store_error)
from ingestion.models import CommitRecord
from rag.answer_cache import AnswerCache, shared_cache
from rag.citation import extract_citations, validate_citations  # noqa: F401  (extract kept for callers)
from rag.contract import EVIDENCE_CONTRACT, MAX_CLAIMS, REFUSAL_TEXT, normalize, parse_contract, verify
from rag.fallback_check import warn_if_unlisted
from rag.prompt_budget import (HISTORY_DIFF_CHARS, MAX_DIFF_CHARS, EvidenceChunk, classify_question,  # noqa: F401
                               dedupe_chunks, evidence_budget, has_content)
from rag.providers import ResolvedProvider, resolve_chain
from rag.provider_health import (DECISION_FALLBACK, DECISION_REJECT, DECISION_WAIT, KIND_INVALID_OUTPUT,
                                 KIND_NON_TRANSIENT, disabled_cooldown_seconds,
                                 KIND_QUOTA, KIND_RATE_LIMITED, MAX_PREFLIGHT_WAIT_S, ProviderHealth,
                                 approx_tokens, classify, expected_completion_tokens, failure_hint,
                                 preflight_verdict, shared_health)
from rag.retrieval import Retriever, parse_time
from rag.timeline import ORDER_NOTE, build_timeline
from security.injection import neutralize, new_nonce
from security.redaction import redact_text

logger = logging.getLogger(__name__)

# Prompt budgets (characters of diff per commit) live in rag/prompt_budget.py.
# Groq free-tier limits are tokens-per-minute.
HISTORY_MAX_CLAIMS = 8
REASONING_EFFORTS = ("low", "medium", "high")
NOT_INGESTED_TEXT = ("The repository has not yet been ingested. "
                     "Please run the ingestion pipeline first.")


MIN_ATTEMPT_S = 3.0  # a provider is not started with less than this left of the request deadline


class _NoValidOutput(Exception):
    """Every attempted provider returned output that is not valid structured output."""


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


_TRUNCATED = "\n... (diff truncated)"


def _focused_evidence(document: str | None, message: str, focus: list[str], budget: int,
                      sha: str = "", soft_budget: int | None = None) -> tuple[str, str]:
    """Diff evidence for one commit: ``(shown, original)``.

    Matched hunks come first, then the start of the diff, within *budget* characters. *original* is
    that text exactly; *shown* is the same text with the part of the diff start that repeats a matched
    hunk removed (see ``dedupe_chunks``), so every distinct line is still present. With *soft_budget*
    the diff start is limited to it, but matched hunks are kept up to *budget*."""
    diff = _split_document(document, message)
    parts: list[str] = []
    for chunk in focus:
        body = chunk.split("\n", 1)[1].strip() if "\n" in chunk else chunk.strip()  # drop subject line
        if body and body not in parts:
            parts.append(body)
    parts_len = sum(len(p) + 1 for p in parts)
    if soft_budget is not None:
        budget = min(budget, max(soft_budget, parts_len))
    head_room = budget - parts_len
    text = "\n".join(parts)
    head = ""
    if head_room > 200 or not parts:
        head = diff[: max(0, head_room if parts else budget)]
        if head and head.strip() in text:
            head = ""
    original = (f"{text}\n...\n{head}" if text else head) if head else text
    truncated = len(original) > budget or len(diff) > len(original)

    chunks = [EvidenceChunk(sha, p.split("\n", 1)[0], p) for p in parts]
    if head:
        chunks.append(EvidenceChunk(sha, "", head))
    deduped = dedupe_chunks(chunks)
    shown_parts = [c.text for c in deduped[:len(parts)] if c.text.strip()]
    shown_head = deduped[-1].text if head and has_content(deduped[-1].text) else ""
    shown = "\n".join(shown_parts)
    if shown_head:
        shown = f"{shown}\n...\n{shown_head}" if shown else shown_head

    suffix = _TRUNCATED if truncated else ""
    return shown[:budget] + suffix, original[:budget] + suffix


def _focused_diff(document: str | None, message: str, focus: list[str], budget: int) -> str:
    """The diff evidence before dedupe (kept for callers that want the plain text)."""
    return _focused_evidence(document, message, focus, budget)[1]


def _evidence_body(rec: CommitRecord) -> str:
    """Per-commit evidence text. The SHA is in the marker only and the author email is not sent."""
    files = ", ".join(rec.file_paths) if rec.file_paths else "(not recorded)"
    return (f"Author: {rec.author_name}\nDate: {rec.timestamp}\nFiles: {files}\n"
            f"Message: {rec.message}\nDiff:\n{rec.diff}")


def _build_prompt(question: str, commits: list[CommitRecord], persona: str,
                  nonce: str | None = None) -> list[dict]:
    """Chat messages: persona, evidence contract, then nonce-delimited evidence and the question.

    Each commit starts at a marker carrying the nonce and its SHA; one closing marker with the same
    nonce ends the evidence. Commit text cannot forge either marker without the nonce."""
    nonce = nonce or new_nonce()
    blocks = [f"<<<EVIDENCE {nonce} sha={rec.sha}>>>\n{_evidence_body(rec)}" for rec in commits]
    context = "\n\n".join(blocks) + f"\n<<<END {nonce}>>>" if blocks else "(no commit evidence)"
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
    parts = [f"SHA: {rec.sha}", _evidence_body(rec), _diff_views(rec.diff)]
    if rec.full_diff and rec.full_diff != rec.diff:
        # The same lines as shown, before overlapping evidence was removed: keeps quotes that span the gap valid.
        parts += [rec.full_diff, _diff_views(rec.full_diff)]
    return normalize("\n".join(parts))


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
                 health: ProviderHealth | None = None, sleep=None, clients: dict | None = None,
                 clock=None, answer_cache: AnswerCache | None = None) -> None:
        self._settings = settings
        # Off unless LLM_ANSWER_CACHE is on (an explicit cache argument also enables it, for tests).
        self._cache: AnswerCache | None = answer_cache if answer_cache is not None else (
            shared_cache(settings) if getattr(settings, "answer_cache_enabled", False) is True else None)
        self._sleep = sleep or asyncio.sleep  # injectable so tests do not wait
        self._clock = clock or time.monotonic  # drives the request deadline; injectable for tests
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

        # Chain_Mode: LLM_PROVIDERS names an ordered list. Legacy_Mode keeps the code path above.
        self._chain: list[ResolvedProvider] = []
        self._chain_clients: dict[str, object] = {}
        if isinstance(getattr(settings, "llm_providers", None), str) and settings.llm_providers.strip():
            self._chain = resolve_chain(settings)
            if not self._chain:
                logger.warning("LLM_PROVIDERS has no usable provider; using Legacy_Mode")
            for p in self._chain:
                self._chain_clients[p.id] = (clients or {}).get(p.id) or openai.AsyncOpenAI(
                    api_key=p.api_key, base_url=p.base_url, timeout=p.timeout_s, max_retries=0)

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
    async def _create(client, on_headers, **kwargs):
        """``chat.completions.create``. With *on_headers* and a client that offers ``with_raw_response``
        (the real SDK), the raw response is parsed to the same completion object and its headers are
        passed to *on_headers*. Other clients (test stubs) get the plain call."""
        completions = client.chat.completions
        raw_api = getattr(completions, "with_raw_response", None) if on_headers else None
        create = getattr(raw_api, "create", None)
        if not callable(create) or not inspect.iscoroutinefunction(create):
            return await completions.create(**kwargs)
        raw = await create(**kwargs)
        try:
            on_headers(raw.headers)
        except Exception:  # header tracking is advisory and must never fail the call
            logger.debug("rate-limit header tracking failed", exc_info=True)
        return raw.parse()

    @staticmethod
    async def _call_provider(client, model: str, messages: list[dict], extra: dict | None = None,
                             on_headers=None, json_mode: bool = True) -> str:
        """One provider call in JSON mode, with the plain-text retry. Raises raw openai errors.

        *extra* holds optional request fields (output limit, reasoning effort); it is empty when unset.
        *on_headers* receives the response headers of a successful call, when the client exposes them."""
        extra = extra or {}
        fmt = {"response_format": {"type": "json_object"}} if json_mode else {}
        try:
            response = await RAG_Engine._create(
                client, on_headers, model=model, messages=messages,  # type: ignore[arg-type]
                **fmt, **extra,
            )
        except openai.BadRequestError as exc:
            # JSON mode unsupported, or the model's JSON failed validation: retry once as plain text.
            if "json" not in str(exc).lower() and "response_format" not in str(exc):
                raise
            response = await RAG_Engine._create(  # type: ignore[arg-type]
                client, on_headers, model=model, messages=messages, **extra)
        return response.choices[0].message.content or ""

    def _request_extras(self, role: str) -> dict:
        """Optional request fields from settings. Empty unless a setting is set.

        ``LLM_MAX_OUTPUT_TOKENS`` goes to every provider: ``max_completion_tokens`` for Groq (the
        current field) and ``max_tokens`` for the fallback (the field every OpenAI-compatible endpoint
        accepts). ``LLM_REASONING_EFFORT`` goes to the Groq client only."""
        extra: dict = {}
        limit = getattr(self._settings, "llm_max_output_tokens", None)
        if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0:
            extra["max_completion_tokens" if role == "primary" else "max_tokens"] = limit
        effort = getattr(self._settings, "llm_reasoning_effort", None)
        if role == "primary" and isinstance(effort, str) and effort in REASONING_EFFORTS:
            extra["reasoning_effort"] = effort
        return extra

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
        roles = ["primary"] + (["fallback"] if self._fallback_client is not None else [])
        # Roles still cooling down; a kind left over from an expired cooldown does not count.
        kinds = [self._health.last_failure_kind(r) for r in roles if self._health.remaining(r) > 0]
        if any(k in (KIND_RATE_LIMITED, KIND_QUOTA) for k in kinds):
            return ServiceError(429, LLM_RATE_LIMITED, retry, CODE_LLM_RATE_LIMITED)
        return ServiceError(503, LLM_UNAVAILABLE, retry, CODE_LLM_UNAVAILABLE)

    async def _try_provider(self, role: str, client, model: str, messages: list[dict], reason: str):
        """Call one provider. Returns (text, None) or (None, (exc, kind)); raises on non-transient errors."""
        started = time.perf_counter()
        try:
            extra = self._request_extras(role)
            # Only the primary (Groq) token headers drive the preflight.
            on_headers = (lambda h: self._health.update_quota_from_headers(role, h)) if role == "primary" else None
            text = await self._call_provider(client, model, messages, extra, on_headers=on_headers)
        except openai.APIError as exc:
            kind = classify(exc)
            if kind == KIND_NON_TRANSIENT:
                self._log_call(role, model, started, reason, "failed")
                raise from_llm_error(exc) from exc
            self._health.record_failure(role, kind, failure_hint(exc))
            self._log_call(role, model, started, kind, "failed")
            return None, (exc, kind)
        self._health.record_success(role)
        self._log_call(role, model, started, reason, "answered")
        return text, None

    def _log_preflight(self, decision: str, reason: str) -> None:
        """One sanitized line per preflight decision: no key, URL, prompt or commit text."""
        streak = self._health.failure_streak("fallback")
        logger.info("preflight decision=%s reason=%s fallback_streak=%d", decision, reason, streak,
                    extra={"decision": decision, "reason": reason, "fallback_streak": streak})

    def _preflight(self, messages: list[dict], fallback_ready: bool) -> tuple[str, int, str]:
        """Call-first check of the primary against the refilled token window (see ``preflight_verdict``)."""
        estimate = approx_tokens(messages) + expected_completion_tokens(
            getattr(self._settings, "llm_max_output_tokens", None))
        return preflight_verdict(self._health.refilled_remaining("primary"),
                                 self._health.quota_reset_in("primary"), estimate, fallback_ready)

    # ----- Chain_Mode (Phase 11) -----

    def _chain_extras(self, p: ResolvedProvider, timeout: float) -> dict:
        """Request fields for one attempt, from the provider spec and the optional settings."""
        spec = p.spec
        extra: dict = {"timeout": timeout}
        limit = getattr(self._settings, "llm_max_output_tokens", None)
        limit = limit if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else None
        if spec.send_max_tokens:
            extra["max_tokens"] = max(spec.send_max_tokens, limit or 0)
        elif limit:
            extra["max_completion_tokens" if spec.supports_reasoning_effort else "max_tokens"] = limit
        effort = getattr(self._settings, "llm_reasoning_effort", None)
        if spec.supports_reasoning_effort and isinstance(effort, str) and effort in REASONING_EFFORTS:
            extra["reasoning_effort"] = effort
        return extra

    @staticmethod
    def _quota_key(p: ResolvedProvider) -> str:
        """Token windows are scoped by account and model: groq_120b and groq_20b never share one."""
        return p.quota_scope if p.model in p.quota_scope else f"{p.quota_scope}:{p.model}"

    def _log_attempt(self, p: ResolvedProvider, started: float | None, reason: str, outcome: str,
                     attempt: int) -> None:
        """One sanitized record per attempt: Provider_Id, model, latency, reason, outcome, attempt index.
        No key, base URL (the Cloudflare account id is in it), prompt or commit text."""
        latency_ms = 0 if started is None else int((self._clock() - started) * 1000)
        logger.info(
            "llm_call provider=%s model=%s latency_ms=%d fallback_reason=%s outcome=%s attempt=%d",
            p.id, p.model, latency_ms, reason, outcome, attempt,
            extra={"provider": p.id, "model": p.model, "latency_ms": latency_ms,
                   "fallback_reason": reason, "outcome": outcome, "attempt": attempt},
        )

    def _chain_unavailable(self, failed_kinds: list[str]) -> ServiceError:
        """429 if any provider failed with a rate limit or quota error, else 503; Retry-After is the
        soonest cooldown end across the chain, rounded up."""
        ids = [p.id for p in self._chain]
        retry = max(1, math.ceil(self._health.soonest_retry_after(ids)))
        kinds = list(failed_kinds) + [self._health.last_failure_kind(i) for i in ids if self._health.remaining(i) > 0]
        if any(k in (KIND_RATE_LIMITED, KIND_QUOTA) for k in kinds):
            return ServiceError(429, LLM_RATE_LIMITED, retry, CODE_LLM_RATE_LIMITED)
        return ServiceError(503, LLM_UNAVAILABLE, retry, CODE_LLM_UNAVAILABLE)

    async def _complete_chain(self, messages: list[dict]) -> str:
        """Try providers in order, one at a time, until one returns valid structured output.

        Skips providers in cooldown or whose token window would not fit the request (when a later
        provider is ready). At most ``llm_max_provider_attempts`` calls, all inside the request deadline.
        Raises ServiceError when none can answer, or ``_NoValidOutput`` when providers answered but none
        produced valid structured output (the caller returns the refusal)."""
        settings = self._settings
        cap = getattr(settings, "llm_max_provider_attempts", None)
        cap = cap if isinstance(cap, int) and not isinstance(cap, bool) and cap >= 1 else len(self._chain)
        begin = self._clock()
        end = begin + _num(settings, "llm_request_deadline_s", 45.0)
        attempts, invalid, reason = 0, 0, "none"
        failed_kinds: list[str] = []
        non_transient: list[openai.APIError] = []
        trail: list[str] = []

        def summary(outcome: str) -> None:
            logger.info("llm_chain outcome=%s attempts=%d elapsed_ms=%d providers=%s", outcome, attempts,
                        int((self._clock() - begin) * 1000), ",".join(trail) or "-",
                        extra={"outcome": outcome, "attempts": attempts})

        for idx, p in enumerate(self._chain):
            if attempts >= cap:
                break
            if self._health.remaining(p.id) > 0:
                self._log_attempt(p, None, "cooldown", "skipped_cooldown", attempts)
                continue
            if end - self._clock() < MIN_ATTEMPT_S:
                self._log_attempt(p, None, "deadline", "skipped_deadline", attempts)
                break

            # Preflight against this provider's own window (Groq headers). No window means call first.
            qkey = self._quota_key(p)
            later_ready = attempts + 1 < cap and any(
                self._health.remaining(q.id) == 0 and self._health.is_ready(q.id) for q in self._chain[idx + 1:])
            estimate = approx_tokens(messages) + expected_completion_tokens(
                getattr(settings, "llm_max_output_tokens", None))
            decision, retry, why = preflight_verdict(
                self._health.refilled_remaining(qkey), self._health.quota_reset_in(qkey), estimate, later_ready)
            logger.info("preflight decision=%s reason=%s provider=%s", decision, why, p.id,
                        extra={"decision": decision, "reason": why, "provider": p.id})
            if decision == DECISION_FALLBACK:
                self._log_attempt(p, None, "quota_preflight", "skipped_quota", attempts)
                reason = "quota_preflight"
                continue
            if decision == DECISION_WAIT:
                wait = min(float(retry), MAX_PREFLIGHT_WAIT_S)
                if end - self._clock() - wait >= MIN_ATTEMPT_S:  # the wait counts against the deadline
                    waited_from = self._clock()
                    await self._sleep(wait)
                    self._health.clear_quota(qkey)
                    self._log_attempt(p, waited_from, "quota_preflight", "waited", attempts)

            attempts += 1
            trail.append(p.id)
            started = self._clock()
            timeout = max(0.1, min(p.timeout_s, end - started))
            client = self._chain_clients[p.id]
            try:
                text = await self._call_provider(
                    client, p.model, messages, self._chain_extras(p, timeout),
                    on_headers=lambda h, k=qkey: self._health.update_quota_from_headers(k, h),
                    json_mode=p.spec.json_mode)
            except openai.APIError as exc:
                kind = classify(exc)
                if kind == KIND_NON_TRANSIENT:
                    # Auth, config, billing or parameter error: disable this provider for a long,
                    # bounded time and go on to the next one.
                    status = getattr(exc, "status_code", None)
                    seconds = self._health.record_disabled(p.id, disabled_cooldown_seconds(status))
                    code = CODE_LLM_CONFIG_ERROR if status in (404, 422) else CODE_LLM_UNAVAILABLE
                    logger.error("llm_provider_disabled provider=%s status=%s code=%s cooldown_s=%d",
                                 p.id, status, code, int(seconds),
                                 extra={"provider": p.id, "status": status, "code": code,
                                        "cooldown_s": int(seconds)})
                    non_transient.append(exc)
                    self._log_attempt(p, started, "non_transient", "failed", attempts)
                    reason = "non_transient"
                    continue
                self._health.record_failure(p.id, kind, failure_hint(exc))
                failed_kinds.append(kind)
                self._log_attempt(p, started, kind, "failed", attempts)
                reason = kind
                continue
            if parse_contract(text) is None:
                self._health.record_invalid_output(p.id)
                invalid += 1
                self._log_attempt(p, started, "invalid_output", "invalid_output", attempts)
                reason = KIND_INVALID_OUTPUT
                continue
            self._health.record_success(p.id)
            self._log_attempt(p, started, reason, "answered", attempts)
            summary("answered")
            return text

        if invalid:
            summary("invalid_output")
            raise _NoValidOutput()
        cooling = any(self._health.remaining(q.id) > 0 and self._health.last_kind(q.id) != KIND_NON_TRANSIENT
                      for q in self._chain)
        if non_transient and not failed_kinds and not cooling:
            # Every attempted provider failed with a non-transient error: legacy mapping.
            summary("failed")
            raise from_llm_error(non_transient[-1]) from non_transient[-1]
        summary("unavailable")
        raise self._chain_unavailable(failed_kinds)

    async def _complete(self, messages: list[dict]) -> str:
        if self._chain:
            return await self._complete_chain(messages)
        fallback_configured = self._fallback_client is not None
        reason = "none"
        primary_error: openai.APIError | None = None

        if self._health.remaining("primary") > 0:
            self._log_call("primary", CHAT_MODEL, None, "cooldown", "skipped_cooldown")
            self._log_preflight(DECISION_FALLBACK if fallback_configured else DECISION_REJECT, "primary_cooldown")
            if not fallback_configured:
                raise self._unavailable_error()
            reason = "cooldown"
        else:
            # Reroute only to a healthy fallback: configured, not cooling down, no failure streak.
            fallback_ready = fallback_configured and self._health.is_ready("fallback")
            decision, retry, why = self._preflight(messages, fallback_ready)
            self._log_preflight(decision, why)
            if decision == DECISION_FALLBACK:
                self._log_call("primary", CHAT_MODEL, None, "quota_preflight", "skipped_quota")
                reason = "quota_preflight"
            else:
                if decision == DECISION_WAIT:
                    # At most once per request, at most MAX_PREFLIGHT_WAIT_S; the window has then reset.
                    started = time.perf_counter()
                    await self._sleep(min(float(retry), MAX_PREFLIGHT_WAIT_S))
                    self._health.clear_quota("primary")
                    self._log_call("primary", CHAT_MODEL, started, "quota_preflight", "waited")
                text, failure = await self._try_provider("primary", self._client, CHAT_MODEL, messages, "none")
                if failure is None:
                    return text  # type: ignore[return-value]
                primary_error, reason = failure[0], failure[1]
                if not fallback_configured:
                    raise from_llm_error(primary_error) from primary_error

        if self._health.remaining("fallback") > 0:
            self._log_call("fallback", self._fallback_model, None, "cooldown", "skipped_cooldown")
            raise self._unavailable_error()
        text, failure = await self._try_provider(
            "fallback", self._fallback_client, self._fallback_model, messages, reason)  # type: ignore[arg-type]
        if failure is None:
            return text  # type: ignore[return-value]
        raise self._unavailable_error() from failure[0]
    def _records(self, retrieval, question: str = "") -> tuple[list[CommitRecord], int]:
        budget = evidence_budget(classify_question(question, retrieval), retrieval.history)
        records: list[CommitRecord] = []
        injections = 0
        for rank, sha in enumerate(retrieval.selected[:budget.max_commits]):
            meta = retrieval.meta.get(sha) or {}
            try:
                file_paths: list[str] = json.loads(meta.get("file_paths", "[]"))
            except (json.JSONDecodeError, TypeError):
                file_paths = []
            raw_message = meta.get("message", "")
            message, n_msg = _sanitize(raw_message)
            if meta.get("diff"):
                shown_diff = original_diff = meta["diff"]
            else:
                shown_diff, original_diff = _focused_evidence(
                    retrieval.documents.get(sha), raw_message, retrieval.focus.get(sha, []),
                    budget.diff_chars, sha=sha,
                    soft_budget=budget.diff_chars_for(rank) if rank >= budget.full_ranks else None)
            diff, _ = _sanitize(shown_diff)
            full_diff, n_diff = _sanitize(original_diff)
            injections += n_msg + n_diff
            records.append(CommitRecord(
                sha=sha,
                author_name=meta.get("author_name", ""),
                author_email=meta.get("author_email", ""),
                timestamp=meta.get("timestamp", ""),
                message=message,
                diff=diff,
                file_paths=file_paths,
                full_diff="" if full_diff == diff else full_diff,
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

        commits, injections = self._records(retrieval, safe_question)
        if injections:
            logger.warning("Neutralized %d instruction-like passages in retrieved commits", injections)

        # Cache lookup AFTER retrieval, so the retrieval-context hash is part of the key.
        cache_key = None
        repo_id = self.repo_id
        if self._cache is not None and isinstance(repo_id, str) and repo_id:
            cache_key = self._cache.key(repo_id, count, safe_question, [c.sha for c in commits])
            hit = self._cache.get(cache_key)
            if hit is not None:
                logger.info("llm_cache hit repo=%s entries=%d", repo_id, len(self._cache),
                            extra={"cache_hit": True, "repo_id": repo_id})
                return hit
            logger.info("llm_cache miss repo=%s", repo_id, extra={"cache_hit": False, "repo_id": repo_id})

        messages = _build_prompt(safe_question, commits, self._persona)
        try:
            response_text = await self._complete(messages)
        except _NoValidOutput:
            # Providers answered but none produced valid structured output: refuse, show nothing unverified.
            return RAGResponse(text=REFUSAL_TEXT, cited_shas=[], fallback=False, status="unknown",
                               history=retrieval.history)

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

        response = RAGResponse(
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
        if cache_key is not None and self._cache is not None:
            self._cache.put(cache_key, repo_id, response)  # stores only fully verified answers
        return response