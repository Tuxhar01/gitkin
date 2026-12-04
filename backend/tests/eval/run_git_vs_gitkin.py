"""Git-vs-GitKin benchmark (final validation sprint). Manual live tool, never collected by pytest.

Run from backend/:  python -m tests.eval.run_git_vs_gitkin --clone <pinned itsdangerous clone>
Production provider config from backend/.env (LLM_PROVIDERS chain), answer cache forced off,
temp ChromaDB (never backend/chroma_data). Exactly one engine.answer call per question, no extra retries.
"""
from __future__ import annotations

import argparse, asyncio, json, logging, shutil, tempfile, time
from pathlib import Path

from tests.eval.run_baseline import BACKEND, RESULTS
from tests.eval.run_real_repo import check_sha, git, quote_in_commit

REF = RESULTS / "benchmark_git_vs_gitkin_reference.json"


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO); self.lines: list[str] = []
    def emit(self, record):
        msg = record.getMessage()
        if msg.startswith(("llm_call", "llm_chain", "llm_provider_disabled", "preflight")):
            self.lines.append(msg)


async def run(ns) -> dict:
    import chromadb
    from config import Settings
    from ingestion.pipeline import get_embedding_function, ingest_repository
    from ingestion.repos import RepoStore
    from rag.engine import RAG_Engine
    from rag.provider_health import ProviderHealth

    ref = json.loads(REF.read_text(encoding="utf-8"))
    clone = ns.clone
    head = git(clone, "rev-parse", "HEAD")[1].strip()
    if head != ref["head_sha"]:
        raise SystemExit(f"clone HEAD {head} is not the pinned {ref['head_sha']}")
    settings = Settings().model_copy(update={"answer_cache_enabled": False})
    out: dict = {"repo": ref["repo"], "head_sha": head, "commit_count": int(git(clone, "rev-list", "--count", "HEAD")[1]),
                 "providers": settings.llm_providers, "answer_cache": False, "request_deadline_s": settings.llm_request_deadline_s,
                 "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    cap = Capture()
    for name in ("rag.engine", "gitkin.providers", "rag.provider_health"):
        lg = logging.getLogger(name); lg.setLevel(logging.INFO); lg.addHandler(cap)
    tmp = Path(tempfile.mkdtemp(prefix="gitkin_bench_store_"))
    try:
        client = chromadb.PersistentClient(path=str(tmp))
        store = RepoStore(client, get_embedding_function())
        info, col = store.register(clone)
        chunks = store.chunks(info.repo_id)
        t = time.perf_counter()
        ing = ingest_repository(clone, col, chunks)
        out["indexing"] = {"seconds": round(time.perf_counter() - t, 1), "ingested": ing.ingested, "errors": len(ing.errors),
                           "commit_docs": col.count(), "chunks": chunks.count()}
        print("indexed", out["indexing"], flush=True)
        health = ProviderHealth()   # one shared health object, as in a running server
        rows = []
        for q in ref["questions"]:
            engine = RAG_Engine(settings, col, chunks=chunks, health=health)
            cap.lines.clear()
            row: dict = {"id": q["id"], "category": q["category"], "question": q["question"]}
            t = time.perf_counter()
            try:
                resp = await engine.answer(q["question"])
            except Exception as exc:   # recorded, not retried
                row.update(error=type(exc).__name__, error_status=getattr(exc, "status", None),
                           latency_s=round(time.perf_counter() - t, 2), provider_log=list(cap.lines))
                rows.append(row); print(q["id"], "ERROR", row["error"], row["error_status"], flush=True)
                await asyncio.sleep(ns.pause); continue
            row["latency_s"] = round(time.perf_counter() - t, 2)
            row["status"] = resp.status
            row["answer"] = resp.text
            row["verified_claims"] = [{"text": c.get("text"), "basis": c.get("basis"), "commits": c.get("commits"), "quote": c.get("quote")} for c in resp.claims]
            row["dropped"] = [{"reason": d.get("reason"), "text": d.get("text")} for d in resp.dropped]
            row["unknowns"] = list(getattr(resp, "unknowns", None) or [])
            cited = [check_sha(clone, s) for s in dict.fromkeys(resp.cited_shas)]
            row["cited"] = [{"short": (c["full"] or c["sha"])[:7], "exists": c["exists"]} for c in cited]
            short = {c["short"] for c in row["cited"]}
            expanded = set(short)
            for s in short:
                expanded.update(ref["aliases"].get(s, []))
            gold = set(q["gold"])
            row["gold_covered"] = sorted(gold & expanded)
            row["gold_coverage"] = round(len(gold & expanded) / len(gold), 3) if gold else None
            row["cited_outside_gold"] = sorted(s for s in short if s not in gold and s not in q["acceptable_extra"])
            row["quote_checks"] = []
            for c in resp.claims:
                for s in c.get("commits") or []:
                    full = check_sha(clone, s)["full"]
                    row["quote_checks"].append({"sha": (full or s)[:7], "quote_in_commit": quote_in_commit(clone, full, c.get("quote") or "")})
            row["provider_log"] = list(cap.lines)
            rows.append(row)
            print(q["id"], row["status"], f"{row['latency_s']}s", "cov", row["gold_coverage"], "cited", sorted(short), flush=True)
            await asyncio.sleep(ns.pause)
        out["questions"] = rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main() -> None:
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("--clone", required=True)
    ap.add_argument("--pause", type=float, default=8.0, help="seconds between questions (free-tier token windows)")
    ap.add_argument("--out", default="benchmark_git_vs_gitkin_raw.json")
    ns = ap.parse_args()
    os.chdir(BACKEND)
    res = asyncio.run(run(ns))
    (RESULTS / ns.out).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print("wrote", ns.out, flush=True)


if __name__ == "__main__":
    main()