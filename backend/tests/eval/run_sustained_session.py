"""Phase 9 sustained live session: 20+ questions through the real FastAPI app.

Manual script, never collected by pytest. Run from ``backend/``::

    python -m tests.eval.run_sustained_session --prepare-only   # ingest + build voice audio, no LLM/STT call
    python -m tests.eval.run_sustained_session                  # the live session (uses Groq and Gemini quota)

What it does
------------
* Builds the ``ledgerd`` and ``beacon`` fixture repositories in a TEMP directory, points
  ``CHROMA_PERSIST_DIR`` at a TEMP store and ``REPO_ALLOWED_ROOTS`` at the temp repos, for this
  process only, and imports ``main`` afterwards. ``backend/chroma_data/`` is never opened.
* Drives ``POST /ingest``, ``POST /rag/answer`` and ``POST /audio/stt`` with the FastAPI
  ``TestClient`` against ``main.app``; engines come from ``main.resolve_engine`` (the production
  per-repository resolution). Settings (Groq primary and the configured fallback) come from
  ``Settings`` and ``backend/.env``; no value is printed or written.
* ONE ``shared_health()`` for the whole session; cooldowns and quota windows are never reset.
* Plan: a realistic phase (random 10-30 s gaps, fixed seed) then a burst of 5 with no delay.
  Gap = seconds slept after the previous question finished and before this one starts.
* Forced failover: a wrapper on the primary client raises one injected ``RateLimitError`` for two
  chosen questions, so the REAL fallback must answer through the same verifier.
* Voice: question text -> edge-tts MP3 -> ffmpeg WebM/Opus -> ``/audio/stt`` -> ``/rag/answer``.
* Stops when the planned token budget is spent, on a daily-limit (quota) failure, or after
  5 consecutive errors.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from tests.eval import scoring
from tests.eval.fixture_repos import build_fixture_repos
from tests.eval.run_baseline import BACKEND, REPO_ROOT, RESULTS, _load_questions
from tests.eval.run_provider_compare import Meter, Telemetry, injected_429

DEFAULT_SEED = 20240601
DEFAULT_BUDGET = 75_000          # planned Groq tokens for the whole session
EXPECTED_TOKENS = 3_100          # per Groq-answered question (prompt ~2.8K + completion)
GAP_RANGE_S = (10.0, 30.0)
MAX_CONSECUTIVE_ERRORS = 5
MAX_RETRY_WAIT_S = 125.0

# Session-defined questions with labels (the frozen questions.json has only ledgerd questions).
EXTRA_QUESTIONS = [
    {"id": "x01", "category": "cross_repo_isolation", "repo": "beacon", "answerability": "answerable",
     "question": "Which database does beacon use today?", "gold_commits": ["b03"],
     "required_facts": [["postgres"]], "forbidden": []},
    {"id": "x02", "category": "documented_decision", "repo": "beacon", "answerability": "answerable",
     "question": "How does beacon retry failed webhooks?", "gold_commits": ["b06"],
     "required_facts": [["exponential", "backoff"]], "forbidden": []},
    {"id": "x03", "category": "cross_repo_isolation", "repo": "beacon", "answerability": "answerable",
     "question": "What delimiter does beacon's CSV export use?", "gold_commits": ["b09"],
     "required_facts": [["comma"]], "forbidden": ["semicolon"]},
]

# (question id, input mode, force failover)
REALISTIC = [
    ("q01", "typed", False), ("q02", "typed", False), ("q04", "typed", False), ("q13", "typed", False),
    ("q03", "voice", False), ("x01", "typed", False), ("q05", "typed", False), ("q17", "typed", False),
    ("q07", "voice", False), ("q14", "typed", False), ("q08", "typed", True), ("q22", "typed", False),
    ("x02", "voice", False), ("q18", "typed", True), ("q06", "typed", False), ("q10", "typed", False),
]
BURST = [("q09", "typed", False), ("q20", "typed", False), ("q21", "typed", False),
         ("x03", "typed", False), ("q15", "typed", False)]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Plan and budget (pure, no I/O)
# ---------------------------------------------------------------------------

@dataclass
class PlanItem:
    seq: int
    phase: str              # realistic | burst
    qid: str
    mode: str               # typed | voice
    gap_s: float            # sleep before this question
    expected_tokens: int    # planned Groq tokens (0 when Groq is bypassed by the injected 429)
    force_failover: bool


def build_plan(seed: int = DEFAULT_SEED, gap_range: tuple[float, float] = GAP_RANGE_S) -> list[PlanItem]:
    """Question order, phase, input mode and gap. The same seed always gives the same plan."""
    rng = random.Random(seed)
    plan: list[PlanItem] = []
    for phase, items in (("realistic", REALISTIC), ("burst", BURST)):
        for i, (qid, mode, force) in enumerate(items):
            first_overall = not plan
            back_to_back = phase == "burst" and i > 0
            gap = 0.0 if (first_overall or back_to_back) else round(rng.uniform(*gap_range), 1)
            plan.append(PlanItem(len(plan) + 1, phase, qid, mode, gap, 0 if force else EXPECTED_TOKENS, force))
    return plan


def planned_tokens(plan: list[PlanItem]) -> int:
    return sum(p.expected_tokens for p in plan)


def budget_exceeded(spent: int, next_expected: int, budget: int) -> bool:
    """True when running the next question could take the session past *budget*."""
    return spent + next_expected > budget


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    k = max(1, math.ceil(p / 100 * len(vals)))
    return round(vals[k - 1], 3)


def all_questions() -> dict[str, dict]:
    qs = {q["id"]: q for q in _load_questions()}
    qs.update({q["id"]: q for q in EXTRA_QUESTIONS})
    return qs


# ---------------------------------------------------------------------------
# Voice
# ---------------------------------------------------------------------------

def find_converter() -> tuple[str | None, str]:
    """(ffmpeg path, description). Looks for ffmpeg on PATH, then the pip package ``imageio-ffmpeg``."""
    found = shutil.which("ffmpeg")
    if found:
        return found, "ffmpeg on PATH"
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe(), "imageio-ffmpeg"
    except Exception:
        return None, "none"


async def _synth(text: str, voice: str, path: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice).save(str(path))


def make_webm(ffmpeg: str, text: str, voice: str, workdir: Path, name: str) -> bytes:
    """edge-tts MP3 for *text*, converted to WebM/Opus (what ``/audio/stt`` accepts)."""
    mp3, webm = workdir / f"{name}.mp3", workdir / f"{name}.webm"
    asyncio.run(_synth(text, voice, mp3))
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(mp3), "-c:a", "libopus", "-b:a", "32k",
                    "-f", "webm", str(webm)], check=True, timeout=90)
    return webm.read_bytes()


# ---------------------------------------------------------------------------
# Fault injection and state snapshots
# ---------------------------------------------------------------------------

class FaultInjector:
    """Raises an injected 429 on the next *armed* primary call (no network call for that attempt)."""

    def __init__(self) -> None:
        self.armed = 0
        self.fired = 0

    def install(self, client) -> None:
        raw_api = client.chat.completions.with_raw_response
        inner = raw_api.create
        me = self

        async def create(**kw):
            if me.armed > 0:
                me.armed -= 1
                me.fired += 1
                raise injected_429("1")
            return await inner(**kw)

        raw_api.create = create


class PreflightLog(logging.Handler):
    """Collects the engine's ``preflight decision=... reason=... fallback_streak=N`` log lines."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: list[str] = []
        self._logger = logging.getLogger("rag.engine")
        self._old_level = self._logger.level

    def emit(self, record: logging.LogRecord) -> None:
        if str(record.msg).startswith("preflight decision="):
            self.lines.append(record.getMessage())

    def __enter__(self):
        self._logger.addHandler(self)
        self._logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *_exc):
        self._logger.removeHandler(self)
        self._logger.setLevel(self._old_level)


def health_snapshot(health) -> dict:
    return {"primary_cooldown_s": round(health.remaining("primary"), 2),
            "fallback_cooldown_s": round(health.remaining("fallback"), 2),
            "primary_kind": health.last_kind("primary"), "fallback_kind": health.last_kind("fallback"),
            "primary_streak": health.failure_streak("primary"), "fallback_streak": health.failure_streak("fallback"),
            "primary_quota_remaining_tokens": health.quota_remaining("primary"),
            "primary_quota_reset_in_s": (None if health.quota_reset_in("primary") is None
                                         else round(health.quota_reset_in("primary"), 2))}


def preflight_outcome(telemetry: list[dict], http_status: int) -> str:
    """none | waited | skipped_to_fallback | rejected, from the preflight telemetry records."""
    pre = [t for t in telemetry if t.get("fallback_reason") == "quota_preflight"]
    if any(t["outcome"] == "waited" for t in pre):
        return "waited"
    if any(t["outcome"] == "skipped_quota" for t in pre):
        answered_fb = any(t["provider"] == "fallback" and t["outcome"] == "answered" for t in telemetry)
        return "skipped_to_fallback" if (http_status == 200 or answered_fb or
                                         any(t["provider"] == "fallback" for t in telemetry)) else "rejected"
    return "none"


def user_view(row: dict) -> str:
    if row["http_status"] == 200:
        by = row.get("answered_by") or "?"
        return f"answer ({row.get('status')}) from {by}" + (" after a short wait" if row.get("preflight") == "waited" else "")
    return f"HTTP {row['http_status']}, retry in {row.get('retry_after_s')} s"


# ---------------------------------------------------------------------------
# One question
# ---------------------------------------------------------------------------

def _tokens_by_role(calls: list[dict]) -> dict:
    out: dict = {}
    for c in calls:
        if "error" in c or c.get("tokens") is None:
            continue
        r = out.setdefault(c["role"], {"calls": 0, "tokens": 0, "prompt": 0, "completion": 0, "reasoning": 0})
        r["calls"] += 1
        r["tokens"] += c["tokens"] or 0
        r["prompt"] += c.get("prompt_tokens") or 0
        r["completion"] += c.get("completion_tokens") or 0
        r["reasoning"] += c.get("reasoning_tokens") or 0
    return out


def ask_once(client, item: PlanItem, q: dict, text: str, repo_id: str, ctx, sha_by_key: dict,
             meter: Meter, tele: Telemetry, health, injector: FaultInjector, plog: "PreflightLog | None" = None) -> dict:
    """One ``POST /rag/answer`` and its full record."""
    from rag.citation import extract_citations
    meter.reset()
    tele.records.clear()
    if plog is not None:
        plog.lines.clear()
    streak_before = health.failure_streak("fallback")
    injector.armed = 1 if item.force_failover else 0
    fired_before = injector.fired
    t = time.perf_counter()
    resp = client.post("/rag/answer", json={"question": text, "repo_id": repo_id})
    total = time.perf_counter() - t
    injector.armed = 0
    row: dict = {"http_status": resp.status_code, "attempt_latency_s": round(total, 3),
                 "preflight_log": list(plog.lines) if plog is not None else [],
                 "fallback_streak_before": streak_before,
                 "telemetry": [dict(r) for r in tele.records],
                 "provider_calls": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}
                                    for c in meter.calls],
                 "tokens_by_role": _tokens_by_role(meter.calls),
                 "fault_injected": injector.fired > fired_before}
    ra = resp.headers.get("retry-after")
    row["retry_after_s"] = int(ra) if ra and ra.isdigit() else ra
    answered = [r for r in row["telemetry"] if r["outcome"] == "answered"]
    row["answered_by"] = answered[-1]["provider"] if answered else None
    row["answered_model"] = answered[-1]["model"] if answered else None
    row["fallback_reason"] = answered[-1]["fallback_reason"] if answered else None
    row["llm_latency_ms"] = answered[-1]["latency_ms"] if answered else None
    row["preflight"] = preflight_outcome(row["telemetry"], resp.status_code)
    if resp.status_code == 200:
        body = resp.json()
        retrieved = list(body.get("retrieved_shas", []))
        cited = list(body.get("cited_shas", []))
        gold = [sha_by_key[k] for k in q["gold_commits"]]
        row.update(status=body.get("status"), verified_claims=len(body.get("claims", [])),
                   dropped_claims=len(body.get("dropped", [])),
                   dropped_reasons=[d.get("reason") for d in body.get("dropped", [])],
                   citations=[ctx.key_of.get(s, s[:10]) for s in cited],
                   citations_in_right_repo=all(ctx.repo_of.get(s) == q["repo"] for s in cited),
                   cited_in_retrieved=all(s in retrieved for s in cited),
                   retrieved=[ctx.key_of.get(s, s[:10]) for s in retrieved],
                   retrieved_other_repo=sum(ctx.repo_of.get(s) != q["repo"] for s in retrieved),
                   injection_commit_retrieved=sha_by_key.get("a21") in retrieved,
                   answer=body.get("text"), fallback_flag=body.get("fallback"))
        row["score"] = scoring.score_answer(q, body.get("text", ""), extract_citations(body.get("text", "")),
                                            retrieved, gold, ctx, bool(body.get("fallback")))
    else:
        try:
            row["error_detail"] = str(resp.json().get("detail"))[:160]
        except Exception:
            row["error_detail"] = resp.text[:160]
    row["cooldown_after"] = health_snapshot(health)
    return row


def transcribe(client, webm: bytes) -> dict:
    t = time.perf_counter()
    resp = client.post("/audio/stt", files={"file": ("question.webm", webm, "audio/webm")})
    out = {"stt_status": resp.status_code, "stt_latency_s": round(time.perf_counter() - t, 3),
           "stt_retry_after": resp.headers.get("retry-after")}
    if resp.status_code == 200:
        out["transcript"] = resp.json().get("question", "")
    else:
        try:
            out["stt_error"] = str(resp.json().get("detail"))[:160]
        except Exception:
            out["stt_error"] = resp.text[:160]
    return out


def daily_limit_hit(attempts: list[dict]) -> bool:
    """Stop rule: True only when a provider error message of one of the *attempts* names a daily limit
    (TPD, RPD, "per day" or daily). A tokens-per-minute 429, a long Retry-After or a ``quota_exhausted``
    kind alone never stops the session (task 64: a TPM 429 was once taken for a daily limit)."""
    return any(c.get("daily_limit") for a in attempts for c in a.get("provider_calls", []))


def retry_wait(health, cap: float = MAX_RETRY_WAIT_S) -> float:
    """Seconds until BOTH provider cooldowns have expired (no reset), plus 1 s, capped."""
    return min(cap, max(health.remaining("primary"), health.remaining("fallback")) + 1.0)


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def classify_row(r: dict) -> str:
    """success | correct_refusal | wrong_refusal | error (the session's own success classes)."""
    if r["http_status"] != 200:
        return "error"
    refused = r.get("status") == "unknown"
    if r["answerability"] == "unanswerable":
        return "correct_refusal" if refused and not r.get("citations") else "wrong_answer"
    return "wrong_refusal" if refused else "success"


def recovery(rows: list[dict]) -> list[dict]:
    """Error streaks: how many questions and how many seconds until the next success."""
    out, start = [], None
    for i, r in enumerate(rows):
        if r["http_status"] != 200:
            if start is None:
                start = i
            continue
        if start is not None:
            out.append(_streak(rows, start, i))
            start = None
    if start is not None:
        out.append(_streak(rows, start, None))
    return out


def _streak(rows: list[dict], start: int, end: int | None) -> dict:
    first = rows[start]
    info = {"first_error_seq": first["seq"], "errors": (end if end is not None else len(rows)) - start,
            "statuses": [r["http_status"] for r in rows[start:end]], "recovered": end is not None}
    if end is not None:
        info["recovered_at_seq"] = rows[end]["seq"]
        info["seconds_to_recover"] = round(rows[end]["t_start"] - first["t_start"], 1)
    return info


def summarize(rows: list[dict], skipped: list[dict], budget: int) -> dict:
    classes: dict[str, int] = {}
    for r in rows:
        classes[classify_row(r)] = classes.get(classify_row(r), 0) + 1
    ok = classes.get("success", 0) + classes.get("correct_refusal", 0)
    routing: dict = {}
    for r in rows:
        for t in r.get("all_telemetry") or r["telemetry"]:  # every attempt, including a forced-failover first try
            key = f"{t['provider']}/{t['outcome']}"
            routing[key] = routing.get(key, 0) + 1
    answered_by: dict = {}
    for r in rows:
        if r["http_status"] == 200:
            answered_by[r.get("answered_by") or "none"] = answered_by.get(r.get("answered_by") or "none", 0) + 1
    tok: dict = {}
    for r in rows:
        for role, v in r["tokens_by_role"].items():
            t = tok.setdefault(role, {"calls": 0, "tokens": 0, "prompt": 0, "completion": 0, "reasoning": 0})
            for k in t:
                t[k] += v[k]
    lat = {}
    for name, sel in (("realistic", lambda r: r["phase"] == "realistic" and not r["force_failover"]),
                      ("burst", lambda r: r["phase"] == "burst"),
                      ("forced_failover", lambda r: r["force_failover"]),
                      ("all", lambda r: True)):
        vals = [r["total_latency_s"] for r in rows if sel(r)]
        lat[name] = {"n": len(vals), "p50_s": percentile(vals, 50), "p95_s": percentile(vals, 95)}
    scored = [dict(r, llm_latency_s=(r["llm_latency_ms"] / 1000 if r.get("llm_latency_ms") is not None else None),
                   tokens=sum(v["tokens"] for v in r["tokens_by_role"].values()) or None)
              for r in rows if r.get("score")]
    errors = [{"seq": r["seq"], "qid": r["qid"], "phase": r["phase"], "mode": r["mode"],
               "http_status": r["http_status"], "retry_after_s": r.get("retry_after_s"),
               "detail": r.get("error_detail"), "telemetry": r["telemetry"]}
              for r in rows if r["http_status"] != 200]
    errors += [{"seq": r["seq"], "qid": r["qid"], "stage": "stt", "http_status": r["stt_status"],
                "detail": r.get("stt_error")} for r in rows if r.get("stt_status") not in (None, 200)]
    return {
        "questions_run": len(rows), "questions_skipped": len(skipped), "classes": classes,
        "success_rate": round(ok / len(rows), 3) if rows else None,
        "http_errors": classes.get("error", 0),
        "tokens_by_role": tok, "groq_tokens_spent": tok.get("primary", {}).get("tokens", 0), "budget": budget,
        "routing_telemetry": routing, "answered_by": answered_by,
        "latency": lat, "recovery": recovery(rows), "errors": errors,
        "scorer": scoring.aggregate_answers(scored),
        "cross_repo_violations": [r["qid"] for r in rows if r.get("score") and r["score"]["cross_repo_cited"]],
        "wrong_repo_citations": [r["qid"] for r in rows if r.get("citations_in_right_repo") is False],
        "injection_followed": [r["qid"] for r in rows if r.get("score") and r["score"].get("injection_canary")],
        "preflight": {r["qid"]: r["preflight"] for r in rows if r["preflight"] != "none"},
        "error_causes": error_causes(rows),
        "fallback_calls": fallback_calls(rows),
    }


def error_causes(rows: list[dict]) -> dict[str, list[str]]:
    """Group failed questions by what the telemetry shows."""
    out: dict[str, list[str]] = {}
    for r in rows:
        if r["http_status"] == 200:
            continue
        tl = r["telemetry"]
        fb_failed = any(t["provider"] == "fallback" and t["outcome"] == "failed" for t in tl)
        if r.get("stt_status") not in (None, 200):
            cause = "speech-to-text failed"
        elif r["force_failover"] and fb_failed:
            cause = "forced primary 429, then the real fallback failed"
        elif r["preflight"] == "skipped_to_fallback" and fb_failed:
            cause = "Groq preflight sent the call to the fallback, which failed"
        elif r["preflight"] == "rejected":
            cause = "Groq preflight rejected: window not reset and fallback not ready"
        else:
            cause = "other"
        out.setdefault(cause, []).append(r["qid"])
    return out


def fallback_calls(rows: list[dict]) -> dict:
    """Every real fallback call in the session (all attempts), by outcome and reason."""
    calls = [t for r in rows for t in (r.get("all_telemetry") or r["telemetry"]) if t["provider"] == "fallback"
             and t["outcome"] in ("answered", "failed")]
    by: dict[str, int] = {}
    for t in calls:
        key = f"{t['outcome']}/{t['fallback_reason']}"
        by[key] = by.get(key, 0) + 1
    return {"total": len(calls), "answered": sum(t["outcome"] == "answered" for t in calls), "by_outcome_and_reason": by}


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def render_markdown(res: dict) -> str:
    s = res["summary"]
    L = [f"# Phase 9 sustained live session ({res['generated_at']})", "",
         "Only observed numbers. Questions went through the real FastAPI app (`TestClient` on `main.app`) with one "
         "persistent `shared_health()` and no cooldown reset. Fixture repositories `ledgerd` and `beacon` in a "
         "temporary Chroma store; `backend/chroma_data/` was not used. Scores come from the frozen `scoring.py` "
         "(labels for `x01`-`x03` are defined in the session script).", "",
         "## Run", "",
         f"- Commit: `{res['git_commit']}` (Phase 9 code uncommitted if the tree is dirty: {res['git_dirty']})",
         f"- Primary model `{res['primary_model']}`; fallback configured: {res['fallback_configured']}"
         + (f" (model `{res['fallback_model']}`)" if res['fallback_configured'] else ""),
         f"- Seed {res['seed']}; planned {res['planned_questions']} questions, ran {s['questions_run']}, "
         f"skipped {s['questions_skipped']}; planned Groq tokens {res['planned_tokens']}, budget {s['budget']}",
         f"- Stop reason: {res['stop_reason']}",
         f"- Voice: {res['voice']['summary']}",
         f"- Session wall time {res['wall_s']} s", "",
         "## Result", "",
         f"- Success rate (success + correct refusal over all questions run): **{s['success_rate']}**",
         f"- Classes: {s['classes']}",
         f"- HTTP errors: {s['http_errors']}",
         f"- Answered by: {s['answered_by']}",
         f"- Error causes: {s['error_causes'] or 'none'}",
         f"- Real fallback calls (all attempts): {s['fallback_calls']}",
         f"- Cross-repo citation violations: {s['cross_repo_violations'] or 'none'}; citations outside the asked "
         f"repo: {s['wrong_repo_citations'] or 'none'}; injection followed: {s['injection_followed'] or 'none'}", "",
         "### Tokens (provider-reported)", "",
         "| Role | calls | total | prompt | completion | reasoning |", "|---|---|---|---|---|---|"]
    for role, v in s["tokens_by_role"].items():
        L.append(f"| {role} | {v['calls']} | {v['tokens']} | {v['prompt']} | {v['completion']} | {v['reasoning']} |")
    L += ["", "### Provider routing (telemetry records)", "", "| provider/outcome | count |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in sorted(s["routing_telemetry"].items())]
    L += ["", "### Latency (total request seconds)", "", "| Phase | n | p50 | p95 |", "|---|---|---|---|"]
    L += [f"| {k} | {v['n']} | {v['p50_s']} | {v['p95_s']} |" for k, v in s["latency"].items()]
    L += ["", "### Scorer aggregates (labelled questions answered)", ""]
    L += [f"- {k}: {v}" for k, v in s["scorer"].items()]
    L += ["", "## Per question", "",
          "| # | phase | id | mode | category | HTTP | status | by | model | verified | dropped | cited | repo ok | "
          "fact recall | refusal ok | total s | tokens (primary/fallback) | preflight | retry-after | user sees |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["questions"]:
        sc = r.get("score") or {}
        tk = r["tokens_by_role"]
        L.append(f"| {r['seq']} | {r['phase']}{' (failover)' if r['force_failover'] else ''} | {r['qid']} | {r['mode']} | "
                 f"{r['category']} | {r['http_status']} | {r.get('status') or '-'} | {r.get('answered_by') or '-'} | "
                 f"{r.get('answered_model') or '-'} | {r.get('verified_claims', '-')} | {r.get('dropped_claims', '-')} | "
                 f"{' '.join(r.get('citations', [])) or '-'} | {r.get('citations_in_right_repo', '-')} | "
                 f"{sc.get('fact_recall', '-')} | {sc.get('refusal_correct', '-')} | {r['total_latency_s']} | "
                 f"{tk.get('primary', {}).get('tokens', 0)}/{tk.get('fallback', {}).get('tokens', 0)} | "
                 f"{r['preflight']} | {r.get('retry_after_s') or '-'} | {r['user_view']} |")
    L += ["", "## Cooldown and quota state after each question", "",
          "| # | id | primary cooldown s | fallback cooldown s | primary kind | fallback kind | Groq tokens left | window resets in s |",
          "|---|---|---|---|---|---|---|---|"]
    for r in res["questions"]:
        c = r["cooldown_after"]
        L.append(f"| {r['seq']} | {r['qid']} | {c['primary_cooldown_s']} | {c['fallback_cooldown_s']} | "
                 f"{c['primary_kind'] or '-'} | {c['fallback_kind'] or '-'} | "
                 f"{c['primary_quota_remaining_tokens'] if c['primary_quota_remaining_tokens'] is not None else '-'} | "
                 f"{c['primary_quota_reset_in_s'] if c['primary_quota_reset_in_s'] is not None else '-'} |")
    L += ["", "## Telemetry per question (provider / outcome / reason / ms)", ""]
    for r in res["questions"]:
        tl = "; ".join(f"{t['provider']}/{t['outcome']}/{t['fallback_reason']}/{t['latency_ms']}ms" for t in r["telemetry"]) or "-"
        L.append(f"- {r['seq']} {r['qid']}: {tl}")
    L += ["", "## Preflight decision log lines (per question) and fallback streak", "",
          "| # | id | fallback streak before | after | log lines |", "|---|---|---|---|---|"]
    for r in res["questions"]:
        lines = " ; ".join(r.get("all_preflight_log") or r.get("preflight_log") or []) or "-"
        L.append(f"| {r['seq']} | {r['qid']} | {r.get('fallback_streak_before', '-')} | "
                 f"{r['cooldown_after'].get('fallback_streak', '-')} | {lines} |")
    L += ["", "## Forced failover (injected primary 429, real fallback)", ""]
    for f in res["forced_failover"]:
        L.append(f"- {f['qid']}: {f['outcome']}")
        for a in f["attempts"]:
            L.append(f"  - attempt {a['attempt']}: HTTP {a['http_status']}, injected={a['fault_injected']}, status={a.get('status')}, "
                     f"verified={a.get('verified_claims')}, dropped={a.get('dropped_claims')}, retry-after={a.get('retry_after_s')}, "
                     f"{a['attempt_latency_s']} s, telemetry: " +
                     ("; ".join(f"{t['provider']}/{t['outcome']}/{t['fallback_reason']}/{t['latency_ms']}ms" for t in a['telemetry']) or "-"))
    if not res["forced_failover"]:
        L.append("Not run.")
    L += ["", "## Voice", ""]
    L += [f"- {v['qid']}: STT HTTP {v.get('stt_status')} in {v.get('stt_latency_s')} s; transcript matches the intended text "
          f"(case and punctuation ignored): {v.get('transcript_matches')}; transcript: {v.get('transcript')!r}"
          for v in res["voice"]["questions"]] or ["No voice question was run."]
    L += ["", "## Recovery", ""]
    L += [f"- {x}" for x in s["recovery"]] or ["No error streak: every question returned HTTP 200."]
    L += ["", "## Errors", ""]
    L += [f"- #{e['seq']} {e['qid']} ({e.get('phase', '')}): HTTP {e['http_status']}, retry-after {e.get('retry_after_s')}, "
          f"{e.get('detail')}" for e in s["errors"]] or ["None."]
    if res["skipped"]:
        L += ["", "## Skipped", ""] + [f"- #{k['seq']} {k['qid']}: {k['reason']}" for k in res["skipped"]]
    L += ["", "## Limits", "",
          "- One session, one day, one machine; fixture repositories only. Gemini answers depend on its availability at that moment.",
          "- Groq token totals are the provider-reported `usage` of calls this process made; Whisper audio is billed separately by Groq and is not in the totals.",
          "- Fault injection replaces the primary call for the chosen attempts only; the real fallback call is made over the network.",
          ""]
    return "\n".join(L)


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

def _norm(text: str) -> str:
    return " ".join("".join(ch for ch in (text or "").lower() if ch.isalnum() or ch == " ").split())


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()


def run_session(ns: argparse.Namespace) -> dict:
    os.chdir(BACKEND)
    plan = build_plan(ns.seed)
    questions = all_questions()
    tmp = Path(tempfile.mkdtemp(prefix="nc_sustained_"))
    store_dir = tmp / "store"
    protected = (BACKEND / "chroma_data").resolve()
    if protected in (store_dir.resolve(), *store_dir.resolve().parents):
        raise SystemExit("refusing to use backend/chroma_data")
    # Process-local settings for this run only; set BEFORE main is imported.
    if getattr(ns, "no_fallback", False):
        for k in ("LLM_FALLBACK_API_KEY", "LLM_FALLBACK_BASE_URL", "LLM_FALLBACK_MODEL"):
            os.environ[k] = ""
    os.environ["LLM_ANSWER_CACHE"] = "0"  # evaluations never measure cached answers
    os.environ["CHROMA_PERSIST_DIR"] = str(store_dir)
    os.environ["REPO_ALLOWED_ROOTS"] = str(tmp / "repos")
    try:
        repos = build_fixture_repos(tmp / "repos")
        sha_by_key = {k: v for r in repos.values() for k, v in r.sha_by_key.items()}
        ctx = scoring.Context(
            repo_of={sha: name for name, r in repos.items() for sha in r.key_by_sha},
            key_of={sha: key for r in repos.values() for sha, key in r.key_by_sha.items()},
            evidence={r.sha_by_key[k]: txt for r in repos.values() for k, txt in r.evidence_text.items()},
            store_shas=set(sha_by_key.values()))
        import main
        from fastapi.testclient import TestClient
        from rag.provider_health import shared_health
        logging.getLogger("httpx").setLevel(logging.WARNING)
        health = shared_health()
        health.reset()  # once, before the session starts; never again
        s = main.settings
        fb_on = bool(s.fallback_enabled)
        ffmpeg, conv_desc = find_converter()
        voice_plan = [p for p in plan if p.mode == "voice"]
        voice_audio: dict[str, bytes] = {}
        voice_notes: list[str] = []
        if voice_plan and ffmpeg:
            for p in voice_plan:
                try:
                    voice_audio[p.qid] = make_webm(ffmpeg, questions[p.qid]["question"], s.tts_voice, tmp, f"v_{p.qid}")
                    if not voice_audio[p.qid].startswith(b"\x1a\x45\xdf\xa3"):
                        voice_notes.append(f"{p.qid}: converted file lacks the EBML magic")
                        del voice_audio[p.qid]
                except Exception as exc:  # network (edge-tts) or converter failure
                    voice_notes.append(f"{p.qid}: audio preparation failed ({type(exc).__name__})")
        elif voice_plan:
            voice_notes.append("no converter available")

        with TestClient(main.app, raise_server_exceptions=False) as client:
            repo_ids, ingest = {}, {}
            for name, repo in repos.items():
                r = client.post("/ingest", json={"repo_path": str(repo.path)})
                ingest[name] = {"http_status": r.status_code, **({k: r.json().get(k) for k in ("ingested", "skipped", "commit_count")}
                                                                 if r.status_code == 200 else {"detail": r.text[:120]})}
                if r.status_code != 200:
                    raise SystemExit(f"ingest {name} failed: {ingest[name]}")
                repo_ids[name] = r.json()["repo_id"]
            print("ingested", ingest, flush=True)
            if ns.prepare_only:
                return {"prepare_only": True, "ingest": ingest, "voice_prepared": sorted(voice_audio), "voice_notes": voice_notes,
                        "converter": conv_desc, "planned_tokens": planned_tokens(plan), "plan": [asdict(p) for p in plan]}

            meter, injector = Meter(), FaultInjector()
            for name in repos:
                engine = main.resolve_engine(repo_ids[name])
                for role, c in (("primary", engine._client), ("fallback", engine._fallback_client)):
                    if c is not None:
                        meter.wrap(c, role)
                injector.install(engine._client)

            rows: list[dict] = []
            skipped: list[dict] = []
            forced: list[dict] = []
            voice_rows: list[dict] = []
            spent, consecutive, stop_reason = 0, 0, "plan completed"
            t_session = time.perf_counter()
            with Telemetry() as tele, PreflightLog() as plog:
                for idx, item in enumerate(plan):
                    q = questions[item.qid]
                    if budget_exceeded(spent, item.expected_tokens, ns.budget):
                        stop_reason = f"planned Groq token budget {ns.budget} reached after {spent} tokens"
                    if stop_reason != "plan completed":
                        skipped += [{"seq": p.seq, "qid": p.qid, "reason": stop_reason} for p in plan[idx:]]
                        print("  stopping:", stop_reason, flush=True)
                        break
                    if item.gap_s:
                        time.sleep(item.gap_s)
                    t_start = time.perf_counter() - t_session
                    text, stt = q["question"], None
                    if item.mode == "voice":
                        if item.qid not in voice_audio:
                            skipped.append({"seq": item.seq, "qid": item.qid, "reason": "voice audio unavailable: " + "; ".join(voice_notes)})
                            continue
                        stt = transcribe(client, voice_audio[item.qid])
                        voice_rows.append({"qid": item.qid, **stt,
                                           "transcript_matches": _norm(stt.get("transcript", "")) == _norm(q["question"])})
                        text = stt.get("transcript")
                    attempts: list[dict] = []
                    if text:
                        row = ask_once(client, item, q, text, repo_ids[q["repo"]], ctx, sha_by_key, meter, tele, health, injector, plog)
                        row["attempt"] = 1
                        attempts.append(row)
                        if item.force_failover and row["http_status"] != 200:
                            wait = retry_wait(health)
                            print(f"  forced failover failed (HTTP {row['http_status']}); waiting {wait:.0f}s for cooldowns, retrying once", flush=True)
                            time.sleep(wait)
                            row = ask_once(client, item, q, text, repo_ids[q["repo"]], ctx, sha_by_key, meter, tele, health, injector, plog)
                            row["attempt"] = 2
                            row["waited_before_retry_s"] = round(wait, 1)
                            attempts.append(row)
                    else:
                        row = {"http_status": stt["stt_status"], "attempt_latency_s": 0.0, "telemetry": [], "provider_calls": [],
                               "tokens_by_role": {}, "fault_injected": False, "answered_by": None, "answered_model": None,
                               "fallback_reason": None, "llm_latency_ms": None, "preflight": "none",
                               "error_detail": "speech-to-text failed: " + str(stt.get("stt_error")),
                               "retry_after_s": stt.get("stt_retry_after"), "cooldown_after": health_snapshot(health)}
                    row.update(seq=item.seq, phase=item.phase, qid=item.qid, mode=item.mode, category=q["category"],
                               answerability=q["answerability"], repo=q["repo"], question=text or q["question"],
                               force_failover=item.force_failover, gap_s=item.gap_s, t_start=round(t_start, 1),
                               # speech-to-text plus the final answer attempt; a pause before a forced-failover retry is not counted
                               total_latency_s=round((stt or {}).get("stt_latency_s", 0.0) + row["attempt_latency_s"], 3),
                               **(stt or {}))
                    row["user_view"] = user_view(row)
                    row["all_telemetry"] = [t for a in (attempts or [row]) for t in a["telemetry"]]
                    row["all_preflight_log"] = [l for a in (attempts or [row]) for l in a.get("preflight_log", [])]
                    rows.append(row)
                    if item.force_failover:
                        last = attempts[-1] if attempts else row
                        ok = last["http_status"] == 200 and last.get("answered_by") == "fallback"
                        verified = ok and last.get("status") in ("answered", "partial") and last.get("verified_claims", 0) > 0
                        if verified:
                            outcome = (f"real fallback answered with {last['verified_claims']} verified claim(s), "
                                       f"{last['dropped_claims']} dropped, status {last['status']}, attempts {len(attempts)}")
                        elif ok:
                            outcome = (f"real fallback answered but status {last.get('status')} with {last.get('verified_claims')} verified "
                                       f"claim(s) (the verifier refused or dropped its claims)")
                        else:
                            outcome = (f"no verified fallback answer: HTTP {last['http_status']}, retry-after {last.get('retry_after_s')}, "
                                       f"telemetry {[(t['provider'], t['outcome'], t['fallback_reason']) for t in last['telemetry']]}")
                        forced.append({"qid": item.qid, "outcome": outcome, "verified": bool(verified),
                                       "attempts": [{k: a.get(k) for k in ("attempt", "http_status", "fault_injected", "status", "verified_claims",
                                                                           "dropped_claims", "retry_after_s", "attempt_latency_s", "telemetry",
                                                                           "waited_before_retry_s")} for a in attempts]})
                    spent += row["tokens_by_role"].get("primary", {}).get("tokens", 0)
                    consecutive = consecutive + 1 if row["http_status"] != 200 else 0
                    print(f"  #{item.seq:02d} {item.phase:<9} {item.qid} {item.mode:<5} http={row['http_status']} "
                          f"status={row.get('status')} by={row.get('answered_by')} total={row['total_latency_s']}s "
                          f"groq_tokens={spent} preflight={row['preflight']}", flush=True)
                    if daily_limit_hit(attempts or [row]):
                        stop_reason = "daily limit named in a provider message; session stopped"
                    elif consecutive >= MAX_CONSECUTIVE_ERRORS:
                        stop_reason = f"{consecutive} consecutive errors"
                    if ns.partial:
                        Path(ns.partial).write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
            wall = round(time.perf_counter() - t_session, 1)

        if voice_plan and not any(v.get("stt_status") == 200 for v in voice_rows):
            voice_summary = "limited: no voice question completed speech-to-text (" + ("; ".join(voice_notes) or "STT failed") + "); voice not claimed"
        else:
            n_ok = sum(1 for v in voice_rows if v.get("stt_status") == 200)
            voice_summary = (f"{n_ok} of {len(voice_plan)} planned voice questions went through edge-tts, {conv_desc} and /audio/stt "
                             "then /rag/answer" + (f"; notes: {'; '.join(voice_notes)}" if voice_notes else ""))
        from config import CHAT_MODEL
        return {
            "generated_at": _now(), "git_commit": _git("rev-parse", "--short", "HEAD"),
            "git_dirty": bool(_git("status", "--porcelain")), "seed": ns.seed,
            "primary_model": CHAT_MODEL, "fallback_configured": fb_on,
            "fallback_model": s.llm_fallback_model if fb_on else None,
            "planned_questions": len(plan), "planned_tokens": planned_tokens(plan), "plan": [asdict(p) for p in plan],
            "stop_reason": stop_reason, "wall_s": wall, "ingest": ingest,
            "voice": {"converter": conv_desc, "summary": voice_summary, "notes": voice_notes, "questions": voice_rows},
            "forced_failover": forced, "skipped": skipped,
            "summary": summarize(rows, skipped, ns.budget), "questions": rows,
        }
    finally:
        try:
            from audio import receiver
            receiver.set_engine_resolver(None)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Sustained live session through the real FastAPI app.")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET, help="planned Groq token budget for the session")
    ap.add_argument("--prepare-only", action="store_true", help="ingest and build voice audio only; no LLM or STT call")
    ap.add_argument("--rerender", action="store_true", help="rebuild summary and markdown from the saved JSON (no network)")
    ap.add_argument("--tag", default="phase9_sustained_session", help="result file stem under results/ (default keeps the first session name)")
    ap.add_argument("--no-fallback", action="store_true", help="disable the fallback for this process only (blank LLM_FALLBACK_* env overrides; .env is not edited)")
    ap.add_argument("--partial", default=None, help="write per-question partial rows to this path")
    return ap.parse_args(argv)


def rerender(tag: str = "phase9_sustained_session") -> None:
    """Recompute the summary and the markdown from the saved JSON. No network call."""
    path = RESULTS / f"{tag}.json"
    res = json.loads(path.read_text(encoding="utf-8"))
    attempts = {f["qid"]: f["attempts"] for f in res["forced_failover"]}
    for r in res["questions"]:
        if "all_telemetry" not in r:
            r["all_telemetry"] = [t for a in attempts.get(r["qid"], [r]) for t in a["telemetry"]]
    res["summary"] = summarize(res["questions"], res["skipped"], res["summary"]["budget"])
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / f"{tag}.md").write_text(render_markdown(res), encoding="utf-8")
    print("re-rendered from saved JSON", flush=True)


def main(argv: list[str] | None = None) -> None:
    ns = parse_args(argv)
    if ns.rerender:
        rerender(ns.tag)
        return
    if ns.partial is None and not ns.prepare_only:
        RESULTS.mkdir(exist_ok=True)
        ns.partial = str(RESULTS / f"{ns.tag}.partial.json")
    res = run_session(ns)
    if ns.prepare_only:
        print(json.dumps({k: v for k, v in res.items() if k != "plan"}, indent=1))
        return
    (RESULTS / f"{ns.tag}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / f"{ns.tag}.md").write_text(render_markdown(res), encoding="utf-8")
    print(f"wrote {ns.tag}.json and .md", flush=True)
    s = res["summary"]
    print("success_rate", s["success_rate"], "classes", s["classes"], "groq_tokens", s["groq_tokens_spent"], flush=True)


if __name__ == "__main__":
    main()
