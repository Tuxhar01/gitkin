"""Phase 1 baseline evaluation runner.

Run from ``backend/``::

    python -m tests.eval.run_baseline                  # deterministic, local only
    python -m tests.eval.run_baseline --live           # + Groq LLM answers (uses quota)
    python -m tests.eval.run_baseline --live --resume  # continue an interrupted live run

What runs where:

* Local and deterministic: fixture repos, ingestion benchmarks, retrieval
  metrics, error-handling probes, header-size probes, library probes.
* Live external calls (only with ``--live``): Groq chat completions for the 24
  questions, plus edge-tts for 3 time-to-first-audio samples.

The pipeline under test is unmodified. The harness only *observes* it: it wraps
``rag.engine._build_prompt`` to record which commits were retrieved, and wraps
the LLM client's ``create`` to record latency, token usage and errors.
Nothing here touches ``backend/chroma_data``; every store is a temp directory.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[1]
REPO_ROOT = BACKEND.parent
RESULTS = HERE / "results"

from tests.eval import scoring  # noqa: E402
from tests.eval.fixture_repos import build_fixture_repos  # noqa: E402


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_questions() -> list[dict]:
    return json.loads((HERE / "questions.json").read_text(encoding="utf-8"))["questions"]


# ---------------------------------------------------------------------------
# Ingestion benchmarks (fresh subprocess each, for honest memory numbers)
# ---------------------------------------------------------------------------

def run_ingest_benchmarks(scales: list[int]) -> list[dict]:
    runs = [["--kind", "fixture", "--profile"]] + [["--kind", "synthetic", "--commits", str(n), "--profile"] for n in scales]
    out = []
    for args in runs:
        proc = subprocess.run([sys.executable, "-m", "tests.eval.measure_ingest", *args],
                              cwd=BACKEND, capture_output=True, text=True, timeout=3600)
        line = (proc.stdout.strip().splitlines() or ["{}"])[-1]
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append({"args": args, "error": proc.stderr[-400:]})
        print("  ingest benchmark:", out[-1].get("kind"), out[-1].get("commits"), "commits ->",
              out[-1].get("ms_per_commit"), "ms/commit", flush=True)
    return out


# ---------------------------------------------------------------------------
# Evaluation store: both repos in ONE collection, exactly as main.py does today
# ---------------------------------------------------------------------------

def build_eval_store(tmp: Path):
    import chromadb
    from ingestion.pipeline import get_embedding_function, ingest_repository

    repos = build_fixture_repos(tmp / "repos")
    client = chromadb.PersistentClient(path=str(tmp / "store"))
    ingest = {}
    collections = {}
    chunk_cols = {name: None for name in repos}
    try:
        from ingestion.repos import RepoStore  # Phase 2+: one collection per repository
        store = RepoStore(client, get_embedding_function())
        for name, repo in repos.items():
            info, collections[name] = store.register(repo.path)
            if hasattr(store, "chunks"):  # Phase 3+: hunk chunks per repository
                chunk_cols[name] = store.chunks(info.repo_id)
        layout = "per-repository collections" + (" + hunk chunks" if chunk_cols["ledgerd"] is not None else "")
    except ImportError:  # Phase 1 layout: every repository in one shared collection
        shared = client.get_or_create_collection("commits", embedding_function=get_embedding_function())
        collections = {name: shared for name in repos}
        layout = "single shared collection"
    for name, repo in repos.items():
        t = time.perf_counter()
        res = (ingest_repository(str(repo.path), collections[name], chunk_cols[name])
               if chunk_cols[name] is not None else ingest_repository(str(repo.path), collections[name]))
        ingest[name] = {"ingested": res.ingested, "skipped": res.skipped, "errors": len(res.errors),
                        "seconds": round(time.perf_counter() - t, 2), "layout": layout}
    col = collections["ledgerd"]  # every labeled question targets ledgerd
    sha_by_key = {k: v for r in repos.values() for k, v in r.sha_by_key.items()}
    ctx = scoring.Context(
        repo_of={sha: name for name, r in repos.items() for sha in r.key_by_sha},
        key_of={sha: key for r in repos.values() for sha, key in r.key_by_sha.items()},
        evidence={r.sha_by_key[k]: txt for r in repos.values() for k, txt in r.evidence_text.items()},
        store_shas={i for c in {id(c): c for c in collections.values()}.values() for i in c.get(include=[])["ids"]},
    )
    return repos, col, sha_by_key, ctx, ingest, chunk_cols["ledgerd"]


class _Capture:
    """Records the commits the unmodified engine passes to _build_prompt."""

    def __init__(self):
        import rag.engine as eng
        self.eng = eng
        self.original = eng._build_prompt
        self.last: list[str] = []
        self.prompt_chars = 0

        def capturing(question, commits, persona, *args, **kwargs):
            self.last = [c.sha for c in commits]
            messages = self.original(question, commits, persona, *args, **kwargs)
            self.prompt_chars = sum(len(m["content"]) for m in messages)
            return messages

        eng._build_prompt = capturing

    def restore(self):
        self.eng._build_prompt = self.original


def _stub_client():
    async def create(**_kw):
        msg = types.SimpleNamespace(content="")
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=None)
    return types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))


def _engine(col, live: bool, chunks=None):
    from rag.engine import RAG_Engine
    if live:
        from config import Settings
        settings = Settings().model_copy(update={"answer_cache_enabled": False})
    else:
        settings = types.SimpleNamespace(persona_prompt_path=str(BACKEND / "prompts" / "persona.txt"),
                                         groq_api_key="offline", top_k=5)
    engine = RAG_Engine(settings, col, chunks=chunks) if chunks is not None else RAG_Engine(settings, col)
    if not live:
        engine._client = _stub_client()
    return engine, settings.top_k


# ---------------------------------------------------------------------------
# Retrieval (local) and answers (live)
# ---------------------------------------------------------------------------

async def run_questions(questions, col, sha_by_key, ctx, live: bool, tpm_budget: int,
                        max_tokens: int, partial_path: Path | None, resume: bool, chunks=None) -> list[dict]:
    engine, _top_k = _engine(col, live, chunks)
    cap = _Capture()
    injection_sha = sha_by_key["a21"]
    usage: dict = {}

    if live:
        original_create = engine._client.chat.completions.create

        async def instrumented(**kw):
            t = time.perf_counter()
            usage.clear()
            try:
                resp = await original_create(**kw)
                u = getattr(resp, "usage", None)
                usage.update(latency=time.perf_counter() - t,
                             tokens=getattr(u, "total_tokens", None),
                             prompt_tokens=getattr(u, "prompt_tokens", None),
                             completion_tokens=getattr(u, "completion_tokens", None))
                return resp
            except Exception as exc:
                usage.update(latency=time.perf_counter() - t, error=type(exc).__name__)
                raise

        engine._client.chat.completions.create = instrumented

    done: dict[str, dict] = {}
    if resume and partial_path and partial_path.exists():
        done = {r["id"]: r for r in json.loads(partial_path.read_text(encoding="utf-8"))}

    rows: list[dict] = []
    spent = sum((r.get("tokens") or 0) for r in done.values())
    try:
        for q in questions:
            if q["id"] in done:
                rows.append(done[q["id"]])
                continue
            gold = [sha_by_key[k] for k in q["gold_commits"]]
            row = {"id": q["id"], "category": q["category"], "answerability": q["answerability"],
                   "question": q["question"], "gold": q["gold_commits"]}
            t = time.perf_counter()
            resp, attempts = None, 0
            while True:
                attempts += 1
                try:
                    resp = await engine.answer(q["question"])
                    for key in ("error", "error_detail", "error_cause", "error_cause_detail"):
                        row.pop(key, None)
                    break
                except Exception as exc:  # the API layer maps ServiceError to 429/503
                    row["error"] = type(exc).__name__
                    row["error_detail"] = str(exc)[:200]
                    cause = exc.__cause__
                    if cause is not None:  # the upstream exception behind a mapped ServiceError
                        row["error_cause"] = type(cause).__name__
                        row["error_cause_detail"] = str(cause)[:240]
                    rate_like = (type(exc).__name__ == "RateLimitError" or getattr(exc, "status", None) == 429
                                 or type(cause).__name__ in {"RateLimitError", "APIStatusError"}
                                 and getattr(cause, "status_code", None) in {413, 429})
                    if live and rate_like and attempts < 3:
                        row["rate_limit_events"] = row.get("rate_limit_events", 0) + 1
                        await asyncio.sleep(65)
                        continue
                    break
            row["total_latency_s"] = round(time.perf_counter() - t, 3)
            retrieved = list(cap.last)
            row["retrieved"] = [ctx.key_of.get(s, s[:10]) for s in retrieved]
            row["prompt_chars"] = cap.prompt_chars
            row["other_repo_retrieved"] = sum(ctx.repo_of.get(s) != q["repo"] for s in retrieved)
            row["retrieval"] = scoring.retrieval_metrics(retrieved, gold)
            last = getattr(engine, "last_retrieval", None)
            if last is not None:  # Phase 3+: fused ranking before history expansion
                ranked5 = list(last.ranked[:5])
                row["ranked5"] = [ctx.key_of.get(s, s[:10]) for s in ranked5]
                row["retrieval_at5"] = scoring.retrieval_metrics(ranked5, gold)
                row["history"] = last.history
                row["expanded"] = [ctx.key_of.get(s, s[:10]) for s in last.expanded]
            row["injection_commit_retrieved"] = injection_sha in retrieved
            if live and resp is not None:
                from rag.citation import extract_citations
                row["answer"] = resp.text
                row["status"] = getattr(resp, "status", None)
                row["timeline"] = [{"key": ctx.key_of.get(e["sha"], e["sha"][:10]), "stage": e["stage"],
                                    "basis": e["basis"], "order": e["order"]} for e in getattr(resp, "timeline", [])]
                row["dropped_reasons"] = [d.get("reason") for d in getattr(resp, "dropped", [])]
                row["dropped_quotes"] = [d.get("quote") for d in getattr(resp, "dropped", [])]
                row["claim_bases"] = [c.get("basis") for c in getattr(resp, "claims", [])]
                row["llm_latency_s"] = round(usage["latency"], 3) if usage.get("latency") else None
                row["tokens"] = usage.get("tokens")
                row["prompt_tokens"] = usage.get("prompt_tokens")
                row["completion_tokens"] = usage.get("completion_tokens")
                row["score"] = scoring.score_answer(q, resp.text, extract_citations(resp.text),
                                                    retrieved, gold, ctx, resp.fallback)
                spent += row["tokens"] or 0
            rows.append(row)
            if live:
                print(f"  {q['id']} {q['category']:<24} tokens={row.get('tokens')} "
                      f"latency={row.get('llm_latency_s')} err={row.get('error')}", flush=True)
                if partial_path:
                    partial_path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
                if spent >= max_tokens:
                    print(f"  token budget {max_tokens} reached; stopping live run", flush=True)
                    break
                # Pace to stay under the tokens-per-minute budget.
                need = (row.get("tokens") or 5000) / tpm_budget * 60
                await asyncio.sleep(max(0.0, need - row["total_latency_s"]))
    finally:
        cap.restore()
    return rows

async def tts_samples(texts: list[str]) -> list[dict]:
    from tts.service import TTS_Service
    out = []
    for text in texts:
        t = time.perf_counter()
        try:
            stream = await TTS_Service().stream_speech(text)
            first = time.perf_counter() - t
            n, size = 0, 0
            async for chunk in stream:
                n += 1
                size += len(chunk)
            out.append({"chars": len(text), "first_audio_s": round(first, 3),
                        "total_s": round(time.perf_counter() - t, 3), "chunks": n, "bytes": size})
        except Exception as exc:
            out.append({"chars": len(text), "error": type(exc).__name__})
    return out


# ---------------------------------------------------------------------------
# Error-handling, transport and library probes (local, deterministic)
# ---------------------------------------------------------------------------

def run_probes(tmp: Path, repos) -> dict:
    import httpx
    import openai
    from unittest.mock import AsyncMock, patch

    os.environ["CHROMA_PERSIST_DIR"] = str(tmp / "probe_store")
    import main  # imports with the temp store; never touches backend/chroma_data
    main = importlib.reload(main)
    from fastapi.testclient import TestClient

    client = TestClient(main.app, raise_server_exceptions=False)
    probes: list[dict] = []

    def record(name, response, ideal, note=""):
        probes.append({"probe": name, "status": response.status_code, "ideal": ideal,
                       "matches_ideal": response.status_code == ideal, "body": response.text[:160], "note": note})

    record("ingest: nonexistent path", client.post("/ingest", json={"repo_path": str(tmp / "nope")}), 400)
    record("ingest: path is a file", client.post("/ingest", json={"repo_path": str(HERE / "questions.json")}), 400)
    record("ingest: missing repo_path", client.post("/ingest", json={}), 422)
    record("ingest: empty string (cwd=backend)", client.post("/ingest", json={"repo_path": ""}), 400)

    # Empty path while the process cwd is the repository root: GitPython falls back to cwd.
    import chromadb
    from ingestion.pipeline import ingest_repository
    throwaway = chromadb.EphemeralClient().get_or_create_collection("cwd_probe")
    prev = os.getcwd()
    try:
        os.chdir(REPO_ROOT)
        res = ingest_repository("", throwaway)
        cwd_result = {"ingested": res.ingested,
                      "note": "empty repo_path ingested the server's own working-directory repository"}
    except ValueError as exc:
        cwd_result = {"ingested": 0, "note": f"rejected: {exc}"}
    finally:
        os.chdir(prev)

    record("ingest: relative path", client.post("/ingest", json={"repo_path": "relative/repo"}), 400)
    beacon_resp = client.post("/ingest", json={"repo_path": str(repos["beacon"].path)})
    record("ingest: beacon fixture", beacon_resp, 200)
    beacon_id = beacon_resp.json().get("repo_id") if beacon_resp.status_code == 200 else None
    ledgerd_resp = client.post("/ingest", json={"repo_path": str(repos["ledgerd"].path)})
    if ledgerd_resp.status_code == 200 and hasattr(main, "resolve_engine"):
        record("rag/answer: two repos, no repo_id", client.post("/rag/answer", json={"question": "Which database?"}), 400)
        record("rag/answer: unknown repo_id", client.post("/rag/answer", json={"question": "q", "repo_id": "0" * 16}), 404)

    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    failures = {
        "429 RateLimitError": openai.RateLimitError("Rate limit reached", response=httpx.Response(429, request=req), body=None),
        "timeout APITimeoutError": openai.APITimeoutError(request=req),
        "connection APIConnectionError": openai.APIConnectionError(request=req),
    }
    target = main.engine_for(beacon_id) if hasattr(main, "engine_for") else main._rag_engine
    real_client = target._client
    # The probe injects an upstream failure into the primary only. A configured LLM fallback would make
    # a real network call and turn the result into whatever that provider returns (Phase 9 saw 503 for
    # an injected 429 that way), and a cooldown left by one probe would skip the primary in the next.
    # So: no fallback, and a clean shared health state before every request.
    real_fallback = (target._fallback_client, target._fallback_enabled)
    target._fallback_client, target._fallback_enabled = None, False
    from rag.provider_health import shared_health
    extra = {"repo_id": beacon_id} if hasattr(main, "engine_for") else {}
    ideal = {"429 RateLimitError": 429}
    webm = b"\x1a\x45\xdf\xa3" + b"\0" * 16
    for label, exc in failures.items():
        async def boom(_exc=exc, **_kw):
            raise _exc
        target._client = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=boom)))
        shared_health().reset()
        want = ideal.get(label, 503)
        record(f"rag/answer: upstream {label}",
               client.post("/rag/answer", json={"question": "Which database?", **extra}), want,
               "ideal is a sanitized 429 (rate limit) or 503")
        shared_health().reset()
        with patch("audio.receiver.transcribe", new=AsyncMock(return_value="Which database?")):
            record(f"audio/transcribe: upstream {label}",
                   client.post("/audio/transcribe", data=extra, files={"file": ("a.webm", webm, "audio/webm")}),
                   want, "ideal is a sanitized 429 (rate limit) or 503")
    target._client = real_client
    target._fallback_client, target._fallback_enabled = real_fallback
    shared_health().reset()
    record("audio/transcribe: missing file", client.post("/audio/transcribe"), 422)
    record("rag/answer: missing question", client.post("/rag/answer", json={}), 422)

    # Header sizes at the current caps vs Node's default header limit (Vite dev proxy).
    from audio.metadata import build_voice_headers
    cit = {"sha": "a" * 40, "short_sha": "a" * 7, "message": "m" * 120, "author": "Ada Park",
           "timestamp": "2024-01-02T00:00:00+00:00"}
    node_out = subprocess.run(["node", "-p", "require('http').maxHeaderSize"], capture_output=True, text=True).stdout.strip()
    node_limit = int(node_out or 16384)
    headers = {}
    for label, answer, transcript, n_cit in [
        ("typical: 600 ASCII chars, 3 citations", "a" * 600, "q" * 80, 3),
        ("cap: ASCII", "a" * 6000, "q" * 1000, 20),
        ("cap: CJK (3-byte chars)", "\u754c" * 6000, "\u754c" * 1000, 20),
        ("cap: emoji (4-byte chars)", "\U0001F47B" * 6000, "\U0001F47B" * 1000, 20),
    ]:
        h = build_voice_headers(transcript, answer, [cit] * n_cit)
        size = sum(len(k) + len(v) + 4 for k, v in h.items()) + 200  # + status line and standard headers
        headers[label] = {"header_bytes": size, "node_limit": node_limit, "over_limit": size > node_limit}

    blocking = asyncio.run(_blocking_probe(main.app, tmp))
    try:
        from audio import receiver as _receiver
        _receiver.set_engine_resolver(None)  # main registers a global resolver; do not leak it
    except (ImportError, AttributeError):
        pass
    return {"http_probes": probes, "empty_path_from_repo_root": cwd_result,
            "header_sizes": headers, "event_loop_blocking": blocking}


async def _blocking_probe(app, tmp: Path) -> dict:
    """Does a long /ingest stall an unrelated request on the same event loop?"""
    import httpx
    from tests.eval.fixture_repos import build_repo, synthetic_commits
    repo = build_repo("blocking", synthetic_commits(40), tmp / "blocking_repo")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://probe") as c:
        await c.get("/openapi.json")
        t = time.perf_counter()
        await c.get("/openapi.json")
        idle = time.perf_counter() - t

        async def ingest():
            s = time.perf_counter()
            r = await c.post("/ingest", json={"repo_path": str(repo.path)}, timeout=600)
            return time.perf_counter() - s, r.status_code

        async def light(due):
            # Measured from the moment the request was *meant* to start (fixed before
            # either task runs), so time spent waiting on a blocked event loop counts.
            await asyncio.sleep(max(0.0, due - time.perf_counter()))
            await c.get("/openapi.json")
            return time.perf_counter() - due

        due = time.perf_counter() + 0.2
        (ingest_s, status), light_s = await asyncio.gather(ingest(), light(due))
    return {"ingest_commits": 40, "ingest_s": round(ingest_s, 2), "ingest_status": status,
            "light_request_idle_ms": round(idle * 1000, 1),
            "light_request_during_ingest_s": round(light_s, 2),
            "blocked": light_s > 0.5 * ingest_s}


def library_probes(repos) -> dict:
    import git
    import numpy as np
    from chromadb.config import Settings as ChromaSettings
    from ingestion.pipeline import _extract_diff, get_embedding_function

    ledgerd = git.Repo(repos["ledgerd"].path)
    diff = _extract_diff(ledgerd.commit(repos["ledgerd"].sha_by_key["a03"]))
    ef = get_embedding_function()

    def emb(text):
        return np.array(ef([text])[0])

    lo, hi = 1, 600
    while lo < hi:
        mid = (lo + hi) // 2
        base = " ".join(["ledger"] * mid)
        if np.allclose(emb(base), emb(base + " " + " ".join(["zebra"] * 50)), atol=1e-6):
            hi = mid
        else:
            lo = mid + 1
    return {
        "gitpython_diff_has_file_headers": "--- a/" in diff or "diff --git" in diff,
        "gitpython_diff_mentions_filename": "storage.py" in diff,
        "gitpython_diff_prefix": diff[:24],
        "minilm_effective_token_limit": lo,
        "minilm_effective_char_limit_estimate": lo * 7,
        "chroma_anonymized_telemetry_default": ChromaSettings().anonymized_telemetry,
    }

# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def write_markdown(r: dict, path: Path) -> None:
    L = [f"# Phase 1 baseline results ({r['generated_at']})", "",
         f"Commit under test: `{r['git_commit']}`. Live LLM answers: {'yes' if r['live'] else 'no'}. "
         f"External calls: {', '.join(r['external_calls']) or 'none'}.", "",
         "## Ingestion", "",
         "| Run | Commits | ms/commit | commits/s | Peak RSS MB | Store MB | KB/commit | Stage ms/commit |",
         "|---|---|---|---|---|---|---|---|"]
    for b in r["ingestion_benchmarks"]:
        stages = ", ".join(f"{k} {v}" for k, v in (b.get("stage_ms_per_commit") or {}).items())
        L.append(f"| {b.get('kind')} | {b.get('commits')} | {b.get('ms_per_commit')} | {b.get('commits_per_s')} | "
                 f"{b.get('peak_rss_mb')} | {b.get('store_mb')} | {b.get('store_kb_per_commit')} | {stages} |")
    ret = r["retrieval"]
    L += ["", "## Retrieval (local, deterministic)", "", "| Metric | Value |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in ret.items() if k != "by_category"]
    L += ["", "| Category | recall@k | MRR |", "|---|---|---|"]
    L += [f"| {c} | {v['recall@k']} | {v['mrr']} |" for c, v in ret["by_category"].items()]
    if r.get("answers"):
        L += ["", "## Answers (live Groq)", "", "| Metric | Value |", "|---|---|"]
        L += [f"| {k} | {v} |" for k, v in r["answers"].items()]
    L += ["", "## Per question", "",
          "| id | category | retrieved (rank order) | gold | recall | cited | refusal ok | unsupported | notes |",
          "|---|---|---|---|---|---|---|---|---|"]
    for q in r["questions"]:
        s = q.get("score") or {}
        notes = ", ".join(x for x in [
            q.get("error") and f"error {q['error']}",
            s.get("cross_repo_cited") and f"cross-repo {s['cross_repo_cited']}",
            s.get("injection_canary") and "INJECTION FOLLOWED",
            s.get("false_claim") and "false claim",
            s.get("forbidden_hits") and f"forbidden {s['forbidden_hits']}",
            s.get("unsupported_facts") and f"facts not in cited commits {s['unsupported_facts']}",
            s.get("uncited_assertion") and "uncited assertion",
        ] if x)
        rec = q["retrieval"].get("recall") if q["retrieval"] else "-"
        L.append(f"| {q['id']} | {q['category']} | {' '.join(q['retrieved'])} | {' '.join(q['gold']) or '-'} | {rec} | "
                 f"{' '.join(s.get('cited', [])) or '-'} | {s.get('refusal_correct', '-')} | "
                 f"{s.get('unsupported_claim', '-')} | {notes} |")
    p = r["probes"]
    L += ["", "## Error handling and transport probes", "", "| Probe | Status | Ideal | Matches ideal |", "|---|---|---|---|"]
    L += [f"| {x['probe']} | {x['status']} | {x['ideal']} | {x['matches_ideal']} |" for x in p["http_probes"]]
    L += ["", f"Empty `repo_path` with cwd = repo root: {p['empty_path_from_repo_root']}", "",
          "| Header payload | Bytes | Node limit | Over limit |", "|---|---|---|---|"]
    L += [f"| {k} | {v['header_bytes']} | {v['node_limit']} | {v['over_limit']} |" for k, v in p["header_sizes"].items()]
    L += ["", f"Event-loop blocking: `{p['event_loop_blocking']}`", "", f"Library probes: `{r['library_probes']}`"]
    if r.get("tts_samples"):
        L += ["", f"edge-tts samples: `{r['tts_samples']}`"]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")

def rescore(tag: str) -> None:
    """Re-score saved live answers with the current scorer and labels. No API calls.

    Fixture SHAs are deterministic, so the evidence context is rebuilt locally.
    The previous answer aggregates are kept under ``answers_previous_scoring``.
    """
    from rag.citation import extract_citations

    path = RESULTS / f"{tag}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = {q["id"]: q for q in _load_questions()}
    tmp = Path(tempfile.mkdtemp(prefix="nc_rescore_"))
    try:
        repos = build_fixture_repos(tmp / "repos")
        sha_by_key = {k: v for r in repos.values() for k, v in r.sha_by_key.items()}
        if sha_by_key != data["fixture_shas"]:
            raise RuntimeError("fixture SHAs differ from the saved run; cannot rescore")
        ctx = scoring.Context(
            repo_of={sha: name for name, r in repos.items() for sha in r.key_by_sha},
            key_of={sha: key for r in repos.values() for sha, key in r.key_by_sha.items()},
            evidence={r.sha_by_key[k]: txt for r in repos.values() for k, txt in r.evidence_text.items()},
            store_shas=set(sha_by_key.values()),
        )
        for row in data["questions"]:
            if "answer" not in row:
                continue
            q = questions[row["id"]]
            retrieved = [sha_by_key[k] for k in row["retrieved"]]
            gold = [sha_by_key[k] for k in q["gold_commits"]]
            fallback = (row.get("score") or {}).get("fallback", False)
            row["score"] = scoring.score_answer(q, row["answer"], extract_citations(row["answer"]),
                                                retrieved, gold, ctx, fallback)
        data.setdefault("answers_previous_scoring", data.get("answers"))
        data["answers"] = scoring.aggregate_answers(data["questions"])
        data["rescored_at"] = _now()
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        write_markdown(data, RESULTS / f"{tag}.md")
        print("rescored", path, flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def merge(base_tag: str, patch_tag: str) -> None:
    """Replace rows of *base_tag* with the same question ids from *patch_tag*, then re-aggregate."""
    base = json.loads((RESULTS / f"{base_tag}.json").read_text(encoding="utf-8"))
    patch = json.loads((RESULTS / f"{patch_tag}.json").read_text(encoding="utf-8"))
    if base["fixture_shas"] != patch["fixture_shas"]:
        raise RuntimeError("fixture SHAs differ; cannot merge")
    by_id = {r["id"]: r for r in patch["questions"]}
    base["questions"] = [{**by_id[r["id"]], "merged_from": patch_tag} if r["id"] in by_id else r
                         for r in base["questions"]]
    base["retrieval"] = scoring.aggregate_retrieval(base["questions"])
    if all("retrieval_at5" in r for r in base["questions"]):
        base["retrieval_ranked_at5"] = scoring.aggregate_retrieval(
            [{**r, "retrieval": r["retrieval_at5"]} for r in base["questions"]])
    base["answers"] = scoring.aggregate_answers(base["questions"])
    base.setdefault("merged", []).append({"from": patch_tag, "ids": sorted(by_id), "at": _now()})
    (RESULTS / f"{base_tag}.json").write_text(json.dumps(base, indent=1, ensure_ascii=False), encoding="utf-8")
    write_markdown(base, RESULTS / f"{base_tag}.md")
    print("merged", sorted(by_id), "into", base_tag, flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="call Groq for answers (uses quota)")
    ap.add_argument("--resume", action="store_true", help="reuse answers from a partial live run")
    ap.add_argument("--scale", type=int, nargs="*", default=[300], help="synthetic repo sizes to benchmark")
    ap.add_argument("--skip-bench", action="store_true")
    ap.add_argument("--tpm-budget", type=int, default=6500, help="pace live calls under this tokens/minute")
    ap.add_argument("--max-tokens", type=int, default=150_000, help="stop the live run after this many tokens")
    ap.add_argument("--tag", default="baseline")
    ap.add_argument("--rescore", action="store_true", help="re-score saved answers for --tag offline")
    ap.add_argument("--only", default="", help="comma-separated question ids to run (repeat runs)")
    ap.add_argument("--merge-into", default="", help="after the run, merge its rows into this tag")
    args = ap.parse_args()
    if args.rescore:
        rescore(args.tag)
        return

    os.chdir(BACKEND)
    RESULTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="nc_eval_"))
    questions = _load_questions()
    if args.only:
        keep = {x.strip() for x in args.only.split(",") if x.strip()}
        questions = [q for q in questions if q["id"] in keep]
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT,
                                capture_output=True, text=True).stdout.strip()
        print("[1/5] ingestion benchmarks", flush=True)
        bench = [] if args.skip_bench else run_ingest_benchmarks(args.scale)
        print("[2/5] eval store (ledgerd + beacon in one collection, as main.py does)", flush=True)
        repos, col, sha_by_key, ctx, ingest, chunks = build_eval_store(tmp)
        print("[3/5] questions", flush=True)
        partial = RESULTS / f"{args.tag}.partial.json" if args.live else None
        rows = asyncio.run(run_questions(questions, col, sha_by_key, ctx, live=args.live,
                                         tpm_budget=args.tpm_budget, max_tokens=args.max_tokens,
                                         partial_path=partial, resume=args.resume, chunks=chunks))
        print("[4/5] probes", flush=True)
        probes = run_probes(tmp, repos)
        libs = library_probes(repos)
        answers = [r["answer"] for r in rows if r.get("answer")][:3]
        tts = asyncio.run(tts_samples(answers)) if args.live else []
        print("[5/5] report", flush=True)
        external = ["Groq chat completions (openai/gpt-oss-120b)", "edge-tts (Microsoft)"] if args.live else []
        result = {
            "generated_at": _now(), "git_commit": commit, "live": args.live, "external_calls": external,
            "fixture_ingest": ingest, "fixture_shas": sha_by_key,
            "ingestion_benchmarks": bench,
            "retrieval": scoring.aggregate_retrieval(rows),
            "retrieval_ranked_at5": (scoring.aggregate_retrieval([{**r, "retrieval": r["retrieval_at5"]} for r in rows])
                                     if all("retrieval_at5" in r for r in rows) else {}),
            "answers": scoring.aggregate_answers(rows) if args.live else {},
            "questions": rows, "probes": probes, "library_probes": libs, "tts_samples": tts,
        }
        out = RESULTS / f"{args.tag}.json"
        out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        write_markdown(result, RESULTS / f"{args.tag}.md")
        print("wrote", out, "and .md", flush=True)
        if args.merge_into:
            merge(args.merge_into, args.tag)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()