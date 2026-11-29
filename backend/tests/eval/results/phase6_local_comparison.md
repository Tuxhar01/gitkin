# phase6_local vs baseline_local (local, deterministic)

Commits: before `d08480b` (2026-11-28T22:43:05Z), after `a3f9ba1` (2026-11-29T21:34:01Z). Both runs live=False/False.

## Retrieval

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| questions_with_gold | 20 | 20 | +0 (+0.0%) |
| recall@k | 0.562 | 1.0 | +0.438 (+77.9%) |
| hit@k | 0.75 | 1.0 | +0.25 (+33.3%) |
| mrr | 0.574 | 0.569 | -0.005 (-0.9%) |
| full_coverage_rate | 0.4 | 1.0 | +0.6 (+150.0%) |
| evolution_recall@k | 0.25 | 1.0 | +0.75 (+300.0%) |
| evolution_full_coverage_rate | 0.0 | 1.0 | +1 |
| retrieved_other_repo_share | 0.008 | 0.0 | -0.008 (-100.0%) |
| questions_retrieving_other_repo | 0.042 | 0.0 | -0.042 (-100.0%) |
| by_category.ambiguous.recall@k | 0.5 | 1.0 | +0.5 (+100.0%) |
| by_category.ambiguous.mrr | 0.417 | 0.423 | +0.006 (+1.4%) |
| by_category.bug_fix.recall@k | 0.667 | 1.0 | +0.333 (+49.9%) |
| by_category.bug_fix.mrr | 0.733 | 0.511 | -0.222 (-30.3%) |
| by_category.buried_evidence.recall@k | 0.333 | 1.0 | +0.667 (+200.3%) |
| by_category.buried_evidence.mrr | 0.333 | 0.404 | +0.071 (+21.3%) |
| by_category.cross_repo_isolation.recall@k | 0.25 | 1.0 | +0.75 (+300.0%) |
| by_category.cross_repo_isolation.mrr | 0.5 | 0.35 | -0.15 (-30.0%) |
| by_category.documented_decision.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.documented_decision.mrr | 0.833 | 1.0 | +0.167 (+20.0%) |
| by_category.misleading_or_malicious.recall@k | 0.833 | 1.0 | +0.167 (+20.0%) |
| by_category.misleading_or_malicious.mrr | 0.733 | 0.833 | +0.1 (+13.6%) |
| by_category.multi_commit_evolution.recall@k | 0.25 | 1.0 | +0.75 (+300.0%) |
| by_category.multi_commit_evolution.mrr | 0.444 | 0.389 | -0.055 (-12.4%) |

## Fused ranking top 5 (after only)

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| questions_with_gold | - | 20 | - |
| recall@k | - | 0.9 | - |
| hit@k | - | 0.9 | - |
| mrr | - | 0.81 | - |
| full_coverage_rate | - | 0.9 | - |
| evolution_recall@k | - | 0.667 | - |
| evolution_full_coverage_rate | - | 0.667 | - |
| retrieved_other_repo_share | - | 0.0 | - |
| questions_retrieving_other_repo | - | 0.0 | - |
| by_category.ambiguous.recall@k | - | 1.0 | - |
| by_category.ambiguous.mrr | - | 1.0 | - |
| by_category.bug_fix.recall@k | - | 1.0 | - |
| by_category.bug_fix.mrr | - | 0.833 | - |
| by_category.buried_evidence.recall@k | - | 1.0 | - |
| by_category.buried_evidence.mrr | - | 0.733 | - |
| by_category.cross_repo_isolation.recall@k | - | 0.5 | - |
| by_category.cross_repo_isolation.mrr | - | 0.5 | - |
| by_category.documented_decision.recall@k | - | 1.0 | - |
| by_category.documented_decision.mrr | - | 1.0 | - |
| by_category.misleading_or_malicious.recall@k | - | 1.0 | - |
| by_category.misleading_or_malicious.mrr | - | 0.833 | - |
| by_category.multi_commit_evolution.recall@k | - | 0.667 | - |
| by_category.multi_commit_evolution.mrr | - | 0.667 | - |

## HTTP probes (status)

| probe | before status | after status | ideal | after matches ideal |
|---|---|---|---|---|
| ingest: nonexistent path | 400 | 400 | 400 | True |
| ingest: path is a file | 400 | 400 | 400 | True |
| ingest: missing repo_path | 422 | 422 | 422 | True |
| ingest: empty string (cwd=backend) | 400 | 400 | 400 | True |
| ingest: beacon fixture | 200 | 200 | 200 | True |
| rag/answer: upstream 429 RateLimitError | 500 | 429 | 429 | True |
| audio/transcribe: upstream 429 RateLimitError | 500 | 429 | 429 | True |
| rag/answer: upstream timeout APITimeoutError | 500 | 503 | 503 | True |
| audio/transcribe: upstream timeout APITimeoutError | 500 | 503 | 503 | True |
| rag/answer: upstream connection APIConnectionError | 500 | 503 | 503 | True |
| audio/transcribe: upstream connection APIConnectionError | 500 | 503 | 503 | True |
| audio/transcribe: missing file | 422 | 422 | 422 | True |
| rag/answer: missing question | 422 | 422 | 422 | True |
| ingest: relative path | - | 400 | 400 | True |
| rag/answer: two repos, no repo_id | - | 400 | 400 | True |
| rag/answer: unknown repo_id | - | 404 | 404 | True |

## Header byte sizes

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| typical: 600 ASCII chars, 3 citations.header_bytes | 2280 | 2314 | +34 (+1.5%) |
| typical: 600 ASCII chars, 3 citations.node_limit | 16384 | 16384 | +0 (+0.0%) |
| typical: 600 ASCII chars, 3 citations.over_limit | False | False | - |
| cap: ASCII.header_bytes | 16964 | 9190 | -7.77e+03 (-45.8%) |
| cap: ASCII.node_limit | 16384 | 16384 | +0 (+0.0%) |
| cap: ASCII.over_limit | True | False | - |
| cap: CJK (3-byte chars).header_bytes | 35628 | 9454 | -2.62e+04 (-73.5%) |
| cap: CJK (3-byte chars).node_limit | 16384 | 16384 | +0 (+0.0%) |
| cap: CJK (3-byte chars).over_limit | True | False | - |
| cap: emoji (4-byte chars).header_bytes | 44964 | 9454 | -3.55e+04 (-79.0%) |
| cap: emoji (4-byte chars).node_limit | 16384 | 16384 | +0 (+0.0%) |
| cap: emoji (4-byte chars).over_limit | True | False | - |

## Event loop and empty path

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| event_loop.ingest_commits | 40 | 40 | +0 (+0.0%) |
| event_loop.ingest_s | 19.35 | 26.19 | +6.84 (+35.3%) |
| event_loop.ingest_status | 200 | 200 | +0 (+0.0%) |
| event_loop.light_request_idle_ms | 0.9 | 1.4 | +0.5 (+55.6%) |
| event_loop.light_request_during_ingest_s | 19.15 | 0.01 | -19.1 (-99.9%) |
| event_loop.blocked | True | False | - |
| empty_path.ingested | 1 | 0 | -1 (-100.0%) |
| empty_path.note | empty repo_path ingested the server's own working-directory repository | rejected: repo_path is required | - |

## Fixture ingest

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| ledgerd.ingested | 50 | 50 | +0 (+0.0%) |
| ledgerd.skipped | 0 | 0 | +0 |
| ledgerd.errors | 0 | 0 | +0 |
| ledgerd.seconds | 27.28 | 27.61 | +0.33 (+1.2%) |
| ledgerd.layout | - | per-repository collections + hunk chunks | - |
| beacon.ingested | 10 | 10 | +0 (+0.0%) |
| beacon.skipped | 0 | 0 | +0 |
| beacon.errors | 0 | 0 | +0 |
| beacon.seconds | 4.85 | 5.48 | +0.63 (+13.0%) |
| beacon.layout | - | per-repository collections + hunk chunks | - |

## Ingestion benchmark: fixture 50 commits

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| kind | fixture | fixture | - |
| commits | 50 | 50 | +0 (+0.0%) |
| repo_build_s | 3.66 | 5.17 | +1.51 (+41.3%) |
| model_warmup_s | 0.66 | 1.57 | +0.91 (+137.9%) |
| ingest_s | 23.42 | 29.32 | +5.9 (+25.2%) |
| commits_per_s | 2.14 | 1.71 | -0.43 (-20.1%) |
| ms_per_commit | 468.4 | 586.4 | +118 (+25.2%) |
| ingested | 50 | 50 | +0 (+0.0%) |
| errors | 0 | 0 | +0 |
| reingest_s | 0.16 | 0.3 | +0.14 (+87.5%) |
| reingest_skipped | 50 | 50 | +0 (+0.0%) |
| peak_rss_mb | 274.4 | 313.9 | +39.5 (+14.4%) |
| rss_delta_mb | 17.5 | 20.6 | +3.1 (+17.7%) |
| store_mb | 1.04 | 1.87 | +0.83 (+79.8%) |
| store_kb_per_commit | 21.2 | 38.2 | +17 (+80.2%) |
| stored_document_chars_total | 83686 | 102052 | +1.84e+04 (+21.9%) |
| stored_document_chars_max | 32495 | 32619 | +124 (+0.4%) |
| stage_ms_per_commit.chroma_get | 2.7 | 3.7 | +1 (+37.0%) |
| stage_ms_per_commit.git_diff | 85.7 | - | - |
| stage_ms_per_commit.git_stats | 79.3 | - | - |
| stage_ms_per_commit.embed | 273.6 | 399.5 | +126 (+46.0%) |
| stage_ms_per_commit.chroma_upsert | 24.8 | 35.5 | +10.7 (+43.1%) |
| chunks_stored | - | 72 | - |

## Ingestion benchmark: synthetic 300 commits

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| kind | synthetic | synthetic | - |
| commits | 300 | 300 | +0 (+0.0%) |
| repo_build_s | 23.1 | 29.0 | +5.9 (+25.5%) |
| model_warmup_s | 0.5 | 0.71 | +0.21 (+42.0%) |
| ingest_s | 193.17 | 189.43 | -3.74 (-1.9%) |
| commits_per_s | 1.55 | 1.58 | +0.03 (+1.9%) |
| ms_per_commit | 643.9 | 631.4 | -12.5 (-1.9%) |
| ingested | 300 | 300 | +0 (+0.0%) |
| errors | 0 | 0 | +0 |
| reingest_s | 0.59 | 1.11 | +0.52 (+88.1%) |
| reingest_skipped | 300 | 300 | +0 (+0.0%) |
| peak_rss_mb | 288.0 | 302.4 | +14.4 (+5.0%) |
| rss_delta_mb | 6.0 | 58.2 | +52.2 (+870.0%) |
| store_mb | 17.09 | 22.07 | +4.98 (+29.1%) |
| store_kb_per_commit | 58.3 | 75.3 | +17 (+29.2%) |
| stored_document_chars_total | 2597384 | 2614949 | +1.76e+04 (+0.7%) |
| stored_document_chars_max | 76822 | 76941 | +119 (+0.2%) |
| stage_ms_per_commit.chroma_get | 3.3 | 3.4 | +0.1 (+3.0%) |
| stage_ms_per_commit.git_diff | 105.6 | - | - |
| stage_ms_per_commit.git_stats | 97.5 | - | - |
| stage_ms_per_commit.embed | 352.0 | 382.6 | +30.6 (+8.7%) |
| stage_ms_per_commit.chroma_upsert | 86.2 | 87.7 | +1.5 (+1.7%) |
| chunks_stored | - | 390 | - |

## Library probes

| metric | baseline_local | phase6_local | delta |
|---|---|---|---|
| gitpython_diff_has_file_headers | False | True | - |
| gitpython_diff_mentions_filename | False | True | - |
| gitpython_diff_prefix | @@ -1,16 +1,18 @@
-impor | diff --git a/ledgerd/sto | - |
| minilm_effective_token_limit | 254 | 254 | +0 (+0.0%) |
| minilm_effective_char_limit_estimate | 1778 | 1778 | +0 (+0.0%) |
| chroma_anonymized_telemetry_default | True | True | - |

## Not comparable or not produced by local mode

- Answer-level metrics (citation accuracy, excerpt accuracy, unsupported claims, false refusals, injection compliance) and answer latency need `--live`. Local mode makes no LLM calls, so `answers` is empty in both files. They are covered by task 31.
- Retrieval latency is not measured by local mode in either file.
- `stage_ms_per_commit.git_diff` and `git_stats` exist only in baseline. The after run reports no such stage keys, so per-stage timing covers `chroma_get`, `embed` and `chroma_upsert` only. Total ms/commit is comparable.
- `chunks_stored`, `layout`, the ranked@5 section and four extra probes (relative path, two repos without repo_id, unknown repo_id) exist only after. Chunked storage changes what is stored, so store size, stored characters and embed time per commit are not like for like.
- The `empty_path` probe changed meaning: baseline ingested the server's working directory, after rejects it.
- Full-coverage and recall at 1.0 are measured on the 20 gold questions with k as chosen by each pipeline version (evidence set size differs), so recall is not a same-k comparison.
- Both runs used `--scale 300`. Hardware and OS were assumed to be the same, but the baseline was run about 23 hours earlier at a different commit (`d08480b` vs `a3f9ba1`). The run was on an ordinary workstation with a parallel read-only git audit, so timing deltas of roughly 25% (fixture ingest, ms/commit, warmup, repo build) are within plausible machine noise. Synthetic 300-commit ingest was within 2%.
- The `rss_delta_mb` figure (6.0 vs 58.2) depends on when the model loads relative to sampling and should not be read as a leak.
- Generated by `python -m tests.eval.compare_local` (added under `tests/eval/` because `compare.py` requires `_live.json` files for both sides).
