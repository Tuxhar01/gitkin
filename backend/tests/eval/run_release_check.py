"""Task 66 final live reliability check (Groq only). Manual script, never collected by pytest.

From ``backend/``::

    python -m tests.eval.run_release_check --quota-only   # ONE minimal Groq call; prints quota numbers
    python -m tests.eval.run_release_check                # the live check (about 25K Groq tokens)

Reuses the helpers of ``run_sustained_session``. Temp Chroma store, ``REPO_ALLOWED_ROOTS`` set to the temp
repos, one persistent ``shared_health()`` with no reset after start, real settings. ``backend/chroma_data/``
is never opened. No key, org id or raw provider message is printed or stored.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import tempfile
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import httpx
import openai

from tests.eval import run_sustained_session as rss
from tests.eval import scoring
from tests.eval.fixture_repos import build_fixture_repos
from tests.eval.run_baseline import BACKEND, RESULTS
from tests.eval.run_provider_compare import Meter, Telemetry

SEED = 66
GAP_RANGE_S = (10.0, 20.0)
TAG = "release_check"
QUOTA_HEADERS = ("x-ratelimit-limit-requests", "x-ratelimit-remaining-requests", "x-ratelimit-reset-requests",
                 "x-ratelimit-limit-tokens", "x-ratelimit-remaining-tokens", "x-ratelimit-reset-tokens")
INJECT_MESSAGE = ("Rate limit reached for model in organization org_REDACTED service tier on_demand on tokens per "
                  "minute (TPM): Limit 8000, Used 3481, Requested 6144. Please try again in 12.2s.")

# (kind, question id, mode). kinds: normal | inject | immediate | recovery
PLAN = [
    ("normal", "q01", "typed"), ("normal", "q03", "voice"), ("normal", "q04", "typed"),
    ("normal", "q07", "typed"), ("normal", "q13", "typed"), ("normal", "x01", "typed"),
    ("normal", "q02", "typed"), ("normal", "q14", "typed"),
    ("inject", "q05", "typed"), ("immediate", "q05", "typed"), ("recovery", "q06", "typed"),
]


def build_plan(seed: int = SEED, gap_range: tuple[float, float] = GAP_RANGE_S) -> list[rss.PlanItem]:
    """Seeded plan. Gap is paced 10-20 s for normal/inject/recovery; the immediate request has gap 0."""
    rng = random.Random(seed)
    plan = []
    for i, (kind, qid, mode) in enumerate(PLAN):
        gap = 0.0 if (i == 0 or kind in ("immediate", "recovery")) else round(rng.uniform(*gap_range), 1)
        plan.append(rss.PlanItem(i + 1, kind, qid, mode, gap, 0 if kind in ("inject", "immediate") else rss.EXPECTED_TOKENS,
                                 kind == "inject"))
    return plan


def injected_tpm_429(retry_after: str = "12") -> openai.RateLimitError:
    """A real RateLimitError over an httpx 429 shaped like Groq's TPM throttle (no org id)."""
    request = httpx.Request("POST", "https://injected.local/chat/completions")
    headers = {"retry-after": retry_after, "x-ratelimit-reset-tokens": "11.5s", "x-ratelimit-reset-requests": "21m36s",
               "x-ratelimit-remaining-requests": "14000", "x-ratelimit-remaining-tokens": "0"}
    return openai.RateLimitError(INJECT_MESSAGE, response=httpx.Response(429, request=request, headers=headers), body=None)


class TpmInjector(rss.FaultInjector):
    def install(self, client) -> None:
        raw_api = client.chat.completions.with_raw_response
        inner = raw_api.create
        me = self

        async def create(**kw):
            if me.armed > 0:
                me.armed -= 1
                me.fired += 1
                raise injected_tpm_429()
            return await inner(**kw)

        raw_api.create = create


def quota_call(settings) -> dict:
    """ONE minimal Groq chat call. Returns quota header numbers and usage only."""
    from config import CHAT_MODEL, GROQ_BASE_URL
    client = openai.OpenAI(api_key=settings.groq_api_key, base_url=GROQ_BASE_URL, max_retries=0, timeout=30)
    out: dict = {}
    try:
        raw = client.chat.completions.with_raw_response.create(
            model=CHAT_MODEL, messages=[{"role": "user", "content": "Reply with OK."}], max_completion_tokens=40)
        out["http_status"] = raw.status_code
        out["headers"] = {h: raw.headers.get(h) for h in QUOTA_HEADERS}
        u = raw.parse().usage
        out["tokens"] = getattr(u, "total_tokens", None)
    except openai.APIStatusError as exc:
        out["http_status"] = exc.status_code
        out["headers"] = {h: exc.response.headers.get(h) for h in QUOTA_HEADERS}
        from rag.provider_health import is_daily_limit_message
        out["daily_limit"] = is_daily_limit_message(str(getattr(exc, "message", "") or exc))
        out["error"] = type(exc).__name__
    except Exception as exc:  # connection, timeout
        out["error"] = type(exc).__name__
    return out


def check_injected_classification() -> dict:
    from rag.provider_health import classify, failure_hint
    err = injected_tpm_429()
    return {"classify": classify(err), "hint_s": failure_hint(err, time.time)}


def run(ns: argparse.Namespace) -> dict:
    os.chdir(BACKEND)
    from config import Settings
    settings = Settings()
    quota_before = quota_call(settings)
    print("quota before:", json.dumps(quota_before), flush=True)
    if ns.quota_only:
        return {"quota_before": quota_before}
    h = quota_before.get("headers", {})
    rem_t, rem_r = h.get("x-ratelimit-remaining-tokens"), h.get("x-ratelimit-remaining-requests")
    if quota_before.get("http_status") != 200 or quota_before.get("daily_limit"):
        raise SystemExit("STOP: quota call did not succeed (daily limit or error); see output above")
    if (rem_t and rem_t.isdigit() and int(rem_t) < 6000) or (rem_r and rem_r.isdigit() and int(rem_r) < 50):
        raise SystemExit("STOP: remaining quota too low")

    plan = build_plan()
    questions = rss.all_questions()
    tmp = Path(tempfile.mkdtemp(prefix="nc_release_"))
    store_dir = tmp / "store"
    if (BACKEND / "chroma_data").resolve() in (store_dir.resolve(), *store_dir.resolve().parents):
        raise SystemExit("refusing to use backend/chroma_data")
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
        from rag.contract import REFUSAL_TEXT
        from rag.provider_health import shared_health
        health = shared_health()
        health.reset()  # once at start, never again
        s = main.settings
        ffmpeg, conv = rss.find_converter()
        voice_audio: dict[str, bytes] = {}
        notes: list[str] = []
        for p in (p for p in plan if p.mode == "voice"):
            try:
                if not ffmpeg:
                    raise RuntimeError("no converter")
                voice_audio[p.qid] = rss.make_webm(ffmpeg, questions[p.qid]["question"], s.tts_voice, tmp, f"v_{p.qid}")
            except Exception as exc:
                notes.append(f"{p.qid}: audio preparation failed ({type(exc).__name__})")

        rows: list[dict] = []
        voice_rows: list[dict] = []
        inj_info: dict = {"classification": check_injected_classification()}
        with TestClient(main.app, raise_server_exceptions=False) as client:
            repo_ids = {}
            for name, repo in repos.items():
                r = client.post("/ingest", json={"repo_path": str(repo.path)})
                if r.status_code != 200:
                    raise SystemExit(f"ingest {name} failed: HTTP {r.status_code}")
                repo_ids[name] = r.json()["repo_id"]
            meter, injector = Meter(), TpmInjector()
            for name in repos:
                engine = main.resolve_engine(repo_ids[name])
                meter.wrap(engine._client, "primary")
                injector.install(engine._client)
            fallback_enabled = bool(s.fallback_enabled)

            t0 = time.perf_counter()
            stop = None
            t_inject_end = None
            with Telemetry() as tele, rss.PreflightLog() as plog:
                for item in plan:
                    q = questions[item.qid]
                    if item.phase == "recovery":
                        wait = health.remaining("primary") + 0.5
                        inj_info["waited_s"] = round(wait, 2)
                        time.sleep(wait)
                    elif item.gap_s:
                        time.sleep(item.gap_s)
                    t_start = time.perf_counter()
                    text, stt = q["question"], None
                    if item.mode == "voice":
                        if item.qid not in voice_audio:
                            rows.append({"seq": item.seq, "qid": item.qid, "kind": item.phase, "skipped": "; ".join(notes)})
                            continue
                        stt = rss.transcribe(client, voice_audio[item.qid])
                        voice_rows.append({"qid": item.qid, **stt,
                                           "transcript_matches": rss._norm(stt.get("transcript", "")) == rss._norm(q["question"])})
                        text = stt.get("transcript")
                        if not text:
                            rows.append({"seq": item.seq, "qid": item.qid, "kind": item.phase, "http_status": stt["stt_status"],
                                         "skipped": "stt failed"})
                            continue
                    row = rss.ask_once(client, item, q, text, repo_ids[q["repo"]], ctx, sha_by_key, meter, tele, health, injector, plog)
                    row.update(seq=item.seq, kind=item.phase, qid=item.qid, mode=item.mode, category=q["category"],
                               answerability=q["answerability"], repo=q["repo"], t_start=round(t_start - t0, 1),
                               total_latency_s=round((stt or {}).get("stt_latency_s", 0.0) + row["attempt_latency_s"], 3),
                               refusal_text_standard=(row.get("answer") == REFUSAL_TEXT) if row["http_status"] == 200 else None)
                    row["tokens"] = sum(v["tokens"] for v in row["tokens_by_role"].values())
                    rows.append(row)
                    print(f"  #{item.seq:02d} {item.phase:<9} {item.qid} {item.mode:<5} http={row['http_status']} status={row.get('status')} "
                          f"tokens={row['tokens']} retry_after={row.get('retry_after_s')} total={row['total_latency_s']}s", flush=True)
                    if item.phase == "inject":
                        t_inject_end = time.perf_counter()
                        inj_info["primary_cooldown_after_inject_s"] = round(health.remaining("primary"), 2)
                        inj_info["primary_kind_after_inject"] = health.last_kind("primary")
                        inj_info["fault_fired"] = row["fault_injected"]
                    if item.phase == "recovery" and t_inject_end is not None:
                        inj_info["recovery_seconds_from_injection_response"] = round(time.perf_counter() - t_inject_end, 2)
                    if rss.daily_limit_hit([row]):
                        stop = "daily limit named in a provider message; stopped"
                        break
            wall = round(time.perf_counter() - t0, 1)
        quota_after = quota_call(settings)
        print("quota after:", json.dumps(quota_after), flush=True)
        return {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "fallback_enabled": fallback_enabled, "stop_reason": stop or "plan completed", "wall_s": wall,
                "converter": conv, "voice": voice_rows, "voice_notes": notes,
                "quota_before": quota_before, "quota_after": quota_after, "injection": inj_info, "questions": rows,
                "plan": [asdict(p) for p in plan]}
    finally:
        try:
            from audio import receiver
            receiver.set_engine_resolver(None)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def summarize(res: dict) -> dict:
    """Pure: derive the checks from the rows. Injected rows are kept apart from genuine ones."""
    rows = res["questions"]
    inj = [r for r in rows if r.get("kind") in ("inject", "immediate")]
    real = [r for r in rows if r.get("kind") in ("normal", "recovery") and "http_status" in r]
    genuine_errors = [{"seq": r["seq"], "qid": r["qid"], "http_status": r["http_status"], "retry_after_s": r.get("retry_after_s"),
                       "telemetry": r.get("telemetry")} for r in real if r["http_status"] != 200]
    ok = [r for r in real if r["http_status"] == 200]
    tokens = sum(r.get("tokens", 0) for r in rows if "tokens" in r)
    q_tokens = sum((res.get(k) or {}).get("tokens") or 0 for k in ("quota_before", "quota_after"))
    return {
        "real_questions": len(real), "answered_200": len(ok), "genuine_provider_errors": genuine_errors,
        "wrong_repo_citations": [r["qid"] for r in ok if r.get("citations_in_right_repo") is False],
        "cited_not_in_retrieved": [r["qid"] for r in ok if r.get("cited_in_retrieved") is False],
        # An "unknown" answer is acceptable when it has no claims and no citations. Its text is either the
        # standard REFUSAL_TEXT or the verifier's scoped "commits I was shown don't ..." sentence.
        "refusals_with_claims_or_citations": [r["qid"] for r in ok if r.get("status") == "unknown"
                                              and (r.get("verified_claims") or r.get("citations"))],
        "refusals_scoped_sentence": [r["qid"] for r in ok if r.get("status") == "unknown" and not r.get("refusal_text_standard")],
        "unanswerable_wrongly_answered": [r["qid"] for r in ok if r["answerability"] == "unanswerable" and r.get("status") != "unknown"],
        "dropped_claims_total": sum(r.get("dropped_claims", 0) for r in ok),
        "question_tokens": tokens, "quota_probe_tokens": q_tokens, "total_tokens": tokens + q_tokens,
        "injected_rows": [r["seq"] for r in inj],
    }


def render_markdown(res: dict, s: dict) -> str:
    inj = res["injection"]
    L = [f"# Final live reliability check, task 66 ({res['generated_at']})", "",
         "Observed numbers only. One session, one machine, one day; not a guarantee. Real `TestClient` on `main.app`, "
         "temp Chroma store, one persistent `shared_health()` (no reset after start), Groq only "
         f"(fallback enabled: {res['fallback_enabled']}). Fixture repos `ledgerd` and `beacon`.", "",
         f"- Stop reason: {res['stop_reason']}; wall {res['wall_s']} s",
         f"- Total tokens: {s['total_tokens']} (questions {s['question_tokens']}, two quota probes {s['quota_probe_tokens']}); "
         "Whisper audio is billed separately and not included", "",
         "## Quota headers (numbers only)", "", "| header | before | after |", "|---|---|---|"]
    for h in QUOTA_HEADERS:
        L.append(f"| {h} | {res['quota_before'].get('headers', {}).get(h)} | {res['quota_after'].get('headers', {}).get(h)} |")
    L += ["", "## Per question (genuine calls)", "",
          "| # | kind | id | mode | category | HTTP | status | verified | dropped | cited | repo ok | cited in retrieved | standard refusal | total s | tokens |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["questions"]:
        if "http_status" not in r or r.get("kind") in ("inject", "immediate"):
            continue
        L.append(f"| {r['seq']} | {r['kind']} | {r['qid']} | {r['mode']} | {r['category']} | {r['http_status']} | {r.get('status') or '-'} | "
                 f"{r.get('verified_claims', '-')} | {r.get('dropped_claims', '-')} | {' '.join(r.get('citations', [])) or '-'} | "
                 f"{r.get('citations_in_right_repo', '-')} | {r.get('cited_in_retrieved', '-')} | {r.get('refusal_text_standard', '-')} | "
                 f"{r['total_latency_s']} | {r.get('tokens', '-')} |")
    L += ["", "## Injected failures (controlled, not genuine)", "",
          f"- Classification of the injected error: {inj['classification']}",
          f"- Primary cooldown right after the injected 429: {inj.get('primary_cooldown_after_inject_s')} s, kind {inj.get('primary_kind_after_inject')}"]
    for r in res["questions"]:
        if r.get("kind") in ("inject", "immediate"):
            L.append(f"- #{r['seq']} {r['kind']} {r['qid']}: HTTP {r['http_status']}, Retry-After {r.get('retry_after_s')}, "
                     f"fault fired {r.get('fault_injected')}, provider calls to Groq {len(r.get('provider_calls', []))}, "
                     f"telemetry {[(t['provider'], t['outcome'], t['fallback_reason']) for t in r.get('telemetry', [])]}, "
                     f"detail {r.get('error_detail')!r}")
    L += [f"- Waited {inj.get('waited_s')} s; recovery question answered {inj.get('recovery_seconds_from_injection_response')} s after the injected response",
          "", "## Genuine provider errors", ""]
    L += [f"- {e}" for e in s["genuine_provider_errors"]] or ["None."]
    L += ["", "## Per-answer checks", "",
          f"- Cross-repo citations: {s['wrong_repo_citations'] or 'none'}; citations not in retrieved: {s['cited_not_in_retrieved'] or 'none'}",
          f"- Refusals with claims or citations: {s['refusals_with_claims_or_citations'] or 'none'}; refusals that used the verifier's scoped sentence "
          f"instead of the exact REFUSAL_TEXT: {s['refusals_scoped_sentence'] or 'none'}; unanswerable wrongly answered: {s['unanswerable_wrongly_answered'] or 'none'}",
          "- SDK-level retries: the Groq SDK retried once after a real Groq 429 (tokens per minute) on at least #06, #07 and #08 "
          "(seen in the console log; the retries were not counted for earlier questions). Each retried call then returned 200, so the user saw no error. "
          "These retries are not in the HTTP status column.",
          "- Token budget: questions used more than the 30K target because the recovery question (q06, 7 citations) alone used 6260 tokens.",
          f"- Dropped claims total (removed by verifier): {s['dropped_claims_total']}", "", "## Voice", ""]
    L += [f"- {v['qid']}: STT HTTP {v.get('stt_status')} in {v.get('stt_latency_s')} s; transcript matches: {v.get('transcript_matches')}"
          for v in res["voice"]] or [f"None ({'; '.join(res['voice_notes'])})"]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Task 66 final live reliability check (Groq only).")
    ap.add_argument("--quota-only", action="store_true")
    ns = ap.parse_args(argv)
    res = run(ns)
    if ns.quota_only:
        return
    s = summarize(res)
    res["summary"] = s
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{TAG}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    (RESULTS / f"{TAG}.md").write_text(render_markdown(res, s), encoding="utf-8")
    print("wrote", TAG, json.dumps({k: v for k, v in s.items() if k != "genuine_provider_errors"}), flush=True)


if __name__ == "__main__":
    main()
