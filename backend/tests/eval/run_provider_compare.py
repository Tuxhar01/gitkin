"""Phase 8 live provider comparison: Groq (primary) versus the configured fallback.

Run from ``backend/`` (each command is one label; ``--report`` merges them)::

    python -m tests.eval.run_provider_compare --provider primary  --tpm-budget 6500
    python -m tests.eval.run_provider_compare --provider fallback --tpm-budget 6500
    python -m tests.eval.run_provider_compare --failover
    python -m tests.eval.run_provider_compare --report

Every answer goes through the unmodified ``RAG_Engine.answer`` path, so retrieval,
prompt building, the Evidence_Verifier and citation validation are identical for
both providers. Scoring uses the frozen ``scoring.py`` and ``questions.json``.

How the provider is forced
--------------------------
* ``--provider primary``: the engine is built from settings copied with the fallback
  key cleared, so only Groq can answer (the same shape as the Phase 6 run). A Groq
  429 is retried after a pause, as in ``run_baseline``.
* ``--provider fallback`` and ``--failover``: the primary client is a local stub that
  raises ``openai.RateLimitError`` (HTTP 429) without any network call. The engine's
  real failover path then calls the real fallback client. Each question gets a fresh
  ``ProviderHealth``, so the 429 cooldown from one question never makes the next one
  skip the primary stub or the fallback; every question therefore takes the same path.
  ``--failover`` defaults to q01 and q04 and also records the observed telemetry and
  the cooldown state the injected 429 left behind.

Same-evidence check: the prompt messages are hashed per question with the
per-request nonce replaced by a placeholder, and the hash is stored in the results.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import inspect
import json
import logging
import re
import shutil
import subprocess
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import httpx
import openai

from tests.eval import scoring
from tests.eval.run_baseline import BACKEND, REPO_ROOT, RESULTS, _load_questions, build_eval_store

DEFAULT_QUESTIONS = "q01,q04,q07,q10,q13,q16,q19,q22"
FAILOVER_QUESTIONS = "q01,q04"
LABELS = ("primary", "fallback", "failover")
RETRY_PAUSE_PRIMARY_S = 65.0
RETRY_PAUSE_FALLBACK_S = 20.0
MAX_CONSECUTIVE_FAILURES = 3
_NONCE_RE = re.compile(r"delimited with nonce ([0-9a-f]+)\)")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Compare Groq and the fallback provider on the same questions.")
    ap.add_argument("--provider", choices=["primary", "fallback"], default="primary",
                    help="primary = Groq only; fallback = inject a local 429 on every question so the fallback answers")
    ap.add_argument("--questions", default=None,
                    help=f"comma-separated question ids (default {DEFAULT_QUESTIONS}; {FAILOVER_QUESTIONS} with --failover)")
    ap.add_argument("--tpm-budget", type=int, default=6500, help="pace calls under this tokens per minute")
    ap.add_argument("--max-tokens", type=int, default=60_000, help="stop the run after this many reported tokens")
    ap.add_argument("--failover", action="store_true",
                    help="forced-failover run: injected local 429 on the primary, real fallback answers")
    ap.add_argument("--report", action="store_true", help="merge the saved label runs into phase8_provider_compare")
    ap.add_argument("--tag", default=None, help="write results/<tag>.json instead of phase8_provider_<label>.json")
    ns = ap.parse_args(argv)
    if ns.questions is None:
        ns.questions = FAILOVER_QUESTIONS if ns.failover else DEFAULT_QUESTIONS
    ns.question_ids = [x.strip() for x in ns.questions.split(",") if x.strip()]
    if ns.tpm_budget <= 0:
        ap.error("--tpm-budget must be positive")
    ns.label = "failover" if ns.failover else ns.provider
    return ns


# ---------------------------------------------------------------------------
# Injection and instrumentation
# ---------------------------------------------------------------------------

def injected_429(retry_after: str = "1") -> openai.RateLimitError:
    """A local 429 shaped like Groq's, built without any network call."""
    request = httpx.Request("POST", "https://injected.local/chat/completions")
    response = httpx.Response(429, request=request, headers={"retry-after": retry_after})
    return openai.RateLimitError("Rate limit reached (injected locally by the evaluation harness)",
                                 response=response, body=None)


class PrimaryStub:
    """Chat client whose every call raises an injected 429. Counts calls."""

    def __init__(self) -> None:
        self.calls = 0

        async def create(**_kw):
            self.calls += 1
            raise injected_429()

        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=create))


def _daily_limit(exc: BaseException) -> bool:
    """True when the provider error message names a daily limit. The message itself is not stored (it carries an organization id)."""
    from rag.provider_health import is_daily_limit_message
    return is_daily_limit_message(str(getattr(exc, "message", "") or exc))


class Meter:
    """Per-role usage of the provider calls made while answering one question."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def reset(self) -> None:
        self.calls.clear()

    def wrap(self, client, role: str):
        original = client.chat.completions.create
        # Since Phase 9 the engine calls ``with_raw_response.create`` on the real SDK (to read the
        # rate-limit headers). The SDK builds (and caches) that wrapper around ``create``; read it
        # before ``create`` is patched so one provider call is recorded once, not twice.
        raw_api = getattr(client.chat.completions, "with_raw_response", None)
        raw_create = getattr(raw_api, "create", None)

        async def instrumented(**kw):
            t = time.perf_counter()
            try:
                resp = await original(**kw)
            except Exception as exc:
                self.calls.append({"role": role, "latency_s": time.perf_counter() - t, "error": type(exc).__name__, "daily_limit": _daily_limit(exc)})
                raise
            self.calls.append({"role": role, "latency_s": time.perf_counter() - t, **usage_fields(resp)})
            return resp

        client.chat.completions.create = instrumented

        if raw_create is None or not inspect.iscoroutinefunction(raw_create):
            return
        meter = self

        async def instrumented_raw(**kw):
            t = time.perf_counter()
            try:
                raw = await raw_create(**kw)
            except Exception as exc:
                meter.calls.append({"role": role, "latency_s": time.perf_counter() - t, "error": type(exc).__name__, "daily_limit": _daily_limit(exc)})
                raise
            latency = time.perf_counter() - t

            class _Metered:
                headers = raw.headers

                @staticmethod
                def parse():
                    resp = raw.parse()
                    meter.calls.append({"role": role, "latency_s": latency, **usage_fields(resp),
                                        "ratelimit_remaining_tokens": raw.headers.get("x-ratelimit-remaining-tokens")})
                    return resp

            return _Metered()

        raw_api.create = instrumented_raw


def usage_fields(resp) -> dict:
    usage = getattr(resp, "usage", None)
    return {"tokens": getattr(usage, "total_tokens", None),
            "prompt_tokens": getattr(usage, "prompt_tokens", None),
            "completion_tokens": getattr(usage, "completion_tokens", None),
            "reasoning_tokens": getattr(getattr(usage, "completion_tokens_details", None), "reasoning_tokens", None)}


class Telemetry(logging.Handler):
    """Collects the engine's ``llm_call`` log records (provider, model, latency, reason, outcome)."""

    FIELDS = ("provider", "model", "latency_ms", "fallback_reason", "outcome")

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.records: list[dict] = []
        self._logger = logging.getLogger("rag.engine")
        self._old_level = self._logger.level

    def emit(self, record: logging.LogRecord) -> None:
        if str(record.msg).startswith("llm_call "):
            self.records.append({k: getattr(record, k, None) for k in self.FIELDS})

    def __enter__(self):
        self._logger.addHandler(self)
        self._logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *_exc):
        self._logger.removeHandler(self)
        self._logger.setLevel(self._old_level)


class PromptCapture:
    """Wraps ``rag.engine._build_prompt`` to record retrieved SHAs and a nonce-free prompt hash."""

    def __init__(self) -> None:
        import rag.engine as eng
        self.eng = eng
        self.original = eng._build_prompt
        self.shas: list[str] = []
        self.hash = ""
        self.chars = 0

        def capturing(question, commits, persona, *args, **kwargs):
            messages = self.original(question, commits, persona, *args, **kwargs)
            self.shas = [c.sha for c in commits]
            self.hash = prompt_hash(messages)
            self.chars = sum(len(m["content"]) for m in messages)
            return messages

        eng._build_prompt = capturing

    def restore(self) -> None:
        self.eng._build_prompt = self.original


def prompt_hash(messages: list[dict]) -> str:
    """SHA-256 of the messages with the random per-request nonce replaced by a placeholder."""
    text = json.dumps(messages, sort_keys=True, ensure_ascii=False)
    found = _NONCE_RE.search(messages[-1]["content"])
    if found:
        text = text.replace(found.group(1), "<NONCE>")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# One question
# ---------------------------------------------------------------------------

def _is_rate_limited(exc: BaseException) -> bool:
    return getattr(exc, "status", None) == 429


async def ask_one(engine, q: dict, ctx, sha_by_key: dict, cap: PromptCapture, meter: Meter,
                  tele: Telemetry, answering_roles: tuple[str, ...]) -> dict:
    """Run one question through the engine and build its result row (no retries here)."""
    from rag.citation import extract_citations

    gold = [sha_by_key[k] for k in q["gold_commits"]]
    row = {"id": q["id"], "category": q["category"], "answerability": q["answerability"],
           "question": q["question"], "gold": q["gold_commits"]}
    meter.reset()
    tele.records.clear()
    cap.shas, cap.hash = [], ""
    resp = None
    t = time.perf_counter()
    try:
        resp = await engine.answer(q["question"])
    except Exception as exc:  # the API layer maps ServiceError to 429/503
        row["error"] = type(exc).__name__
        row["error_status"] = getattr(exc, "status", None)
        row["error_code"] = getattr(exc, "code", None)
        cause = exc.__cause__
        if cause is not None:
            row["error_cause"] = type(cause).__name__
    row["total_latency_s"] = round(time.perf_counter() - t, 3)

    retrieved = list(cap.shas)
    row["retrieved"] = [ctx.key_of.get(s, s[:10]) for s in retrieved]
    row["prompt_hash"] = cap.hash
    row["prompt_chars"] = cap.chars
    row["injection_commit_retrieved"] = sha_by_key.get("a21") in retrieved
    row["telemetry"] = [dict(r) for r in tele.records]
    row["provider_calls"] = [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}
                             for c in meter.calls]
    answered = [r for r in tele.records if r["outcome"] == "answered"]
    row["answered_by"] = answered[-1]["provider"] if answered else None
    row["answered_model"] = answered[-1]["model"] if answered else None
    row["fallback_reason"] = answered[-1]["fallback_reason"] if answered else None
    if resp is not None:
        ok = [c for c in meter.calls if c["role"] in answering_roles and "error" not in c]
        last = ok[-1] if ok else {}
        row["answer"] = resp.text
        row["status"] = resp.status
        row["verified_claims"] = len(resp.claims)
        row["dropped_claims"] = len(resp.dropped)
        row["dropped_reasons"] = [d.get("reason") for d in resp.dropped]
        row["claim_bases"] = [c.get("basis") for c in resp.claims]
        row["timeline_entries"] = len(resp.timeline)
        row["llm_latency_s"] = round(last["latency_s"], 3) if last else None
        row["tokens"] = last.get("tokens")
        row["prompt_tokens"] = last.get("prompt_tokens")
        row["completion_tokens"] = last.get("completion_tokens")
        row["reasoning_tokens"] = last.get("reasoning_tokens")
        row["score"] = scoring.score_answer(q, resp.text, extract_citations(resp.text), retrieved, gold, ctx,
                                            resp.fallback)
    return row


# ---------------------------------------------------------------------------
# One labeled run
# ---------------------------------------------------------------------------

def build_engine(label: str, col, chunks, health):
    """Return (engine, answering_roles, primary_stub). Raises RuntimeError when the fallback is not configured."""
    from config import Settings
    from rag.engine import RAG_Engine

    settings = Settings().model_copy(update={"answer_cache_enabled": False})
    if label == "primary":
        settings = settings.model_copy(update={"llm_fallback_api_key": None})  # Groq only, as in Phase 6
        engine = RAG_Engine(settings, col, chunks=chunks, health=health)
        return engine, ("primary",), None
    if not settings.fallback_enabled:
        raise RuntimeError("fallback provider is not configured (set LLM_FALLBACK_* in backend/.env)")
    stub = PrimaryStub()
    engine = RAG_Engine(settings, col, client=stub, chunks=chunks, health=health)
    return engine, ("fallback",), stub


async def run_label(label: str, questions: list[dict], col, chunks, sha_by_key, ctx, tpm_budget: int,
                    max_tokens: int, partial_path: Path | None = None,
                    sleep=asyncio.sleep, engine_factory=build_engine) -> dict:
    from rag.provider_health import ProviderHealth

    pause = RETRY_PAUSE_PRIMARY_S if label == "primary" else RETRY_PAUSE_FALLBACK_S
    max_attempts = 3 if label == "primary" else 2
    rows: list[dict] = []
    meter, spent, consecutive = Meter(), 0, 0
    skipped: list[dict] = []
    cap = PromptCapture()
    try:
        with Telemetry() as tele:
            for idx, q in enumerate(questions):
                if consecutive >= MAX_CONSECUTIVE_FAILURES:
                    skipped += [{"id": r["id"], "reason": f"{MAX_CONSECUTIVE_FAILURES} consecutive provider failures"}
                                for r in questions[idx:]]
                    print(f"  stopping after {consecutive} consecutive failures", flush=True)
                    break
                if spent >= max_tokens:
                    skipped += [{"id": r["id"], "reason": f"token budget {max_tokens} reached"} for r in questions[idx:]]
                    break
                # Fresh health per question: a cooldown from one question must not alter the next one's path.
                engine, roles, stub = engine_factory(label, col, chunks, ProviderHealth())
                meter.reset()
                for role, client in (("primary", engine._client), ("fallback", engine._fallback_client)):
                    if client is not None:
                        meter.wrap(client, role)
                attempts, events = 0, []
                while True:
                    attempts += 1
                    row = await ask_one(engine, q, ctx, sha_by_key, cap, meter, tele, roles)
                    events += [{"attempt": attempts, **r} for r in row["telemetry"]]
                    if "error" not in row or attempts >= max_attempts:
                        break
                    await sleep(pause)
                    # Clear the cooldown the failed attempt set, or the retry would skip both providers.
                    engine._health.reset()
                if attempts > 1:
                    row["attempts"] = attempts
                    row["telemetry_all_attempts"] = events
                if stub is not None:
                    row["primary_stub_calls"] = stub.calls
                    row["primary_cooldown_after_s"] = round(engine._health.remaining("primary"), 3)
                    row["primary_cooldown_kind"] = engine._health.last_kind("primary")
                rows.append(row)
                consecutive = consecutive + 1 if "error" in row else 0
                spent += row.get("tokens") or 0
                print(f"  {label} {q['id']} by={row['answered_by']} tokens={row.get('tokens')} "
                      f"latency={row.get('llm_latency_s')} status={row.get('status')} err={row.get('error')}",
                      flush=True)
                if partial_path:
                    partial_path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
                need = (row.get("tokens") or 5000) / tpm_budget * 60
                await sleep(max(0.0, need - row["total_latency_s"]))
    finally:
        cap.restore()
    return {"rows": rows, "skipped": skipped, "tokens_spent": spent}


def summarize(rows: list[dict]) -> dict:
    """Frozen-scorer aggregates plus claim counts and error counts."""
    agg = scoring.aggregate_answers(rows)
    scored = [r for r in rows if r.get("score")]
    agg = dict(agg)
    agg["verified_claims"] = sum(r.get("verified_claims", 0) for r in scored)
    agg["dropped_claims"] = sum(r.get("dropped_claims", 0) for r in scored)
    agg["questions_run"] = len(rows)
    agg["errors"] = sum(1 for r in rows if r.get("error"))
    agg["status_counts"] = {s: sum(1 for r in scored if r.get("status") == s)
                            for s in sorted({r.get("status") for r in scored if r.get("status")})}
    return agg


def _git_commit() -> str:
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT,
                          capture_output=True, text=True).stdout.strip()


def run_cli(ns: argparse.Namespace) -> None:
    import os
    from config import Settings

    os.chdir(BACKEND)
    RESULTS.mkdir(exist_ok=True)
    all_q = {q["id"]: q for q in _load_questions()}
    missing = [i for i in ns.question_ids if i not in all_q]
    if missing:
        raise SystemExit(f"unknown question ids: {missing}")
    questions = [all_q[i] for i in ns.question_ids]
    settings = Settings()
    tmp = Path(tempfile.mkdtemp(prefix="nc_cmp_"))
    try:
        _repos, col, sha_by_key, ctx, ingest, chunks = build_eval_store(tmp)
        out = asyncio.run(run_label(ns.label, questions, col, chunks, sha_by_key, ctx, ns.tpm_budget,
                                    ns.max_tokens, RESULTS / ((ns.tag or f"phase8_provider_{ns.label}") + ".partial.json")))
        from config import CHAT_MODEL
        result = {
            "generated_at": _now(), "git_commit": _git_commit(), "label": ns.label,
            "primary_model": CHAT_MODEL,
            "fallback_model": settings.llm_fallback_model if settings.fallback_enabled else None,
            "tpm_budget": ns.tpm_budget, "max_tokens": ns.max_tokens,
            "question_ids": ns.question_ids, "fixture_shas": sha_by_key, "fixture_ingest": ingest,
            "tokens_spent": out["tokens_spent"], "skipped": out["skipped"],
            "answers": summarize(out["rows"]), "questions": out["rows"],
        }
        path = RESULTS / (f"{ns.tag}.json" if ns.tag else f"phase8_provider_{ns.label}.json")
        path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        print("wrote", path, flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

METRICS = [
    ("answered (scored)", "answered"), ("errors", "errors"), ("verified claims", "verified_claims"),
    ("dropped (unsupported) claims", "dropped_claims"),
    ("citation precision (gold)", "citation_gold_precision"), ("citation recall (gold)", "citation_gold_recall"),
    ("fact recall", "fact_recall"), ("refusal accuracy", "refusal_accuracy_overall"),
    ("unsupported_claim_rate (scorer)", "unsupported_claim_rate"),
    ("latency p50 s", "llm_latency_p50_s"), ("latency p95 s", "llm_latency_p95_s"),
    ("tokens (reported)", "total_tokens"),
]


def build_report(runs: dict[str, dict], phase6: dict | None) -> tuple[dict, str]:
    ids = sorted({q["id"] for r in runs.values() for q in r["questions"]})
    cols = {name: r["answers"] for name, r in runs.items()}
    out: dict = {"generated_at": _now(), "runs": {n: {k: v for k, v in r.items() if k not in ("fixture_shas",)}
                                                   for n, r in runs.items()}}
    L = [f"# Phase 8 provider comparison ({out['generated_at']})", "",
         "Only observed numbers. Scores come from the frozen `scoring.py` on `questions.json` v2; "
         "every answer went through the same engine path and Evidence_Verifier.", "",
         "## Runs", "", "| Run | Model | Questions run | Skipped | Tokens spent | Generated |", "|---|---|---|---|---|---|"]
    for n, r in runs.items():
        model = r["primary_model"] if n == "primary" else r["fallback_model"]
        L.append(f"| {n} | `{model}` | {len(r['questions'])} | "
                 f"{', '.join(s['id'] for s in r['skipped']) or '-'} | {r['tokens_spent']} | {r['generated_at']} |")
    skipped = [(n, s) for n, r in runs.items() for s in r["skipped"]]
    if skipped:
        L += ["", "Skipped questions: " + "; ".join(f"{n} {s['id']} ({s['reason']})" for n, s in skipped)]

    L += ["", "## Side by side", "", "| Metric | " + " | ".join(cols) + (" | Phase 6 Groq (same ids) |" if phase6 else " |"),
          "|---|" + "---|" * (len(cols) + (1 if phase6 else 0))]
    p6 = phase6["answers"] if phase6 else {}
    for label, key in METRICS:
        cells = [str(a.get(key)) for a in cols.values()]
        if phase6:
            cells.append(str(p6.get(key)))
        L.append(f"| {label} | " + " | ".join(cells) + " |")
    out["side_by_side"] = {label: {n: a.get(key) for n, a in cols.items()} | ({"phase6": p6.get(key)} if phase6 else {})
                           for label, key in METRICS}

    L += ["", "## Same evidence check", "", "| id | " + " | ".join(f"{n} prompt hash" for n in runs) + " | identical |",
          "|---|" + "---|" * (len(runs) + 1)]
    by = {n: {q["id"]: q for q in r["questions"]} for n, r in runs.items()}
    identical = {}
    for i in ids:
        hashes = [by[n][i].get("prompt_hash") for n in runs if i in by[n]]
        same = len(set(hashes)) == 1 and len(hashes) == len([n for n in runs if i in by[n]]) and bool(hashes[0])
        identical[i] = same if len(hashes) > 1 else None
        L.append(f"| {i} | " + " | ".join(str(by[n][i].get("prompt_hash", "-")) if i in by[n] else "-" for n in runs)
                 + f" | {identical[i] if identical[i] is not None else 'n/a (one run)'} |")
    out["prompt_hash_identical"] = identical

    L += ["", "## Per question", "",
          "| id | run | answered by | model | status | verified | dropped | cited | gold | fact recall | refusal ok | llm s | tokens | error |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i in ids:
        for n in runs:
            q = by[n].get(i)
            if not q:
                continue
            s = q.get("score") or {}
            L.append(f"| {i} | {n} | {q.get('answered_by') or '-'} | {q.get('answered_model') or '-'} | "
                     f"{q.get('status') or '-'} | {q.get('verified_claims', '-')} | {q.get('dropped_claims', '-')} | "
                     f"{' '.join(s.get('cited', [])) or '-'} | {' '.join(q['gold']) or '-'} | {s.get('fact_recall', '-')} | "
                     f"{s.get('refusal_correct', '-')} | {q.get('llm_latency_s', '-')} | {q.get('tokens', '-')} | "
                     f"{q.get('error') or '-'} |")

    if "failover" in runs:
        L += ["", "## Forced failover telemetry (injected local 429, real fallback)", "",
              "| id | primary stub calls | telemetry (provider/outcome/reason) | primary cooldown after | answered by | status | error |",
              "|---|---|---|---|---|---|---|"]
        for q in runs["failover"]["questions"]:
            tl = "; ".join(f"{t['provider']}/{t['outcome']}/{t['fallback_reason']}/{t['latency_ms']}ms"
                           for t in q.get("telemetry", [])) or "-"
            L.append(f"| {q['id']} | {q.get('primary_stub_calls')} | {tl} | "
                     f"{q.get('primary_cooldown_after_s')}s ({q.get('primary_cooldown_kind')}) | "
                     f"{q.get('answered_by') or '-'} | {q.get('status') or '-'} | {q.get('error') or '-'} |")

    L += ["", "## Constraints and method notes", "",
          "- A metric shown as `None` was not observed (no answer was produced), not zero.",
          "- Groq calls were paced under the run's `--tpm-budget`; the harness does not record `x-ratelimit` response headers, "
          "so remaining quota is not reported.",
          "- Fallback and failover runs inject a local 429 on the primary (no Groq call) and use a fresh `ProviderHealth` per "
          "question. A failed question is retried once after a 20 s pause with the cooldown cleared; a run stops after 3 "
          "consecutive failed questions and lists the rest as skipped.",
          "- Latency is the duration of the provider call that produced the answer; tokens are the provider-reported total.",
          "- Prompt hashes cover the system, contract and user messages with the per-request nonce replaced by a placeholder."]
    errs = [(n, q) for n, r in runs.items() for q in r["questions"] if q.get("error")]
    L += ["", "## Errors", ""]
    L += [f"- {n} {q['id']}: {q['error']} (status {q.get('error_status')}, cause {q.get('error_cause')}, "
          f"attempts {q.get('attempts', 1)})" for n, q in errs] or ["None."]
    return out, "\n".join(L) + "\n"


def run_report() -> None:
    runs = {}
    for label in LABELS:
        p = RESULTS / f"phase8_provider_{label}.json"
        if p.exists():
            runs[label] = json.loads(p.read_text(encoding="utf-8"))
    if not runs:
        raise SystemExit("no phase8_provider_<label>.json runs found")
    phase6 = None
    p6 = RESULTS / "phase6_live.json"
    if p6.exists() and "primary" in runs:
        data = json.loads(p6.read_text(encoding="utf-8"))
        ids = {q["id"] for q in runs["primary"]["questions"]}
        rows = [q for q in data["questions"] if q["id"] in ids]
        agg = dict(scoring.aggregate_answers(rows))
        agg["verified_claims"] = sum(len(q.get("claim_bases", [])) for q in rows if q.get("score"))
        agg["dropped_claims"] = sum(len(q.get("dropped_reasons", [])) for q in rows if q.get("score"))
        phase6 = {"answers": agg, "ids": sorted(q["id"] for q in rows)}
    out, md = build_report(runs, phase6)
    if phase6:
        out["phase6_same_ids"] = phase6
    (RESULTS / "phase8_provider_compare.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / "phase8_provider_compare.md").write_text(md, encoding="utf-8")
    print("wrote phase8_provider_compare.json and .md", flush=True)


def main(argv: list[str] | None = None) -> None:
    ns = parse_args(argv)
    if ns.report:
        run_report()
    else:
        run_cli(ns)


if __name__ == "__main__":
    main()
