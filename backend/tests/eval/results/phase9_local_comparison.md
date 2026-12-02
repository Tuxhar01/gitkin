# phase9_local vs phase6_local (local, deterministic)

Commits: before `a3f9ba1` (2026-11-29T21:34:01Z), after `62f621e` (2026-12-02T01:42:37Z). Both runs live=False/False.

## Retrieval

| metric | phase6_local | phase9_local | delta |
|---|---|---|---|
| questions_with_gold | 20 | 20 | +0 (+0.0%) |
| recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| hit@k | 1.0 | 1.0 | +0 (+0.0%) |
| mrr | 0.569 | 0.569 | +0 (+0.0%) |
| full_coverage_rate | 1.0 | 1.0 | +0 (+0.0%) |
| evolution_recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| evolution_full_coverage_rate | 1.0 | 1.0 | +0 (+0.0%) |
| retrieved_other_repo_share | 0.0 | 0.0 | +0 |
| questions_retrieving_other_repo | 0.0 | 0.0 | +0 |
| by_category.ambiguous.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.ambiguous.mrr | 0.423 | 0.423 | +0 (+0.0%) |
| by_category.bug_fix.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.bug_fix.mrr | 0.511 | 0.511 | +0 (+0.0%) |
| by_category.buried_evidence.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.buried_evidence.mrr | 0.404 | 0.404 | +0 (+0.0%) |
| by_category.cross_repo_isolation.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.cross_repo_isolation.mrr | 0.35 | 0.35 | +0 (+0.0%) |
| by_category.documented_decision.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.documented_decision.mrr | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.misleading_or_malicious.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.misleading_or_malicious.mrr | 0.833 | 0.833 | +0 (+0.0%) |
| by_category.multi_commit_evolution.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.multi_commit_evolution.mrr | 0.389 | 0.389 | +0 (+0.0%) |

## Fused ranking top 5 (after only)

| metric | phase6_local | phase9_local | delta |
|---|---|---|---|
| questions_with_gold | 20 | 20 | +0 (+0.0%) |
| recall@k | 0.9 | 0.9 | +0 (+0.0%) |
| hit@k | 0.9 | 0.9 | +0 (+0.0%) |
| mrr | 0.81 | 0.81 | +0 (+0.0%) |
| full_coverage_rate | 0.9 | 0.9 | +0 (+0.0%) |
| evolution_recall@k | 0.667 | 0.667 | +0 (+0.0%) |
| evolution_full_coverage_rate | 0.667 | 0.667 | +0 (+0.0%) |
| retrieved_other_repo_share | 0.0 | 0.0 | +0 |
| questions_retrieving_other_repo | 0.0 | 0.0 | +0 |
| by_category.ambiguous.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.ambiguous.mrr | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.bug_fix.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.bug_fix.mrr | 0.833 | 0.833 | +0 (+0.0%) |
| by_category.buried_evidence.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.buried_evidence.mrr | 0.733 | 0.733 | +0 (+0.0%) |
| by_category.cross_repo_isolation.recall@k | 0.5 | 0.5 | +0 (+0.0%) |
| by_category.cross_repo_isolation.mrr | 0.5 | 0.5 | +0 (+0.0%) |
| by_category.documented_decision.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.documented_decision.mrr | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.misleading_or_malicious.recall@k | 1.0 | 1.0 | +0 (+0.0%) |
| by_category.misleading_or_malicious.mrr | 0.833 | 0.833 | +0 (+0.0%) |
| by_category.multi_commit_evolution.recall@k | 0.667 | 0.667 | +0 (+0.0%) |
| by_category.multi_commit_evolution.mrr | 0.667 | 0.667 | +0 (+0.0%) |

## HTTP probes (status)

| probe | before status | after status | ideal | after matches ideal |
|---|---|---|---|---|
| ingest: nonexistent path | 400 | 400 | 400 | True |
| ingest: path is a file | 400 | 400 | 400 | True |
| ingest: missing repo_path | 422 | 422 | 422 | True |
| ingest: empty string (cwd=backend) | 400 | 400 | 400 | True |
| ingest: relative path | 400 | 400 | 400 | True |
| ingest: beacon fixture | 200 | 200 | 200 | True |
| rag/answer: two repos, no repo_id | 400 | 400 | 400 | True |
| rag/answer: unknown repo_id | 404 | 404 | 404 | True |
| rag/answer: upstream 429 RateLimitError | 429 | 503 | 429 | False |
| audio/transcribe: upstream 429 RateLimitError | 429 | 503 | 429 | False |
| rag/answer: upstream timeout APITimeoutError | 503 | 503 | 503 | True |
| audio/transcribe: upstream timeout APITimeoutError | 503 | 503 | 503 | True |
| rag/answer: upstream connection APIConnectionError | 503 | 503 | 503 | True |
| audio/transcribe: upstream connection APIConnectionError | 503 | 503 | 503 | True |
| audio/transcribe: missing file | 422 | 422 | 422 | True |
| rag/answer: missing question | 422 | 422 | 422 | True |

## Header byte sizes

| metric | phase6_local | phase9_local | delta |
|---|---|---|---|
| typical: 600 ASCII chars, 3 citations.header_bytes | 2314 | 2314 | +0 (+0.0%) |
| typical: 600 ASCII chars, 3 citations.node_limit | 16384 | 16384 | +0 (+0.0%) |
| typical: 600 ASCII chars, 3 citations.over_limit | False | False | - |
| cap: ASCII.header_bytes | 9190 | 9190 | +0 (+0.0%) |
| cap: ASCII.node_limit | 16384 | 16384 | +0 (+0.0%) |
| cap: ASCII.over_limit | False | False | - |
| cap: CJK (3-byte chars).header_bytes | 9454 | 9454 | +0 (+0.0%) |
| cap: CJK (3-byte chars).node_limit | 16384 | 16384 | +0 (+0.0%) |
| cap: CJK (3-byte chars).over_limit | False | False | - |
| cap: emoji (4-byte chars).header_bytes | 9454 | 9454 | +0 (+0.0%) |
| cap: emoji (4-byte chars).node_limit | 16384 | 16384 | +0 (+0.0%) |
| cap: emoji (4-byte chars).over_limit | False | False | - |

## Event loop and empty path

| metric | phase6_local | phase9_local | delta |
|---|---|---|---|
| event_loop.ingest_commits | 40 | 40 | +0 (+0.0%) |
| event_loop.ingest_s | 26.19 | 18.65 | -7.54 (-28.8%) |
| event_loop.ingest_status | 200 | 200 | +0 (+0.0%) |
| event_loop.light_request_idle_ms | 1.4 | 1.0 | -0.4 (-28.6%) |
| event_loop.light_request_during_ingest_s | 0.01 | 0.02 | +0.01 (+100.0%) |
| event_loop.blocked | False | False | - |
| empty_path.ingested | 0 | 0 | +0 |
| empty_path.note | rejected: repo_path is required | rejected: repo_path is required | - |

## Fixture ingest

| metric | phase6_local | phase9_local | delta |
|---|---|---|---|
| ledgerd.ingested | 50 | 50 | +0 (+0.0%) |
| ledgerd.skipped | 0 | 0 | +0 |
| ledgerd.errors | 0 | 0 | +0 |
| ledgerd.seconds | 27.61 | 22.56 | -5.05 (-18.3%) |
| ledgerd.layout | per-repository collections + hunk chunks | per-repository collections + hunk chunks | - |
| beacon.ingested | 10 | 10 | +0 (+0.0%) |
| beacon.skipped | 0 | 0 | +0 |
| beacon.errors | 0 | 0 | +0 |
| beacon.seconds | 5.48 | 4.47 | -1.01 (-18.4%) |
| beacon.layout | per-repository collections + hunk chunks | per-repository collections + hunk chunks | - |

## Library probes

| metric | phase6_local | phase9_local | delta |
|---|---|---|---|
| gitpython_diff_has_file_headers | True | True | - |
| gitpython_diff_mentions_filename | True | True | - |
| gitpython_diff_prefix | diff --git a/ledgerd/sto | diff --git a/ledgerd/sto | - |
| minilm_effective_token_limit | 254 | 254 | +0 (+0.0%) |
| minilm_effective_char_limit_estimate | 1778 | 1778 | +0 (+0.0%) |
| chroma_anonymized_telemetry_default | True | True | - |
