"""Local-only before/after comparison (no API calls, no live results needed).

    python -m tests.eval.compare_local --before baseline_local --after phase6_local \
        --out phase6_local_comparison.md

compare.py also needs `<tag>_live.json` for both sides. This script compares two
local result files only and prints every numeric field it finds in the shared
sections, so metrics present on one side only are shown with "-".
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"


def _load(tag: str) -> dict:
    return json.loads((RESULTS / f"{tag}.json").read_text(encoding="utf-8"))


def _delta(b, a) -> str:
    if isinstance(b, bool) or isinstance(a, bool) or not isinstance(b, (int, float)) or not isinstance(a, (int, float)):
        return "-"
    d = a - b
    pct = f" ({d / b * 100:+.1f}%)" if b else ""
    return f"{d:+.3g}{pct}"


def _rows(b: dict, a: dict, prefix: str = "") -> list[tuple]:
    out = []
    for k in list(b) + [k for k in a if k not in b]:
        bv, av = b.get(k), a.get(k)
        if isinstance(bv, dict) or isinstance(av, dict):
            out += _rows(bv if isinstance(bv, dict) else {}, av if isinstance(av, dict) else {}, f"{prefix}{k}.")
        else:
            out.append((f"{prefix}{k}", "-" if bv is None else bv, "-" if av is None else av, _delta(bv, av)))
    return out


def _table(rows: list[tuple], headers: tuple) -> list[str]:
    return ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)] + [
        "| " + " | ".join(str(x) for x in r) + " |" for r in rows]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default="baseline_local")
    ap.add_argument("--after", default="phase6_local")
    ap.add_argument("--out", default="phase6_local_comparison.md")
    a = ap.parse_args()
    b, n = _load(a.before), _load(a.after)
    H = ("metric", a.before, a.after, "delta")
    L = [f"# {a.after} vs {a.before} (local, deterministic)", "",
         f"Commits: before `{b['git_commit']}` ({b['generated_at']}), after `{n['git_commit']}` ({n['generated_at']}). "
         f"Both runs live={b['live']}/{n['live']}.", "", "## Retrieval", ""]
    L += _table(_rows(b["retrieval"], n["retrieval"]), H)
    if n.get("retrieval_ranked_at5"):
        L += ["", "## Fused ranking top 5 (after only)", ""]
        L += _table(_rows(b.get("retrieval_ranked_at5", {}), n["retrieval_ranked_at5"]), H)
    L += ["", "## HTTP probes (status)", ""]
    bp = {p["probe"]: p for p in b["probes"]["http_probes"]}
    npb = {p["probe"]: p for p in n["probes"]["http_probes"]}
    L += _table([(k, bp.get(k, {}).get("status", "-"), npb.get(k, {}).get("status", "-"), (npb.get(k) or bp.get(k))["ideal"],
                  (npb.get(k) or {}).get("matches_ideal", "-")) for k in list(bp) + [k for k in npb if k not in bp]],
                ("probe", "before status", "after status", "ideal", "after matches ideal"))
    L += ["", "## Header byte sizes", ""]
    L += _table(_rows(b["probes"]["header_sizes"], n["probes"]["header_sizes"]), H)
    L += ["", "## Event loop and empty path", ""]
    L += _table(_rows({"event_loop": b["probes"]["event_loop_blocking"], "empty_path": b["probes"]["empty_path_from_repo_root"]},
                      {"event_loop": n["probes"]["event_loop_blocking"], "empty_path": n["probes"]["empty_path_from_repo_root"]}), H)
    L += ["", "## Fixture ingest", ""] + _table(_rows(b["fixture_ingest"], n["fixture_ingest"]), H)
    for x, y in zip(b["ingestion_benchmarks"], n["ingestion_benchmarks"]):
        L += ["", f"## Ingestion benchmark: {x['kind']} {x['commits']} commits", ""]
        L += _table(_rows(x, y), H)
    L += ["", "## Library probes", ""] + _table(_rows(b["library_probes"], n["library_probes"]), H)
    text = "\n".join(L) + "\n"
    (RESULTS / a.out).write_text(text, encoding="utf-8")
    print("wrote", RESULTS / a.out)


if __name__ == "__main__":
    main()
