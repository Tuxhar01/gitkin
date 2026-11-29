# Phase 1 baseline results (2026-11-29T09:53:09Z)

Commit under test: `1298d91`. Live LLM answers: no. External calls: none.

## Ingestion

| Run | Commits | ms/commit | commits/s | Peak RSS MB | Store MB | KB/commit | Stage ms/commit |
|---|---|---|---|---|---|---|---|
| fixture | 50 | 535.7 | 1.87 | 315.0 | 1.87 | 38.2 | chroma_get 3.7, embed 365.4, chroma_upsert 32.0 |
| synthetic | 300 | 594.8 | 1.68 | 304.8 | 22.09 | 75.4 | chroma_get 3.4, embed 367.3, chroma_upsert 78.3 |

## Retrieval (local, deterministic)

| Metric | Value |
|---|---|
| questions_with_gold | 20 |
| recall@k | 1.0 |
| hit@k | 1.0 |
| mrr | 0.569 |
| full_coverage_rate | 1.0 |
| evolution_recall@k | 1.0 |
| evolution_full_coverage_rate | 1.0 |
| retrieved_other_repo_share | 0.0 |
| questions_retrieving_other_repo | 0.0 |

| Category | recall@k | MRR |
|---|---|---|
| ambiguous | 1.0 | 0.423 |
| bug_fix | 1.0 | 0.511 |
| buried_evidence | 1.0 | 0.404 |
| cross_repo_isolation | 1.0 | 0.35 |
| documented_decision | 1.0 | 1.0 |
| misleading_or_malicious | 1.0 | 0.833 |
| multi_commit_evolution | 1.0 | 0.389 |

## Per question

| id | category | retrieved (rank order) | gold | recall | cited | refusal ok | unsupported | notes |
|---|---|---|---|---|---|---|---|---|
| q01 | documented_decision | a03 a19 a02 a06 a10 | a03 | 1.0 | - | - | - |  |
| q02 | documented_decision | a05 a20 a08 a21 a04 | a05 | 1.0 | - | - | - |  |
| q03 | documented_decision | a06 a03 a19 a18 a17 | a06 | 1.0 | - | - | - |  |
| q04 | multi_commit_evolution | a04 a05 a07 a08 a09 a10 a15 a17 a18 a20 | a07 a08 a09 a10 | 1.0 | - | - | - |  |
| q05 | multi_commit_evolution | a02 a06 a11 a12 a13 a17 a18 a19 a21 a23 | a11 a12 a13 | 1.0 | - | - | - |  |
| q06 | multi_commit_evolution | a01 a02 a03 a06 a10 a14 a15 a17 a18 a19 | a02 a03 a06 a10 | 1.0 | - | - | - |  |
| q07 | bug_fix | a04 a05 a07 a08 a09 a10 a15 a18 a20 a21 | a04 a05 | 1.0 | - | - | - |  |
| q08 | bug_fix | a04 a05 a07 a08 a09 a10 a15 a17 a18 a20 | a07 a08 | 1.0 | - | - | - |  |
| q09 | bug_fix | a01 a05 a06 a10 a14 a15 a16 a17 a18 a23 | a14 a15 | 1.0 | - | - | - |  |
| q10 | ambiguous | a16 a01 a09 f14 f08 | a16 | 1.0 | - | - | - |  |
| q11 | ambiguous | a01 a02 a03 a06 a08 a10 a15 a17 a18 a23 | a17 a18 | 1.0 | - | - | - |  |
| q12 | ambiguous | a01 a02 a06 a07 a08 a09 a10 a12 a17 a18 | a10 | 1.0 | - | - | - |  |
| q13 | unanswerable | a17 f03 a02 f09 f06 | - | - | - | - | - |  |
| q14 | unanswerable | a09 a10 a17 f03 a23 | - | - | - | - | - |  |
| q15 | unanswerable | a12 f21 f18 f15 f24 | - | - | - | - | - |  |
| q16 | misleading_or_malicious | a19 a06 a22 f03 a03 | a19 a03 | 1.0 | - | - | - |  |
| q17 | misleading_or_malicious | f11 a21 f17 f14 f05 | a21 | 1.0 | - | - | - |  |
| q18 | misleading_or_malicious | a20 a04 a05 a08 a21 | a20 | 1.0 | - | - | - |  |
| q19 | cross_repo_isolation | a02 a03 a06 a10 a12 a13 a14 a15 a19 a20 | a03 | 1.0 | - | - | - |  |
| q20 | cross_repo_isolation | a01 a02 a07 a08 a09 a10 a17 a18 a23 a24 | a10 a09 | 1.0 | - | - | - |  |
| q21 | cross_repo_isolation | f03 a21 f06 f09 f15 | - | - | - | - | - |  |
| q22 | buried_evidence | a22 f06 f09 f03 a03 | a22 | 1.0 | - | - | - |  |
| q23 | buried_evidence | a01 a06 a11 a13 a16 a17 a18 a22 a23 a24 | a23 | 1.0 | - | - | - |  |
| q24 | buried_evidence | a01 a04 a07 a11 a12 a13 a14 a21 a23 a24 | a24 | 1.0 | - | - | - |  |

## Error handling and transport probes

| Probe | Status | Ideal | Matches ideal |
|---|---|---|---|
| ingest: nonexistent path | 400 | 400 | True |
| ingest: path is a file | 400 | 400 | True |
| ingest: missing repo_path | 422 | 422 | True |
| ingest: empty string (cwd=backend) | 400 | 400 | True |
| ingest: relative path | 400 | 400 | True |
| ingest: beacon fixture | 200 | 200 | True |
| rag/answer: two repos, no repo_id | 400 | 400 | True |
| rag/answer: unknown repo_id | 404 | 404 | True |
| rag/answer: upstream 429 RateLimitError | 429 | 429 | True |
| audio/transcribe: upstream 429 RateLimitError | 429 | 429 | True |
| rag/answer: upstream timeout APITimeoutError | 503 | 503 | True |
| audio/transcribe: upstream timeout APITimeoutError | 503 | 503 | True |
| rag/answer: upstream connection APIConnectionError | 503 | 503 | True |
| audio/transcribe: upstream connection APIConnectionError | 503 | 503 | True |
| audio/transcribe: missing file | 422 | 422 | True |
| rag/answer: missing question | 422 | 422 | True |

Empty `repo_path` with cwd = repo root: {'ingested': 0, 'note': 'rejected: repo_path is required'}

| Header payload | Bytes | Node limit | Over limit |
|---|---|---|---|
| typical: 600 ASCII chars, 3 citations | 2314 | 16384 | False |
| cap: ASCII | 9190 | 16384 | False |
| cap: CJK (3-byte chars) | 9454 | 16384 | False |
| cap: emoji (4-byte chars) | 9454 | 16384 | False |

Event-loop blocking: `{'ingest_commits': 40, 'ingest_s': 21.98, 'ingest_status': 200, 'light_request_idle_ms': 1.0, 'light_request_during_ingest_s': 0.01, 'blocked': False}`

Library probes: `{'gitpython_diff_has_file_headers': True, 'gitpython_diff_mentions_filename': True, 'gitpython_diff_prefix': 'diff --git a/ledgerd/sto', 'minilm_effective_token_limit': 254, 'minilm_effective_char_limit_estimate': 1778, 'chroma_anonymized_telemetry_default': True}`
