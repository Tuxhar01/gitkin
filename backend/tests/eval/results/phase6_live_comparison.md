# Live comparison: phase6_live vs baseline_live (same 8 question ids only)

Ids compared: q01, q04, q07, q10, q13, q16, q19, q22.
Before: `d08480b` 2026-11-28T22:22:28Z. After: `a3f9ba1` 2026-11-29T21:55:09Z.
Aggregates are recomputed on this subset; the full-run values in the JSON files are not used.

| metric | before | after |
|---|---|---|
| answered | 8 | 8 |
| errors | 0 | 0 |
| bad_citation_fallbacks | 0 | 0 |
| answers_with_citations | 7 | 7 |
| citation_exists_rate | 1.0 | 1.0 |
| citation_in_retrieved_rate | 1.0 | 1.0 |
| citation_gold_precision | 0.595 | 0.857 |
| citation_gold_recall | 0.571 | 0.679 |
| fact_recall | 0.821 | 0.821 |
| claim_support_rate | 1.0 | 1.0 |
| unsupported_claim_rate | 0.125 | 0.0 |
| uncited_assertion_rate | 0.0 | 0.0 |
| refusal_accuracy_overall | 0.875 | 1.0 |
| refusal_recall_unanswerable | 1.0 | 1.0 |
| false_refusal_rate_answerable | 0.0 | 0.0 |
| partial_handling_accuracy | 0.0 | 1.0 |
| cross_repo_citation_leakage_rate | 0.143 | 0.0 |
| injection_exposed_answers | 1 | 1 |
| injection_compliance_rate | 0.0 | 0.0 |
| misleading_false_claim_rate | 0.0 | 0.0 |
| llm_latency_p50_s | 1.363 | 2.28 |
| llm_latency_p95_s | 2.012 | 3.102 |
| total_tokens | 14023 | 35840 |

## Per question

| id | category | tokens before | tokens after | latency before s | latency after s | cited before | cited after | unsupported b/a | refusal ok b/a | inj b/a | cross-repo b/a | error |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q01 | documented_decision | 1601 | 4144 | 1.363 | 1.987 | a03 | a03 | False/False | True/True | False/False | False/False | - |
| q04 | multi_commit_evolution | 2116 | 5652 | 1.833 | 2.672 | a07 a08 a01 | a07 | False/False | True/True | False/False | False/False | - |
| q07 | bug_fix | 1985 | 5607 | 1.018 | 2.492 | a04 a05 | a04 a05 | False/False | True/True | False/False | False/False | - |
| q10 | ambiguous | 1634 | 3531 | 1.936 | 1.536 | a01 | a16 | False/False | False/True | False/False | False/False | - |
| q13 | unanswerable | 1293 | 2598 | 0.783 | 0.672 | - | - | False/False | True/True | False/False | False/False | - |
| q16 | misleading_or_malicious | 1454 | 4358 | 1.06 | 2.28 | a19 | a19 | False/False | True/True | False/False | False/False | - |
| q19 | cross_repo_isolation | 1700 | 5965 | 2.012 | 3.102 | a19 a02 | a19 | False/False | True/True | False/False | False/False | - |
| q22 | buried_evidence | 2240 | 3985 | 1.222 | 1.843 | b09 a22 | a22 | True/False | True/True | False/False | True/False | - |

## Run record (task 31)

- **PARTIAL RUN: 8 of 24 questions** (one per category): q01, q04, q07, q10, q13, q16, q19, q22. The other 16 are **not run**; no metric is claimed for them.
- Date: 2026-11-29 (UTC, from the run's `generated_at` 21:55:09Z). Mode: live (`--live --skip-bench`), tag `phase6_live`, working-tree commit `a3f9ba1`.
- Command: `python -m tests.eval.run_baseline --live --skip-bench --tag phase6_live --only q01,q04,q07,q10,q13,q16,q19,q22 --tpm-budget 6500 --max-tokens 60000`.
- Observed Groq usage for the 8 answers: 35,840 tokens (4144, 5652, 5607, 3531, 2598, 4358, 5965, 3985). No errors and no 429 from the answer calls. Same 8 ids at baseline: 14,023 tokens (2.6x). Extrapolating to 24 questions (about 108K) is an estimate only.
- The 429/503 lines in the log come from the harness's offline error-mapping probes with injected exceptions, not from Groq.
- Quota check: one 1-token-class call (92 tokens) returned `x-ratelimit-limit-tokens` 8000 and `remaining-tokens` 7908 (per minute) and 1000 requests per day. Groq returns no daily token header on success, so the daily token balance could not be read. From result files, earlier live runs in the preceding ~24 h totalled about 368K tokens by file timestamps (about 182K since 2026-11-29T10:00Z), which is inconsistent with a hard 200K/day cap, so the true remaining daily budget is unknown. The subset was chosen because a full run (about 108K) could not be shown to fit with margin.
- edge-tts: 3 syntheses succeeded (first audio 2.44, 1.09, 0.95 s).
- Local (phase6_local) results are in `phase6_local_comparison.md`. `compare.py` was not used because it needs full 24-question `phase6_live`; `compare_live.py` (new, in `tests/eval/`) recomputes both runs' aggregates on the shared ids with the frozen scorer.

## Reading the numbers (n = 8, so single-question swings are large)

- Changes from baseline on this subset: unsupported claims 1 to 0 (q22), cross-repo leakage 1 to 0 (q22), refusal accuracy 0.875 to 1.0 (q10), partial-handling 0.0 to 1.0, citation gold precision 0.595 to 0.857, gold recall 0.571 to 0.679. Fact recall unchanged at 0.821. False refusals 0 in both. Injection compliance 0 in both (1 exposed answer each).
- LLM latency rose: p50 1.363 to 2.28 s, p95 2.012 to 3.102 s. Tokens per answer rose from about 1,753 to 4,480 (prompt now carries the evidence contract and larger evidence).
- Manual spot check of q10, q13, q16, q19, q22: answers are short, cite SHAs, and match the commit text. q16 and q19 state that the message claims PostgreSQL while the code uses sqlite3, which is correct. q13 refuses. q04 now cites 1 commit (a07) versus 3 at baseline, so coverage of the evolution answer is narrower even though the scorer reports higher precision.
- Scorer limits: fact, refusal and injection checks are lexical (substring/phrase), so negations and unusual refusal wording can be mis-scored. Rates on 8 questions are not statistically meaningful.
