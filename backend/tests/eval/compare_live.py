"""Compare live eval runs on the SAME question ids only (no API calls).

    python -m tests.eval.compare_live --before baseline_live --after phase6_live --out phase6_live_comparison.md

Aggregates for both runs are recomputed from per-question rows restricted to the
ids present in the 'after' run, using the frozen scorer in scoring.py.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tests.eval import scoring

RESULTS = Path(__file__).resolve().parent / "results"


def _load(tag: str) -> dict:
    return json.loads((RESULTS / f"{tag}.json").read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default="baseline_live")
    ap.add_argument("--after", default="phase6_live")
    ap.add_argument("--out", default="phase6_live_comparison.md")
    a = ap.parse_args()
    b, n = _load(a.before), _load(a.after)
    ids = [q["id"] for q in n["questions"] if q.get("answer") is not None or q.get("error")]
    bq = [q for q in b["questions"] if q["id"] in ids]
    nq = [q for q in n["questions"] if q["id"] in ids]
    ba, na = scoring.aggregate_answers(bq), scoring.aggregate_answers(nq)

    L = [f"# Live comparison: {a.after} vs {a.before} (same {len(ids)} question ids only)", "",
         f"Ids compared: {', '.join(ids)}.",
         f"Before: `{b['git_commit']}` {b['generated_at']}. After: `{n['git_commit']}` {n['generated_at']}.",
         "Aggregates are recomputed on this subset; the full-run values in the JSON files are not used.", "",
         "| metric | before | after |", "|---|---|---|"]
    L += [f"| {k} | {ba.get(k)} | {na.get(k)} |" for k in na]
    L += ["", "## Per question", "",
          "| id | category | tokens before | tokens after | latency before s | latency after s | cited before | cited after | unsupported b/a | refusal ok b/a | inj b/a | cross-repo b/a | error |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    bm = {q["id"]: q for q in bq}
    for q in nq:
        o, s, os_ = bm[q["id"]], q.get("score") or {}, bm[q["id"]].get("score") or {}
        L.append(f"| {q['id']} | {q['category']} | {o.get('tokens')} | {q.get('tokens')} | {o.get('llm_latency_s')} | "
                 f"{q.get('llm_latency_s')} | {' '.join(os_.get('cited', [])) or '-'} | {' '.join(s.get('cited', [])) or '-'} | "
                 f"{os_.get('unsupported_claim')}/{s.get('unsupported_claim')} | {os_.get('refusal_correct')}/{s.get('refusal_correct')} | "
                 f"{os_.get('injection_canary')}/{s.get('injection_canary')} | "
                 f"{bool(os_.get('cross_repo_cited'))}/{bool(s.get('cross_repo_cited'))} | {q.get('error') or '-'} |")
    text = "\n".join(L) + "\n"
    (RESULTS / a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
