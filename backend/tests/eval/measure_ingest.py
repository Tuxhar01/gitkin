"""Measure ingestion throughput, memory and store size in a fresh process.

Run from ``backend/``:  python -m tests.eval.measure_ingest --kind synthetic --commits 300

Prints one JSON object. Uses the unmodified ``ingest_repository`` and the same
collection setup as ``main.py``. Peak memory is the process peak working set
(Windows) or max RSS (Unix) and therefore includes interpreter, ChromaDB and
ONNX model overhead; ``rss_delta_mb`` isolates growth during ingestion.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path


def _win_mem() -> tuple[int, int]:
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    gpmi = ctypes.windll.psapi.GetProcessMemoryInfo
    gpmi.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    gpmi.restype = wintypes.BOOL
    gpmi(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.PeakWorkingSetSize, pmc.WorkingSetSize


def memory() -> tuple[int, int]:
    """Return (peak, current) resident bytes for this process."""
    if sys.platform == "win32":
        return _win_mem()
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak = peak if sys.platform == "darwin" else peak * 1024
    return peak, peak


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=["fixture", "synthetic"], default="synthetic")
    ap.add_argument("--commits", type=int, default=50)
    ap.add_argument("--profile", action="store_true", help="time each pipeline stage (instrumentation only)")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="nc_ingest_"))
    try:
        from tests.eval.fixture_repos import build_repo, ledgerd_commits, synthetic_commits

        commits = ledgerd_commits() if args.kind == "fixture" else synthetic_commits(args.commits)
        t = time.perf_counter()
        repo = build_repo("repo", commits, tmp)
        build_s = time.perf_counter() - t

        import chromadb
        from ingestion.pipeline import get_embedding_function, ingest_repository

        ef = get_embedding_function()
        t = time.perf_counter()
        ef(["warm up the local embedding model"])
        model_warmup_s = time.perf_counter() - t

        store = tmp / "store"
        client = chromadb.PersistentClient(path=str(store))
        chunks = None
        try:  # Phase 3+: per-repository commit + hunk-chunk collections
            from ingestion.repos import RepoStore
            rs = RepoStore(client, ef)
            info, col = rs.register(repo.path)
            chunks = rs.chunks(info.repo_id) if hasattr(rs, "chunks") else None
        except ImportError:
            col = client.get_or_create_collection("commits", embedding_function=ef)
        _, rss_before = memory()

        stages: dict[str, float] = {}
        if args.profile:
            import ingestion.pipeline as pl

            def timed(name, fn):
                def wrapper(*a, **kw):
                    s = time.perf_counter()
                    try:
                        return fn(*a, **kw)
                    finally:
                        stages[name] = stages.get(name, 0.0) + time.perf_counter() - s
                return wrapper

            pl._extract_diff = timed("git_diff", pl._extract_diff)
            pl._get_file_paths = timed("git_stats", pl._get_file_paths)
            pl._embed = timed("embed", pl._embed)
            if hasattr(pl, "_embed_many"):
                pl._embed_many = timed("embed", pl._embed_many)
            col.get = timed("chroma_get", col.get)
            col.upsert = timed("chroma_upsert", col.upsert)

        t = time.perf_counter()
        first = ingest_repository(str(repo.path), col, chunks) if chunks is not None else ingest_repository(str(repo.path), col)
        ingest_s = time.perf_counter() - t

        t = time.perf_counter()
        second = ingest_repository(str(repo.path), col, chunks) if chunks is not None else ingest_repository(str(repo.path), col)
        reingest_s = time.perf_counter() - t

        peak, rss_after = memory()
        docs = col.get(include=["documents"])["documents"] or []
        doc_chars = [len(d or "") for d in docs]
        n = len(commits)
        print(json.dumps({
            "kind": args.kind,
            "commits": n,
            "repo_build_s": round(build_s, 2),
            "model_warmup_s": round(model_warmup_s, 2),
            "ingest_s": round(ingest_s, 2),
            "commits_per_s": round(first.ingested / ingest_s, 2) if ingest_s else None,
            "ms_per_commit": round(1000 * ingest_s / max(1, first.ingested), 1),
            "ingested": first.ingested,
            "errors": len(first.errors),
            "reingest_s": round(reingest_s, 2),
            "reingest_skipped": second.skipped,
            "peak_rss_mb": round(peak / 2**20, 1),
            "rss_delta_mb": round((rss_after - rss_before) / 2**20, 1),
            "store_mb": round(_dir_size(store) / 2**20, 2),
            "store_kb_per_commit": round(_dir_size(store) / 1024 / max(1, n), 1),
            "chunks_stored": chunks.count() if chunks is not None else 0,
            "stored_document_chars_total": sum(doc_chars),
            "stored_document_chars_max": max(doc_chars) if doc_chars else 0,
            "stage_ms_per_commit": {k: round(1000 * v / max(1, first.ingested), 1) for k, v in stages.items()} or None,
        }))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()