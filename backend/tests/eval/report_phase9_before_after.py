"""Phase 9 task 57: merge the saved live runs into ``results/phase9_before_after.{json,md}``.

Offline only (reads JSON files, makes no provider call). Run from ``backend/``::

    python -m tests.eval.report_phase9_before_after

Inputs (all written by ``run_provider_compare --tag``; scores come from the frozen ``scoring.py``):

* ``phase8_provider_primary.json``: before (Phase 8 engine, Groq, reasoning effort unset).
* ``phase9_after_primary_rep1_unmetered.json``: config A run 1 (Phase 9 engine, effort unset). Usage was
  not recorded, because the Phase 9 engine reads the response through ``with_raw_response`` and the
  harness meter only wrapped ``create`` at the time. Quality, prompt hashes and latency are valid.
* ``phase9_after_primary_rep2.json``: config A run 2 on q04 and q10 (metered).
* ``phase9_after_low.json``: config B (Phase 9 engine, ``LLM_REASONING_EFFORT=low`` in the process env).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from tests.eval import scoring
from tests.eval.run_baseline import RESULTS

RUNS = {
    "before": "phase8_provider_primary.json",
    "A1": "phase9_after_primary_rep1_unmetered.json",
    "A2": "phase9_after_primary_rep2.json",
    "B": "phase9_after_low.json",
}
METRICS = [
    ("citation precision (gold)", "citation_gold_precision"), ("citation recall (gold)", "citation_gold_recall"),
    ("fact recall", "fact_recall"), ("refusal accuracy", "refusal_accuracy_overall"),
    ("partial handling accuracy", "partial_handling_accuracy"),
    ("verified claims", "verified_claims"), ("dropped claims", "dropped_claims"),
    ("latency p50 s", "llm_latency_p50_s"), ("latency p95 s", "llm_latency_p95_s"),
    ("provider errors", "errors"),
]


def _load() -> dict[str, dict]:
    return {n: json.loads((RESULTS / f).read_text(encoding="utf-8")) for n, f in RUNS.items()}


def _sum(rows, key):
    vals = [r.get(key) for r in rows]
    return sum(vals) if vals and all(isinstance(v, int) for v in vals) else None


def _subset_agg(rows: list[dict]) -> dict:
    agg = dict(scoring.aggregate_answers(rows))
    agg["verified_claims"] = sum(r.get("verified_claims", 0) for r in rows if r.get("score"))
    agg["dropped_claims"] = sum(r.get("dropped_claims", 0) for r in rows if r.get("score"))
    agg["errors"] = sum(1 for r in rows if r.get("error"))
    return agg


def build() -> tuple[dict, str]:
    runs = _load()
    by = {n: {q["id"]: q for q in r["questions"]} for n, r in runs.items()}
    ids = [q["id"] for q in runs["before"]["questions"]]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Tokens. Prompt tokens of config A equal config B's when the nonce-free prompt hash matches.
    tok = []
    for i in ids:
        b, a1, a2, lo = by["before"][i], by["A1"][i], by["A2"].get(i), by["B"][i]
        tok.append({
            "id": i,
            "before_prompt": b["prompt_tokens"], "before_completion": b["completion_tokens"], "before_total": b["tokens"],
            "after_prompt": lo["prompt_tokens"],
            "prompt_hash_A_equals_B": a1["prompt_hash"] == lo["prompt_hash"],
            "A2_prompt": a2 and a2["prompt_tokens"], "A2_completion": a2 and a2["completion_tokens"],
            "A2_reasoning": a2 and a2.get("reasoning_tokens"), "A2_total": a2 and a2["tokens"],
            "B_completion": lo["completion_tokens"], "B_reasoning": lo.get("reasoning_tokens"), "B_total": lo["tokens"],
            "prompt_chars_before": b["prompt_chars"], "prompt_chars_after": lo["prompt_chars"],
        })
    bp, bc, bt = (sum(t[k] for t in tok) for k in ("before_prompt", "before_completion", "before_total"))
    ap = sum(t["after_prompt"] for t in tok)
    bc_b, bt_b = sum(t["B_completion"] for t in tok), sum(t["B_total"] for t in tok)
    totals = {
        "before_prompt": bp, "before_completion": bc, "before_total": bt,
        "after_prompt": ap, "prompt_reduction": bp - ap, "prompt_reduction_pct": round(100 * (bp - ap) / bp, 1),
        "B_completion": bc_b, "B_total": bt_b, "B_total_reduction": bt - bt_b,
        "B_total_reduction_pct": round(100 * (bt - bt_b) / bt, 1),
        "B_completion_reduction_pct": round(100 * (bc - bc_b) / bc, 1),
        "A_total": None,
        "A_total_note": "not observed: run A1 was not metered; only q04 and q10 (run A2) have usage",
    }

    quality = {n: dict(runs[n]["answers"]) for n in ("before", "A1", "B")}
    sub = ["q04", "q10"]
    quality_sub = {n: _subset_agg([by[n][i] for i in sub]) for n in ("before", "A1", "A2", "B")}

    changed = []
    for i in ids:
        cells = {}
        for n in ("before", "A1", "A2", "B"):
            q = by[n].get(i)
            if q:
                s = q.get("score") or {}
                cells[n] = {"status": q.get("status"), "cited": s.get("cited", []), "verified": q.get("verified_claims"),
                            "dropped": q.get("dropped_claims"), "dropped_reasons": q.get("dropped_reasons"),
                            "fact_recall": s.get("fact_recall")}
        sig = {n: (c["status"], tuple(c["cited"]), c["verified"], c["dropped"]) for n, c in cells.items()}
        changed.append({"id": i, "gold": by["before"][i]["gold"], "runs": cells, "differs": len(set(sig.values())) > 1})

    spent = {"A1": "not metered (estimate about 27K: 22,648 prompt tokens by hash identity plus completions)",
             "A2": runs["A2"]["tokens_spent"], "B": runs["B"]["tokens_spent"]}
    out = {"generated_at": now, "inputs": RUNS, "tokens_per_question": tok, "token_totals": totals,
           "quality_8q": quality, "quality_q04_q10": quality_sub, "answers": changed, "groq_tokens_spent_task57": spent,
           "skipped": [
               {"item": "real-repo itsdangerous questions (3)",
                "reason": "quota: about 60K Groq tokens already used by this task (run A1 was unmetered and had to "
                          "be repeated in part); 3 questions would add about 13-17K and exceed the 65K task budget "
                          "that keeps task 58's 60K session possible"},
               {"item": "forced-failover total latency",
                "reason": "blocked: task 53 found no working fallback (gemini-3.8-flash returned 503 or timed out)"},
               {"item": "config A repeat on all 8 questions", "reason": "quota; repeated q04 and q10 only"},
           ],
           "recommendation": {"LLM_REASONING_EFFORT": None, "LLM_MAX_OUTPUT_TOKENS": None,
                              "note": "keep both unset; low saves completion tokens and latency, but its single run "
                                      "had lower citation precision and recall than config A; no code default changed"}}
    return out, render(out, runs)


def _f(v):
    return "-" if v is None else str(v)


def render(out: dict, runs: dict) -> str:
    t = out["token_totals"]
    L = [f"# Phase 9 before and after, live Groq (`openai/gpt-oss-120b`) ({out['generated_at']})", "",
         "Only observed numbers. Scores come from the frozen `scoring.py` on `questions.json` v2. "
         "Every answer went through `RAG_Engine.answer` and the Evidence_Verifier, fallback key cleared. "
         "Regenerate with `python -m tests.eval.report_phase9_before_after`.", "",
         "## Runs", "",
         "| Run | Engine | `LLM_REASONING_EFFORT` | Questions | Usage metered | File | Generated |",
         "|---|---|---|---|---|---|---|"]
    desc = {"before": ("Phase 8", "unset"), "A1": ("Phase 9", "unset"), "A2": ("Phase 9", "unset"),
            "B": ("Phase 9", "low")}
    for n, f in RUNS.items():
        r = runs[n]
        metered = "no" if n == "A1" else "yes"
        L.append(f"| {n} | {desc[n][0]} | {desc[n][1]} | {', '.join(r['question_ids'])} | {metered} | `{f}` | "
                 f"{r['generated_at']} |")
    L += ["", "Run A1 recorded no usage: since task 56 the engine reads the response through "
          "`with_raw_response.create`, which the harness meter did not wrap. The meter was fixed before runs B and A2. "
          "A1's quality, prompt hashes and latency are valid.", ""]

    L += ["## Tokens per question", "",
          "Prompt tokens after = run B's reported prompt tokens. Runs A1 and B have identical nonce-free prompt hashes on "
          "all 8 questions, so config A sends the same prompt.", "",
          "| id | before prompt | after prompt | change | A=B hash | before completion | A2 completion (reasoning) | "
          "B completion (reasoning) | before total | A2 total | B total |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in out["tokens_per_question"]:
        d = r["after_prompt"] - r["before_prompt"]
        a2c = f"{r['A2_completion']} ({r['A2_reasoning']})" if r["A2_completion"] is not None else "-"
        L.append(f"| {r['id']} | {r['before_prompt']} | {r['after_prompt']} | {d:+d} ({100 * d / r['before_prompt']:+.1f}%) | "
                 f"{r['prompt_hash_A_equals_B']} | {r['before_completion']} | {a2c} | "
                 f"{r['B_completion']} ({r['B_reasoning']}) | {r['before_total']} | {_f(r['A2_total'])} | {r['B_total']} |")
    L += [f"| **total** | **{t['before_prompt']}** | **{t['after_prompt']}** | **{-t['prompt_reduction']:+d} "
          f"(-{t['prompt_reduction_pct']}%)** | | **{t['before_completion']}** | - | **{t['B_completion']}** | "
          f"**{t['before_total']}** | - | **{t['B_total']}** |", "",
          f"- Prompt tokens (deterministic): {t['before_prompt']} to {t['after_prompt']}, "
          f"down {t['prompt_reduction']} ({t['prompt_reduction_pct']}%). Average per question "
          f"{t['before_prompt'] / 8:.0f} to {t['after_prompt'] / 8:.0f}.",
          f"- Total tokens, before vs config B: {t['before_total']} to {t['B_total']}, down {t['B_total_reduction']} "
          f"({t['B_total_reduction_pct']}%); about {t['before_total'] / 8:.0f} to {t['B_total'] / 8:.0f} per question. "
          f"Completion tokens fell {t['B_completion_reduction_pct']}%.",
          "- Total tokens for config A over 8 questions: not observed (A1 unmetered).", ""]

    L += ["## Quality and latency (8 questions)", "",
          "| Metric | before (Phase 8) | A1 (Phase 9, effort unset) | B (Phase 9, effort low) |", "|---|---|---|---|"]
    for label, key in METRICS:
        L.append(f"| {label} | " + " | ".join(_f(out["quality_8q"][n].get(key)) for n in ("before", "A1", "B")) + " |")
    L += ["", "## Spread on q04 and q10 (config A repeated)", "",
          "| Metric | before | A1 | A2 | B |", "|---|---|---|---|---|"]
    for label, key in METRICS:
        L.append(f"| {label} | " + " | ".join(_f(out["quality_q04_q10"][n].get(key))
                                             for n in ("before", "A1", "A2", "B")) + " |")
    tq = {r["id"]: r for r in out["tokens_per_question"]}
    L += ["", "| id | before completion | A2 completion | B completion | A2 prompt | B prompt |", "|---|---|---|---|---|---|"]
    for i in ("q04", "q10"):
        r = tq[i]
        L.append(f"| {i} | {r['before_completion']} | {r['A2_completion']} | {r['B_completion']} | {r['A2_prompt']} | "
                 f"{r['after_prompt']} |")

    L += ["", "## Answers per question", "",
          "| id | gold | run | status | cited | verified | dropped | fact recall |", "|---|---|---|---|---|---|---|---|"]
    for a in out["answers"]:
        for n, c in a["runs"].items():
            drop = f"{c['dropped']} ({', '.join(c['dropped_reasons'])})" if c["dropped"] else "0"
            L.append(f"| {a['id']}{' *' if a['differs'] else ''} | {' '.join(a['gold']) or '-'} | {n} | {c['status']} | "
                     f"{' '.join(c['cited']) or '-'} | {c['verified']} | {drop} | {_f(c['fact_recall'])} |")
    L += ["", "`*` marks a question whose status, citations or claim counts differ between runs."]
    L += ["", "## Engineering change versus run-to-run variance", "",
          "- **Prompt tokens are an engineering result.** The prompt is the same on every run apart from the nonce. "
          "A1 and B have identical nonce-free hashes, and the prompt character counts equal the offline "
          "`phase9_token_profile_after.json` values on all 8 questions. Groq's reported prompt tokens for one hash differ "
          "by at most 42 (q04: 3422 in A2, 3380 in B; q10: 2591 vs 2600). This comes from the random nonce tokenising "
          "differently and from the reasoning-level header that Groq adds. It is about 1.3% and does not change the "
          "25.9% reduction.",
          "- **Completion tokens, reasoning tokens and answer quality vary between runs.** One run per config cannot "
          "separate model variance from the change. Config A repeated on q04 gave 1225 completion tokens against 1880 "
          "before, with the effort setting unchanged. On q10 it gave 428 against 364 before. Part of any completion "
          "difference between before and A is therefore noise. B was lower than both A2 samples on both questions "
          "(704 and 149).",
          "- **Quality, A versus before.** No metric dropped. q04 cited all 4 gold commits in A1 and A2 (before: 3 of 4, "
          "with 1 claim dropped). q19 additionally cited the gold a03 in A1. With 1 to 2 samples per question this is "
          "consistent with the change, but it does not prove it.",
          "- **Quality, B versus A.** B's citation precision (0.857) and recall (0.75) are below A1's (0.929 and 0.929) "
          "and equal to before. On q04, B lost the a09 claim to the verifier (`quote_not_in_cited_evidence`), which is "
          "the failure seen before. On q19, B did not cite the gold a03. On q16, B returned `answered` with 1 verified "
          "claim where A1 and before returned `partial` with 2. Fact recall stayed at 1.0 and refusal accuracy at 1.0. "
          "This is one run, so the drop may be variance, but it is a flagged quality drop.",
          "- **Latency.** B was the fastest (p50 1.257 s, p95 2.168 s), in line with fewer reasoning tokens. A1's p95 "
          "(3.594 s) is below before (4.883 s), and its p50 (2.295 s) is slightly above (2.05 s).",
          "- **Provider errors.** None in any run: no 429, no 503, no timeout.",
          "",
          "## Recommendation", "",
          "- `LLM_REASONING_EFFORT`: keep unset (no code default change). With `low`, completions were 3,145 tokens below "
          "before over 8 questions (about 390 per question). Against config A, only q04 and q10 were measured: 853 "
          "against 1653 completion tokens. `low` also cut latency. In its one run it also matched or fell below A1 on "
          "q04, q16 and q19 citations. The quality cost is not yet ruled out, so it is not shown to be free. Owners who "
          "are short of quota can set `low` and accept that risk. Re-measure with repeats before making it a default.",
          "- `LLM_MAX_OUTPUT_TOKENS`: keep unset. The largest observed completion in Phase 9 was 1225 tokens (q04, A2), "
          "and 1880 in Phase 8. A cap low enough to save tokens (for example 800) would truncate q04-style multi-commit "
          "answers mid-JSON. A cap of 2048 or more would not have changed any observed answer, so it only bounds the "
          "worst case. Nothing measured here justifies a value.",
          "- The prompt reduction (25.9%, deterministic) is the change that holds; it needs no setting."]
    L += ["", "## Skipped", ""] + [f"- {s['item']}: {s['reason']}." for s in out["skipped"]]
    sp = out["groq_tokens_spent_task57"]
    L += ["", "## Groq tokens used by task 57", "",
          f"- A1: {sp['A1']}.", f"- B: {sp['B']} (reported).", f"- A2: {sp['A2']} (reported).", ""]
    return "\n".join(L) + "\n"


def main() -> None:
    out, md = build()
    (RESULTS / "phase9_before_after.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / "phase9_before_after.md").write_text(md, encoding="utf-8")
    print("wrote phase9_before_after.json and .md")


if __name__ == "__main__":
    main()
