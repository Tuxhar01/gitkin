"""Phase 8 task 49: live evaluation on a real public repository (Groq primary only).

Run from ``backend/``:  python -m tests.eval.run_real_repo --clone <dir> --url <url>
Uses a temp ChromaDB directory (never backend/chroma_data), local MiniLM embeddings,
and settings with the fallback key cleared.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from tests.eval.run_baseline import RESULTS

QUESTIONS = [
    "Why was the default SHA-512 fallback signer removed?",
    "Why was jws deprecated?",
    "Why was simplejson support removed?",
    "What was fixed about OverflowError in timed unsign on 32-bit systems?",
    "Why did itsdangerous add a Redis-backed session store?",  # unanswerable
]


def git(clone: str, *args: str) -> tuple[int, str]:
    p = subprocess.run(["git", "-C", clone, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def check_sha(clone: str, sha: str) -> dict:
    rc, out = git(clone, "rev-parse", "--verify", "--quiet", sha + "^{commit}")
    full = out.strip() if rc == 0 else None
    exists = bool(full) and git(clone, "cat-file", "-e", full)[0] == 0
    return {"sha": sha, "full": full, "exists": exists}


def quote_in_commit(clone: str, full: str | None, quote: str) -> bool | None:
    if not full or not quote:
        return None
    _, text = git(clone, "show", "--format=%B", full)
    q = norm(quote)
    if q in norm(text):
        return True
    # tolerate diff markers (+/-/space prefixes) per line
    stripped = "\n".join(l[1:] if l[:1] in "+- " else l for l in text.splitlines())
    return q in norm(stripped)


async def main_async(ns) -> dict:
    import os
    import chromadb
    from config import Settings
    from ingestion.pipeline import get_embedding_function, ingest_repository
    from ingestion.repos import RepoStore
    from rag.engine import RAG_Engine
    from rag.provider_health import ProviderHealth
    from tests.eval.run_provider_compare import Meter

    clone = ns.clone
    rc, head = git(clone, "rev-parse", "HEAD")
    _, count = git(clone, "rev-list", "--count", "HEAD")
    result: dict = {"repo_url": ns.url, "head_sha": head.strip(), "commit_count": int(count),
                    "ingested_window": "full history reachable from HEAD (no limit)"}
    tmp = Path(tempfile.mkdtemp(prefix="gitkin_realstore_"))
    result["persist_dir"] = "temp dir under %TEMP% (removed afterwards)"
    try:
        client = chromadb.PersistentClient(path=str(tmp))
        store = RepoStore(client, get_embedding_function())
        info, col = store.register(clone)
        chunks = store.chunks(info.repo_id)
        t = time.perf_counter()
        ing = ingest_repository(clone, col, chunks)
        secs = time.perf_counter() - t
        result["ingestion"] = {"seconds": round(secs, 1), "ingested": ing.ingested, "skipped": ing.skipped,
                               "errors": ing.errors[:10], "error_count": len(ing.errors),
                               "commit_docs": col.count(), "chunks": chunks.count()}
        print("ingested", result["ingestion"], flush=True)

        settings = Settings().model_copy(update={"llm_fallback_api_key": None, "answer_cache_enabled": False})
        rows = []
        tokens_total = 0
        for i, q in enumerate(QUESTIONS):
            if ns.only is not None and i != ns.only:
                continue
            if tokens_total > ns.max_tokens:
                rows.append({"question": q, "skipped": f"token budget {ns.max_tokens} reached"})
                continue
            engine = RAG_Engine(settings, col, chunks=chunks, health=ProviderHealth())
            meter = Meter()
            meter.wrap(engine._client, "primary")
            row: dict = {"question": q}
            t = time.perf_counter()
            try:
                resp = await engine.answer(q)
            except Exception as exc:
                row.update(error=type(exc).__name__, error_status=getattr(exc, "status", None),
                           latency_s=round(time.perf_counter() - t, 2))
                rows.append(row)
                print("error", row, flush=True)
                if getattr(exc, "status", None) == 429:
                    for rest in QUESTIONS[i + 1:]:
                        rows.append({"question": rest, "skipped": "Groq 429 (quota) on previous question"})
                    break
                continue
            row["latency_s"] = round(time.perf_counter() - t, 2)
            ok = [c for c in meter.calls if "error" not in c]
            row["tokens"] = sum(c.get("tokens") or 0 for c in ok)
            row["llm_calls"] = len(meter.calls)
            tokens_total += row["tokens"]
            row["status"] = resp.status
            row["answer"] = resp.text
            row["verified_claims"] = len(resp.claims)
            row["dropped_claims"] = len(resp.dropped)
            row["dropped_reasons"] = [d.get("reason") for d in resp.dropped]
            shas = list(dict.fromkeys(resp.cited_shas))
            row["cited"] = [check_sha(clone, s) for s in shas]
            qchecks = []
            for c in resp.claims:
                for s in c.get("commits", []) or []:
                    info_s = check_sha(clone, s)
                    qchecks.append({"claim": c.get("text"), "basis": c.get("basis"), "sha": s,
                                    "quote": c.get("quote"),
                                    "quote_in_commit": quote_in_commit(clone, info_s["full"], c.get("quote") or "")})
            row["claim_checks"] = qchecks
            rows.append(row)
            print(q, "->", row["status"], row["tokens"], "tok", row["latency_s"], "s", flush=True)
            await asyncio.sleep(8)
        result["questions"] = rows
        result["tokens_total"] = tokens_total
    finally:
        try:
            client = None
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    return result


def main() -> None:
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("--clone", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--max-tokens", type=int, default=28000)
    ap.add_argument("--only", type=int, default=None, help="run only this question index (retry after a TPM 429)")
    ap.add_argument("--out", default="phase8_real_repo.json")
    ns = ap.parse_args()
    from tests.eval.run_baseline import BACKEND
    os.chdir(BACKEND)
    out = asyncio.run(main_async(ns))
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / ns.out).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print("wrote json", flush=True)


if __name__ == "__main__":
    main()

