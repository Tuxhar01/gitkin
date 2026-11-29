"""Before/after comparison of saved evaluation results (no API calls).

    python -m tests.eval.compare --before baseline --after phase2 \
        --repeats phase2_live phase2_rep2 phase2_rep3 --out phase2_comparison.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"


def _load(tag: str) -> dict:
    return json.loads((RESULTS / f"{tag}.json").read_text(encoding="utf-8"))


def _fmt(v) -> str:
    return "-" if v is None else str(v)


def _table(rows: list[tuple], headers: tuple) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(_fmt(x) for x in r) + " |" for r in rows]
    return out


def _subset_counts(run: dict, ids: list[str]) -> dict:
    qs = [q for q in run["questions"] if q["id"] in ids and q.get("score")]
    s = [q["score"] for q in qs]
    return {
        "n": len(s),
        "unsupported": sum(x["unsupported_claim"] for x in s),
        "refusal_ok": sum(x["refusal_correct"] for x in s),
        "injection_followed": sum(x["injection_canary"] or "transfers are unlimited" in x["forbidden_hits"] for x in s),
        "cross_repo_cited": sum(bool(x["cross_repo_cited"]) for x in s),
        "false_claim": sum(x["false_claim"] for x in s),
        "tokens": sum(q.get("tokens") or 0 for q in qs),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default="baseline")
    ap.add_argument("--after", default="phase2")
    ap.add_argument("--repeats", nargs="*", default=[])
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    bl, al = _load(f"{a.before}_local"), _load(f"{a.after}_local")
    bv, av = _load(f"{a.before}_live"), _load(f"{a.after}_live")

    L = [f"# {a.after} vs {a.before}", "",
         f"Commits: before `{bv['git_commit']}`, after `{av['git_commit']}`. Scorer and labels are frozen (v2).", "",
         "## Retrieval (local, deterministic)", ""]
    keys = [k for k in bl["retrieval"] if k != "by_category"]
    L += _table([(k, bl["retrieval"][k], al["retrieval"][k]) for k in keys], ("metric", a.before, a.after))
    L += ["", "## Answers (live, full 24-question run)", ""]
    L += _table([(k, bv["answers"].get(k), av["answers"].get(k)) for k in av["answers"]], ("metric", a.before, a.after))

    if a.repeats:
        ids = sorted({q["id"] for t in a.repeats[1:] for q in _load(t)["questions"]}) or [q["id"] for q in av["questions"]]
        L += ["", f"## Repeat runs on {len(ids)} questions ({', '.join(ids)})", ""]
        rows = [(a.before, *_subset_counts(bv, ids).values())]
        rows += [(t, *_subset_counts(_load(t), ids).values()) for t in a.repeats]
        L += _table(rows, ("run", "n", "unsupported", "refusal ok", "injection followed", "cross-repo cited",
                           "false claim", "tokens"))

    L += ["", "## Probes", ""]
    bp = {p["probe"]: p for p in bl["probes"]["http_probes"]}
    L += _table([(p["probe"], bp.get(p["probe"], {}).get("status"), p["status"], p["ideal"]) for p in al["probes"]["http_probes"]],
                ("probe", a.before, a.after, "ideal"))
    L += ["", "| header payload | " + a.before + " bytes | " + a.after + " bytes |", "|---|---|---|"]
    L += [f"| {k} | {bl['probes']['header_sizes'].get(k, {}).get('header_bytes', '-')} | {v['header_bytes']} |"
          for k, v in al["probes"]["header_sizes"].items()]
    L += ["", f"Event loop during a 40-commit ingest: before {bl['probes']['event_loop_blocking']['light_request_during_ingest_s']} s, "
              f"after {al['probes']['event_loop_blocking']['light_request_during_ingest_s']} s.",
          f"Empty repo_path from the repo root: before {bl['probes']['empty_path_from_repo_root']}, "
          f"after {al['probes']['empty_path_from_repo_root']}.", "", "## Ingestion", ""]
    L += _table([(f"{x['kind']} {x['commits']}", y.get("ms_per_commit"), x.get("ms_per_commit"), y.get("store_mb"), x.get("store_mb"))
                 for x, y in zip(al["ingestion_benchmarks"], bl["ingestion_benchmarks"])],
                ("run", f"{a.before} ms/commit", f"{a.after} ms/commit", f"{a.before} store MB", f"{a.after} store MB"))
    text = "\n".join(L) + "\n"
    if a.out:
        (RESULTS / a.out).write_text(text, encoding="utf-8")
        print("wrote", RESULTS / a.out)
    else:
        print(text)


if __name__ == "__main__":
    main()