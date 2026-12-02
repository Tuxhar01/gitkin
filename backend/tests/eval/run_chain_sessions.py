"""Phase 11 live sustained session and judge-like sessions (task 73). Manual script, never collected by pytest.

From ``backend/``::

    python -m tests.eval.run_chain_sessions --list    # print the plans, no network
    python -m tests.eval.run_chain_sessions           # the live run (Groq and Cloudflare quota)

Session A: 22 consecutive questions in ONE app instance, ONE persistent ``shared_health()``, no pacing and no
fault injection. Sessions B1 to B3: a fresh app instance each (new TestClient, reset ``shared_health()``, new temp
Chroma store with a re-ingest, new engines), 6 questions each, random 0 to 5 s reading gaps with a fixed seed.

``LLM_PROVIDERS`` and ``LLM_ANSWER_CACHE=0`` are set in this process only. ``backend/.env`` is never edited and
``backend/chroma_data/`` is never opened. No retries: a failed question stays failed.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import tempfile
import time
from pathlib import Path

from tests.eval import run_chain_acceptance as rca
from tests.eval import run_sustained_session as rss
from tests.eval import scoring
from tests.eval.fixture_repos import build_fixture_repos
from tests.eval.run_baseline import BACKEND, RESULTS

CHAIN = rca.CHAIN
GROQ_BUDGET = 110_000
GROQ_BUDGET_A = 72_000            # cap for session A so that the judge sessions keep a share
NEURONS_ALREADY_USED_TODAY = 2_754  # tasks 72 and 73 (A, B1, B2 attempt), updated for the B2/B3 follow-up
NEURON_CAP = 8_000 - NEURONS_ALREADY_USED_TODAY
GROQ_20B_CAP = 40_000             # groq_20b has its own daily pool
GROQ_20B_ID = "groq_20b"
GROQ_EST_PER_CALL = 3_500
GAP_RANGE_S = (0.0, 5.0)
TAG_A = "phase11_sustained_chain"
TAG_B = "phase11_judge_sessions"

# Session A: (question id, mode). Simple facts, multi-commit, refusals, beacon, 2 voice.
SESSION_A = [
    ("q01", "typed"), ("q02", "voice"), ("q04", "typed"), ("q13", "typed"), ("x01", "typed"),
    ("q19", "typed"), ("q05", "typed"), ("q22", "typed"), ("q14", "typed"), ("q03", "voice"),
    ("q08", "typed"), ("q23", "typed"), ("x02", "typed"), ("q06", "typed"), ("q15", "typed"),
    ("q24", "typed"), ("q07", "typed"), ("q21", "typed"), ("x03", "typed"), ("q20", "typed"),
    ("q09", "typed"), ("q16", "typed"),
]

# Judge sessions: (name, seed, question ids). The order inside each session is shuffled with its seed.
JUDGES = [
    ("B1", 1101, ["q01", "q04", "q13", "q19", "q08", "x01"]),
    ("B2", 2202, ["q02", "q05", "q14", "q22", "q06", "x02"]),
    ("B3", 3303, ["q03", "q23", "q07", "q15", "q24", "x03"]),
]


def judge_plan(name: str, seed: int, qids: list[str], gap_range: tuple[float, float] = GAP_RANGE_S) -> list[dict]:
    """Seeded order and reading gaps. The same seed always gives the same plan. The first gap is 0."""
    rng = random.Random(seed)
    order = list(qids)
    rng.shuffle(order)
    return [{"session": name, "seq": i + 1, "qid": qid, "mode": "typed",
             "gap_s": 0.0 if i == 0 else round(rng.uniform(*gap_range), 1)} for i, qid in enumerate(order)]


def plan_a() -> list[dict]:
    return [{"session": "A", "seq": i + 1, "qid": qid, "mode": mode, "gap_s": 0.0} for i, (qid, mode) in enumerate(SESSION_A)]


def classify(rec: dict) -> str:
    """success | correct_refusal | wrong_refusal | wrong_answer | unverified | error.

    HTTP 200 alone is never success. A success needs status answered or partial, at least one verified claim and
    every cited SHA in the asked repository. A correct refusal needs ``unknown`` with no citations on an
    unanswerable question."""
    if rec["http_status"] != 200:
        return "error"
    refused = rec.get("status") == "unknown"
    if rec["answerability"] == "unanswerable":
        return "correct_refusal" if refused and not rec.get("citations") else "wrong_answer"
    if refused:
        return "wrong_refusal"
    if (rec.get("status") in ("answered", "partial") and (rec.get("verified_claims") or 0) >= 1
            and rec.get("citations_in_asked_repo") is True and not rec.get("retrieved_other_repo")):
        return "success"
    return "unverified"


def is_success(cls: str) -> bool:
    return cls in ("success", "correct_refusal")


def attempts_of(raw: list[dict]) -> dict:
    """Per question: provider calls made, providers answered, skipped providers (cooldown or preflight)."""
    calls = [r for r in raw if r["kind"] == "llm_call"]
    made = [r for r in calls if r.get("outcome") in ("answered", "failed", "invalid_output")]
    skipped = [f"{r.get('provider')}:{r.get('outcome')}" for r in calls if str(r.get("outcome", "")).startswith("skipped")]
    return {"attempts": len(made), "tried": [r.get("provider") for r in made], "skipped": skipped,
            "failures": [{"provider": r.get("provider"), "outcome": r.get("outcome"), "reason": r.get("fallback_reason")}
                         for r in made if r.get("outcome") != "answered"]}


def per_provider(rows: list[dict]) -> dict:
    out: dict = {}
    for r in rows:
        for c in r.get("provider_calls", []):
            p = out.setdefault(c["provider"], {"calls": 0, "tokens": 0, "neurons": 0.0})
            p["calls"] += 1
            p["tokens"] += c.get("tokens") or 0
            p["neurons"] += c.get("neurons") or 0.0
    for p in out.values():
        p["neurons"] = round(p["neurons"], 2)
    return out


def lat_stats(values: list[float]) -> dict:
    return {"n": len(values), "p50_s": rss.percentile(values, 50), "p95_s": rss.percentile(values, 95)}


def summarize(rows: list[dict]) -> dict:
    classes: dict[str, int] = {}
    for r in rows:
        classes[r["class"]] = classes.get(r["class"], 0) + 1
    ok = sum(is_success(r["class"]) for r in rows)
    answered: dict = {}
    for r in rows:
        if r["http_status"] == 200:
            answered[r.get("answered_by") or "none"] = answered.get(r.get("answered_by") or "none", 0) + 1
    ok_by: dict = {}
    for r in rows:
        if r["class"] == "success":
            ok_by[r.get("answered_by")] = ok_by.get(r.get("answered_by"), 0) + 1
    lat_by: dict = {}
    for r in rows:
        if r["http_status"] == 200 and r.get("answered_by"):
            lat_by.setdefault(r["answered_by"], []).append(r["latency_s"])
    failures: dict = {}
    for r in rows:
        for f in r.get("failures", []):
            key = f"{f['provider']}/{f['outcome']}/{f['reason']}"
            failures[key] = failures.get(key, 0) + 1
    skipped: dict = {}
    for r in rows:
        for s in r.get("skipped", []):
            skipped[s] = skipped.get(s, 0) + 1
    pp = per_provider(rows)
    groq = sum(v["tokens"] for k, v in pp.items() if k.startswith("groq"))
    return {"questions": len(rows), "classes": classes, "successes": ok,
            "success_rate": round(ok / len(rows), 3) if rows else None,
            "wrong_refusals": classes.get("wrong_refusal", 0), "http_errors": classes.get("error", 0),
            "answered_by": answered, "verified_successes_by_provider": ok_by,
            "failovers": sum(1 for r in rows if r["http_status"] == 200 and r.get("answered_by") not in (None, "groq_120b")),
            "latency_all": lat_stats([r["latency_s"] for r in rows]),
            "latency_http200": lat_stats([r["latency_s"] for r in rows if r["http_status"] == 200]),
            "latency_by_provider": {k: lat_stats(v) for k, v in lat_by.items()},
            "provider_usage": pp, "groq_tokens": groq,
            "cf_neurons": round(sum(v["neurons"] for k, v in pp.items() if k.startswith("cf")), 2),
            "failed_attempts_by_cause": failures, "skipped_by_cooldown": skipped,
            "genuine_errors": [{"session": r["session"], "seq": r["seq"], "qid": r["qid"], "http_status": r["http_status"],
                                "category": r.get("error_class"), "failures": r.get("failures")}
                               for r in rows if r["http_status"] != 200],
            "recovery": recovery(rows)}


def recovery(rows: list[dict]) -> list[dict]:
    """Error streaks and what followed: questions to the next success and seconds from the first error."""
    out, start = [], None
    for i, r in enumerate(rows):
        if r["http_status"] != 200:
            start = i if start is None else start
        elif start is not None:
            out.append({"first_error": f"{rows[start]['session']}#{rows[start]['seq']}", "errors": i - start,
                        "recovered_at": f"{r['session']}#{r['seq']}", "seconds": round(r["t_start"] - rows[start]["t_start"], 1)})
            start = None
    if start is not None:
        out.append({"first_error": f"{rows[start]['session']}#{rows[start]['seq']}", "errors": len(rows) - start, "recovered_at": None})
    return out


def budget_blocked(groq_spent: int, groq_cap: int, neurons: float, neuron_max: float | None) -> str | None:
    if groq_spent + GROQ_EST_PER_CALL > groq_cap:
        return f"Groq token budget ({groq_spent} spent of {groq_cap})"
    if neurons + max(neuron_max or 0.0, rca.NEURON_EST_PER_CALL) > NEURON_CAP:
        return f"Cloudflare neuron cap ({round(neurons)} used of {NEURON_CAP})"
    return None


def all_providers_unavailable(chain, daily_exhausted, disabled=()) -> bool:
    """True only when EVERY provider in the chain is daily-exhausted or disabled. One exhausted provider is a
    provider event, not a stop reason: the engine keeps serving from the others."""
    gone = set(daily_exhausted) | set(disabled)
    return bool(chain) and all(p in gone for p in chain)


def stop_reason(chain, daily_exhausted, disabled, tokens_by_provider: dict, neurons: float,
                neuron_max: float | None, groq20_cap: int = GROQ_20B_CAP) -> str | None:
    """Run-level stop rule: every provider gone, the groq_20b token guard, or the Cloudflare neuron guard."""
    if all_providers_unavailable(chain, daily_exhausted, disabled):
        return "every provider in the chain is daily-exhausted or disabled"
    spent = tokens_by_provider.get(GROQ_20B_ID, 0)
    if GROQ_20B_ID in chain and GROQ_20B_ID not in set(daily_exhausted) | set(disabled) \
            and spent + GROQ_EST_PER_CALL > groq20_cap:
        return f"groq_20b token guard ({spent} spent of {groq20_cap})"
    if "cf_120b" in chain and "cf_120b" not in set(daily_exhausted) | set(disabled) \
            and neurons + max(neuron_max or 0.0, rca.NEURON_EST_PER_CALL) > NEURON_CAP:
        return f"Cloudflare neuron guard ({round(neurons)} used of {NEURON_CAP})"
    return None


# ---------------------------------------------------------------------------
# Live run
# ---------------------------------------------------------------------------

def run_question(client, item: dict, q: dict, repo_ids: dict, ctx, sha_by_key: dict, ledger, tele, health,
                 voice_audio: dict, state: dict) -> dict:
    sc = rca.Scenario(f"{item['session']}{item['seq']}", item["qid"], item["qid"])
    question, voice_info = q["question"], None
    if item["mode"] == "voice":
        voice_info = rss.transcribe(client, voice_audio[item["qid"]])
        if voice_info.get("stt_status") != 200 or not voice_info.get("transcript"):
            return {"http_status": voice_info.get("stt_status") or 0, "latency_s": 0.0, "voice": voice_info,
                    "error_class": "stt_failed", "telemetry": [], "provider_calls": [], "failures": [], "skipped": [],
                    "attempts": 0, "tried": [], "groq_tokens": 0, "neurons": None, "answered_by": None}
        question = voice_info["transcript"]
    rec = rca.ask(client, sc, question, q["repo"], repo_ids[q["repo"]], ctx, ledger, tele, health)
    raw = rec.pop("telemetry_raw")
    rec.update(attempts_of(raw))
    if voice_info is not None:
        rec["voice"] = dict(voice_info, transcript_matches=rss._norm(voice_info["transcript"]) == rss._norm(q["question"]))
        if rec["http_status"] == 200 and rec.get("answer"):
            t = time.perf_counter()
            tr = client.post("/tts/stream", json={"text": rec["answer"][:1000]})
            rec["tts"] = {"status": tr.status_code, "content_type": tr.headers.get("content-type"),
                          "bytes": len(tr.content), "latency_s": round(time.perf_counter() - t, 3),
                          "ok": tr.status_code == 200 and str(tr.headers.get("content-type", "")).startswith("audio/mpeg")
                          and len(tr.content) >= rca.MIN_TTS_BYTES}
    return rec


def run(ns: argparse.Namespace) -> dict:
    os.chdir(BACKEND)
    os.environ["LLM_PROVIDERS"] = ",".join(CHAIN)
    os.environ["LLM_ANSWER_CACHE"] = "0"
    tmp = Path(tempfile.mkdtemp(prefix="nc_sessions_"))
    os.environ["CHROMA_PERSIST_DIR"] = str(tmp / "store_boot")
    os.environ["REPO_ALLOWED_ROOTS"] = str(tmp / "repos")
    try:
        repos = build_fixture_repos(tmp / "repos")
        sha_by_key = {k: v for r in repos.values() for k, v in r.sha_by_key.items()}
        ctx = scoring.Context(
            repo_of={sha: name for name, r in repos.items() for sha in r.key_by_sha},
            key_of={sha: key for r in repos.values() for sha, key in r.key_by_sha.items()},
            evidence={r.sha_by_key[k]: txt for r in repos.values() for k, txt in r.evidence_text.items()},
            store_shas=set(sha_by_key.values()))
        import chromadb
        import main
        from fastapi.testclient import TestClient
        from ingestion.pipeline import get_embedding_function
        from ingestion.repos import RepoStore
        from rag.provider_health import shared_health
        rca.quiet_http_logs()
        s = main.settings
        secrets = [(getattr(s, n, None), r) for n, r in (("cf_account_id", rca.ACCOUNT_PLACEHOLDER), ("cf_api_token", "<redacted>"),
                                                         ("groq_api_key", "<redacted>"), ("llm_fallback_api_key", "<redacted>"))]
        secrets = [x for x in secrets if x[0]]
        chain_ids = [p.id for p in __import__("rag.providers", fromlist=["resolve_chain"]).resolve_chain(s)]
        if tuple(chain_ids) != CHAIN:
            raise SystemExit(f"chain did not resolve to {CHAIN}: got {chain_ids}")
        questions = rss.all_questions()
        health = shared_health()
        ledger = rca.Ledger()

        voice_audio: dict = {}
        voice_note = ""
        ffmpeg, conv = rss.find_converter()
        voice_ids = sorted({i["qid"] for i in plan_a() if i["mode"] == "voice"})
        if ffmpeg:
            for qid in voice_ids:
                try:
                    voice_audio[qid] = rss.make_webm(ffmpeg, questions[qid]["question"], s.tts_voice, tmp, f"v_{qid}")
                except Exception as exc:
                    voice_note += f"{qid}: audio preparation failed ({type(exc).__name__}); "
        else:
            voice_note = "no ffmpeg found"

        rows: list[dict] = []
        sessions: list[dict] = []
        state = {"groq": 0, "neurons": 0.0, "neuron_max": None, "stop": None, "tokens": {}, "disabled": set()}

        def session(name: str, plan: list[dict], store_dir: Path, groq_cap: int) -> None:
            # Fresh app instance: reset health, new store, new engines, new TestClient, re-ingest.
            health.reset()
            main.store = RepoStore(chromadb.PersistentClient(path=str(store_dir)), get_embedding_function())
            main._engines.clear()
            start = len(rows)
            skipped: list[dict] = []
            with TestClient(main.app, raise_server_exceptions=False) as client, rca.ChainTelemetry() as tele:
                repo_ids = {}
                for rname, repo in repos.items():
                    r = client.post("/ingest", json={"repo_path": str(repo.path)})
                    if r.status_code != 200:
                        raise SystemExit(f"ingest {rname} failed: HTTP {r.status_code}")
                    repo_ids[rname] = r.json()["repo_id"]
                    rca.install_proxies(main.resolve_engine(repo_ids[rname]), ledger)
                print(f"[{name}] ingested {sorted(repo_ids)}; {len(plan)} questions", flush=True)
                t_session = time.perf_counter()
                for item in plan:
                    if state["stop"]:
                        skipped.append({"qid": item["qid"], "reason": state["stop"]})
                        continue
                    if name == "A":
                        why = budget_blocked(state["groq"], groq_cap, state["neurons"], state["neuron_max"])
                    else:
                        why = stop_reason(CHAIN, ledger.daily_limit_providers, state["disabled"], state["tokens"],
                                          state["neurons"], state["neuron_max"])
                    if why:
                        state["stop"] = why if name != "A" else None
                        skipped.append({"qid": item["qid"], "reason": why})
                        if name == "A":
                            state["a_stopped"] = why
                        continue
                    if item["mode"] == "voice" and item["qid"] not in voice_audio:
                        skipped.append({"qid": item["qid"], "reason": voice_note or "no audio"})
                        continue
                    if item["gap_s"] > 0:
                        time.sleep(item["gap_s"])
                    q = questions[item["qid"]]
                    t_start = time.perf_counter() - t_session
                    rec = run_question(client, item, q, repo_ids, ctx, sha_by_key, ledger, tele, health, voice_audio, state)
                    rec.update(session=name, seq=item["seq"], qid=item["qid"], mode=item["mode"], gap_s=item["gap_s"],
                               category=q["category"], answerability=q["answerability"], repo=q["repo"],
                               t_start=round(t_start, 1))
                    rec["class"] = classify(rec)
                    for k in ("answer", "telemetry_raw", "retrieved_shas"):
                        rec.pop(k, None)
                    rows.append(rec)
                    state["groq"] += rec.get("groq_tokens") or 0
                    if rec.get("neurons"):
                        state["neurons"] += rec["neurons"]
                        state["neuron_max"] = max(state["neuron_max"] or 0.0, rec["neurons"])
                    print(f"  {name}#{item['seq']:<2} {item['qid']} {item['mode']:<5} {rec['class']:<15} http={rec['http_status']} "
                          f"by={rec.get('answered_by')} lat={rec['latency_s']}s attempts={rec.get('attempts')} "
                          f"groq_tokens={rec.get('groq_tokens')} neurons={rec.get('neurons')}", flush=True)
                    if ns.partial:
                        Path(ns.partial).write_text(rca.scrub(json.dumps(rows, indent=1, default=str), secrets), encoding="utf-8")
                    for pc in rec.get("provider_calls", []):
                        state["tokens"][pc["provider"]] = state["tokens"].get(pc["provider"], 0) + (pc.get("tokens") or 0)
                    for sk in rec.get("skipped", []):
                        if "disabled" in sk:
                            state["disabled"].add(sk.split(":")[0])
                    if name == "A" and ledger.daily_limit_provider:
                        state["stop"] = f"daily limit named by {ledger.daily_limit_provider}; stopped"
                wall = round(time.perf_counter() - t_session, 1)
            sess_rows = rows[start:]
            sessions.append({"name": name, "wall_s": wall, "planned": len(plan), "skipped": skipped,
                             "summary": summarize(sess_rows), "cooldowns_at_end_s": {i: round(health.remaining(i), 1) for i in CHAIN}})

        t0 = time.perf_counter()
        if not ns.skip_a:
            session("A", plan_a(), tmp / "store_A", GROQ_BUDGET_A)
        if not ns.skip_b and not state["stop"]:
            for name, seed, qids in JUDGES:
                if ns.only and name not in ns.only:
                    continue
                session(name, judge_plan(name, seed, qids), tmp / f"store_{name}", GROQ_BUDGET)
        wall = round(time.perf_counter() - t0, 1)
        return {"generated_at": rca._now(), "git_commit": rca._git("rev-parse", "--short", "HEAD"),
                "git_dirty": bool(rca._git("status", "--porcelain")), "chain": list(CHAIN), "cache": "off",
                "converter": conv, "wall_s": wall, "stop_reason": state["stop"] or "all planned sessions ran",
                "session_a_stop": state.get("a_stopped"),
                "budget": {"groq_tokens_spent": state["groq"], "groq_budget": GROQ_BUDGET, "groq_cap_session_a": GROQ_BUDGET_A,
                           "cf_neurons_used": round(state["neurons"], 2), "cf_neuron_cap": NEURON_CAP,
                           "cf_neurons_used_earlier_today": NEURONS_ALREADY_USED_TODAY},
                "sessions": sessions, "rows": rows, "_secrets": secrets}
    finally:
        try:
            from audio import receiver
            receiver.set_engine_resolver(None)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def _table(rows: list[dict]) -> list[str]:
    L = ["| session | # | id | mode | category | HTTP | status | answered by | attempts | skipped | verified | dropped | "
         "cited in asked repo | latency s | Groq tok | neurons | class |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['session']} | {r['seq']} | {r['qid']} | {r['mode']} | {r['category']} | {r['http_status']} | "
                 f"{r.get('status') or '-'} | {r.get('answered_by') or '-'} | {r.get('attempts')} {'>'.join(r.get('tried', [])) or '-'} | "
                 f"{', '.join(r.get('skipped', [])) or '-'} | {r.get('verified_claims', '-')} | {r.get('dropped_claims', '-')} | "
                 f"{r.get('citations_in_asked_repo', '-') if r.get('citations') else 'n/a (no citations)'} | {r['latency_s']} | {r.get('groq_tokens', 0)} | "
                 f"{r.get('neurons') if r.get('neurons') is not None else '-'} | **{r['class']}** |")
    return L


def _summary_lines(s: dict) -> list[str]:
    la, l2 = s["latency_all"], s["latency_http200"]
    L = [f"- Questions run {s['questions']}; success (verified answer or correct refusal) **{s['successes']}/{s['questions']} = {s['success_rate']}**",
         f"- Classes: {s['classes']}; wrong refusals on answerable questions: {s['wrong_refusals']}; HTTP errors: {s['http_errors']}",
         f"- Answered by (HTTP 200): {s['answered_by']}; verified answers by provider: {s['verified_successes_by_provider']}; "
         f"answers from a non-primary provider: {s['failovers']}",
         f"- Latency, all questions: p50 {la['p50_s']} s, p95 {la['p95_s']} s (n={la['n']}); HTTP 200 only: p50 {l2['p50_s']} s, p95 {l2['p95_s']} s",
         f"- Latency by answering provider: {s['latency_by_provider']}",
         f"- Real provider calls, tokens and neurons: {s['provider_usage']}; Groq tokens {s['groq_tokens']}; Cloudflare neurons {s['cf_neurons']}",
         f"- Failed attempts by provider/outcome/reason (all genuine, no injection): {s['failed_attempts_by_cause'] or 'none'}",
         f"- Providers skipped by cooldown or preflight: {s['skipped_by_cooldown'] or 'none'}",
         f"- Genuine request errors: {s['genuine_errors'] or 'none'}",
         f"- Recovery after an error streak: {s['recovery'] or 'no error streak'}"]
    return L


PHASE9 = ("Phase 9 Groq-only sustained session (`phase9_sustained_session_nofallback`, 18 questions, 10 to 30 s pacing plus a burst): "
          "14/18 = 0.778. The first Phase 9 session: 0.571.")


def _head(res: dict, title: str) -> list[str]:
    b = res["budget"]
    return [f"# {title} ({res['generated_at']})", "",
            "Observed numbers from one live run on one machine and day. All failures are genuine (no fault injection). "
            "The app was `main.app` through `TestClient`, fixture repositories `ledgerd` and `beacon` in a temporary Chroma store, "
            "cache off, `backend/chroma_data/` not used. Success means a verified answer (answered or partial, at least 1 verified "
            "claim, every cited SHA in the asked repository) or a correct refusal on an evidence-insufficient question. "
            "HTTP 200 alone is not success.", "",
            f"- Commit `{res['git_commit']}` (uncommitted Phase 11 code present: {res['git_dirty']}); chain {', '.join(res['chain'])}",
            f"- Stop reason: {res['stop_reason']}; wall time {res['wall_s']} s",
            f"- Groq tokens spent {b['groq_tokens_spent']} (budget {b['groq_budget']}); Cloudflare neurons this run {b['cf_neurons_used']} "
            f"(cap {b['cf_neuron_cap']} after {b['cf_neurons_used_earlier_today']} used earlier today of 10,000)", ""]


def engineering_vs_luck(rows: list[dict]) -> list[str]:
    ok = [r for r in rows if r["class"] == "success"]
    rescued = [r for r in ok if r.get("answered_by") not in (None, "groq_120b")]
    refused_wrongly = [r for r in rows if r["class"] == "wrong_refusal"]
    errs = [r for r in rows if r["class"] == "error"]
    first_try_groq = sum(1 for r in rows if r.get("tried") and r["tried"][0] == "groq_120b")
    load = sum(1 for r in rows for f in r.get("failures", []) if f["outcome"] == "failed")
    return ["## Engineering effect versus provider load and luck", "",
            f"- Engineering (chain routing): {len(rescued)} of {len(ok)} verified answers came from cf_120b or groq_20b. A Groq-only chain "
            f"would have had to answer these from groq_120b alone, which is limited to 8,000 tokens per minute. The chain, not a rate-limit "
            f"wait, produced them.",
            f"- Cooldown and preflight skips avoided calls to a throttled provider: see the skipped counts above.",
            f"- Provider load (not engineering): {load} real provider calls failed during the run; {len(errs)} questions ended in an HTTP error.",
            f"- Luck and model behaviour: wrong refusals on answerable questions ({len(refused_wrongly)} here) come from the answering "
            f"model's output and the verifier, not from routing. The routing numbers depend on that day's quota and traffic.",
            f"- Questions whose first real attempt went to groq_120b: {first_try_groq} of {len(rows)}.", ""]


def render_a(res: dict) -> str:
    sa = next((s for s in res["sessions"] if s["name"] == "A"), None)
    if sa is None:
        return "# Phase 11 sustained session\n\nSession A did not run.\n"
    rows = [r for r in res["rows"] if r["session"] == "A"]
    L = _head(res, "Phase 11 sustained session on the provider chain")
    L += ["## Session A", "",
          f"One app instance, one `shared_health()`, {sa['planned']} planned questions in sequence with no pacing (the next question "
          f"was sent as soon as the previous response returned), no fault injection. Wall time {sa['wall_s']} s. "
          f"Skipped: {sa['skipped'] or 'none'}.", ""]
    L += _summary_lines(sa["summary"])
    voice = [r for r in rows if r["mode"] == "voice"]
    L += ["", "## Voice and playback", ""]
    for r in voice:
        v = r.get("voice", {})
        L.append(f"- {r['qid']}: STT HTTP {v.get('stt_status')} in {v.get('stt_latency_s')} s; transcript matches intended text: "
                 f"{v.get('transcript_matches')}; answer {r.get('status')} by {r.get('answered_by')}; `/tts/stream`: {r.get('tts')}")
    if not voice:
        L.append("No voice question ran.")
    L += ["", "## Isolation", "",
          f"- Beacon questions run: {[r['qid'] for r in rows if r['repo'] == 'beacon']}; answers that cite another repository: "
          f"{[r['qid'] for r in rows if r.get('citations') and r.get('citations_in_asked_repo') is False] or 'none'} "
          f"(refusals carry no citations and are not counted); retrieved commits from another repository: "
          f"{[r['qid'] for r in rows if r.get('retrieved_other_repo')] or 'none'}", ""]
    L += engineering_vs_luck(rows)
    L += ["## Comparison with Phase 9", "", f"- {PHASE9}",
          f"- This session: {sa['summary']['successes']}/{sa['summary']['questions']} = {sa['summary']['success_rate']} with no pacing and a three-provider chain. "
          "The sessions differ in question set, pacing (Phase 9 used 10 to 30 s gaps), day and provider load, so the comparison is indicative, not controlled.", "",
          "## Per question", ""] + _table(rows)
    L += ["", "## Limits", "", "- One session, one day, one machine, fixture repositories only. Not a guarantee.",
          "- Groq tokens are provider-reported `usage`; Whisper audio is billed separately. Cloudflare neurons are the sum of `cf-ai-neurons` headers.", ""]
    return "\n".join(L)


def render_b(res: dict) -> str:
    bs = [s for s in res["sessions"] if s["name"] != "A"]
    if not bs:
        return "# Phase 11 judge-like sessions\n\nNo judge session ran.\n"
    rows = [r for r in res["rows"] if r["session"] != "A"]
    L = _head(res, "Phase 11 judge-like sessions on the provider chain")
    L += ["Each session is a fresh app instance: a new `TestClient`, `shared_health()` reset, a new temporary Chroma store with a re-ingest and "
          "new engines. Gaps of 0 to 5 s between questions (seeded) mimic a person reading the answer; they are not rate-limit pacing. "
          "In a real deployment provider health persists across judges in one backend process, so a fresh-app session here is a worst "
          "case (no learned cooldowns) or an approximation, not an exact replay.", "",
          "## Per session", "", "| session | seed | questions run | success | rate | answered by | p50 s | p95 s |", "|---|---|---|---|---|---|---|---|"]
    seeds = {n: sd for n, sd, _ in JUDGES}
    for s in bs:
        m = s["summary"]
        L.append(f"| {s['name']} | {seeds.get(s['name'])} | {m['questions']}/{s['planned']} | {m['successes']} | {m['success_rate']} | "
                 f"{m['answered_by']} | {m['latency_all']['p50_s']} | {m['latency_all']['p95_s']} |")
    tot = summarize(rows)
    n_skipped = sum(len(s["skipped"]) for s in bs)
    if n_skipped:
        L += ["", "## Incomplete run", "",
              f"The run stopped early: {res['stop_reason']}. {n_skipped} planned judge questions were NOT run (B2 and B3 are partial or empty). "
              "The run stops only when every provider is daily-exhausted or disabled, or when the groq_20b or Cloudflare budget guard trips. The success rates below cover only the questions that ran "
              "and must not be read as full 6-question session rates."]
    L += ["", "## Overall (all judge sessions)", ""] + _summary_lines(tot)
    for s in bs:
        L += ["", f"## Session {s['name']}", "", f"Wall time {s['wall_s']} s; skipped {s['skipped'] or 'none'}.", ""] + _summary_lines(s["summary"])
    L += [""] + engineering_vs_luck(rows)
    L += ["## Comparison with Phase 9", "", f"- {PHASE9}",
          f"- Judge sessions here: {tot['successes']}/{tot['questions']} = {tot['success_rate']}. Different question sets, fewer questions and short gaps; indicative only.", "",
          "## Per question", ""] + _table(rows)
    L += ["", "## Limits", "", "- Single samples on one machine and day. The question counts are small, so one failure moves a rate by 5 points or more.", ""]
    return "\n".join(L)


def split_json(res: dict) -> tuple[dict, dict]:
    keep = {k: v for k, v in res.items() if k not in ("sessions", "rows")}
    a = dict(keep, sessions=[s for s in res["sessions"] if s["name"] == "A"], rows=[r for r in res["rows"] if r["session"] == "A"])
    b = dict(keep, sessions=[s for s in res["sessions"] if s["name"] != "A"], rows=[r for r in res["rows"] if r["session"] != "A"])
    return a, b


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Phase 11 live sustained and judge-like sessions.")
    ap.add_argument("--list", action="store_true", help="print the plans and exit (no network)")
    ap.add_argument("--skip-a", action="store_true")
    ap.add_argument("--skip-b", action="store_true")
    ap.add_argument("--only", default="", help="comma list of judge sessions to run, e.g. B2,B3 (default: all)")
    ap.add_argument("--out-tag", default=None, help="write only the judge report to results/<tag>.json/.md; never touches the A or B1 files")
    ap.add_argument("--partial", default=None)
    ap.add_argument("--rerender", action="store_true", help="rebuild the .md files from the stored .json files (no network)")
    return ap.parse_args(argv)


def rerender() -> None:
    a = json.loads((RESULTS / f"{TAG_A}.json").read_text(encoding="utf-8"))
    b = json.loads((RESULTS / f"{TAG_B}.json").read_text(encoding="utf-8"))
    res = dict(a, sessions=a["sessions"] + b["sessions"], rows=a["rows"] + b["rows"])
    (RESULTS / f"{TAG_A}.md").write_text(render_a(res), encoding="utf-8")
    (RESULTS / f"{TAG_B}.md").write_text(render_b(res), encoding="utf-8")


def main(argv=None) -> None:
    ns = parse_args(argv)
    ns.only = {x.strip() for x in ns.only.split(",") if x.strip()}
    if ns.list:
        print("A:", [(i["qid"], i["mode"]) for i in plan_a()])
        for n, sd, q in JUDGES:
            print(n, sd, [(i["qid"], i["gap_s"]) for i in judge_plan(n, sd, q)])
        return
    if ns.rerender:
        rerender()
        return
    if ns.out_tag in (TAG_A, TAG_B):
        raise SystemExit("--out-tag must not reuse the existing A or B1 result names")
    RESULTS.mkdir(exist_ok=True)
    if ns.partial is None:
        ns.partial = str(RESULTS / "phase11_sessions.partial.json")
    res = run(ns)
    secrets = res.pop("_secrets", [])
    a, b = split_json(res)
    outputs = ((TAG_A, a, render_a(res)), (TAG_B, b, render_b(res)))
    if ns.out_tag:
        if ns.out_tag in (TAG_A, TAG_B):
            raise SystemExit("--out-tag must not reuse the existing A or B1 result names")
        outputs = ((ns.out_tag, b, render_b(res)),)
    for tag, data, md in outputs:
        (RESULTS / f"{tag}.json").write_text(rca.scrub(json.dumps(data, indent=1, ensure_ascii=False, default=str), secrets), encoding="utf-8")
        (RESULTS / f"{tag}.md").write_text(rca.scrub(md, secrets), encoding="utf-8")
    try:
        Path(ns.partial).unlink()
    except OSError:
        pass
    print("wrote", [t for t, _, _ in outputs], flush=True)


if __name__ == "__main__":
    main()
