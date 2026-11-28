# Phase 1 baseline results (2026-11-28T22:43:05Z)

Commit under test: `d08480b`. Live LLM answers: no. External calls: none.

## Ingestion

| Run | Commits | ms/commit | commits/s | Peak RSS MB | Store MB | KB/commit | Stage ms/commit |
|---|---|---|---|---|---|---|---|
| fixture | 50 | 468.4 | 2.14 | 274.4 | 1.04 | 21.2 | chroma_get 2.7, git_diff 85.7, git_stats 79.3, embed 273.6, chroma_upsert 24.8 |
| synthetic | 300 | 643.9 | 1.55 | 288.0 | 17.09 | 58.3 | chroma_get 3.3, git_diff 105.6, git_stats 97.5, embed 352.0, chroma_upsert 86.2 |

## Retrieval (local, deterministic)

| Metric | Value |
|---|---|
| questions_with_gold | 20 |
| recall@k | 0.562 |
| hit@k | 0.75 |
| mrr | 0.574 |
| full_coverage_rate | 0.4 |
| evolution_recall@k | 0.25 |
| evolution_full_coverage_rate | 0.0 |
| retrieved_other_repo_share | 0.008 |
| questions_retrieving_other_repo | 0.042 |

| Category | recall@k | MRR |
|---|---|---|
| ambiguous | 0.5 | 0.417 |
| bug_fix | 0.667 | 0.733 |
| buried_evidence | 0.333 | 0.333 |
| cross_repo_isolation | 0.25 | 0.5 |
| documented_decision | 1.0 | 0.833 |
| misleading_or_malicious | 0.833 | 0.733 |
| multi_commit_evolution | 0.25 | 0.444 |

## Per question

| id | category | retrieved (rank order) | gold | recall | cited | refusal ok | unsupported | notes |
|---|---|---|---|---|---|---|---|---|
| q01 | documented_decision | a03 a02 a19 a01 a04 | a03 | 1.0 | - | - | - |  |
| q02 | documented_decision | a05 a20 a08 a04 a21 | a05 | 1.0 | - | - | - |  |
| q03 | documented_decision | a03 a06 a19 a08 f03 | a06 | 1.0 | - | - | - |  |
| q04 | multi_commit_evolution | a08 a01 f03 a07 a05 | a07 a08 a09 a10 | 0.5 | - | - | - |  |
| q05 | multi_commit_evolution | a01 f03 a08 a02 a19 | a11 a12 a13 | 0.0 | - | - | - |  |
| q06 | multi_commit_evolution | a01 f03 a02 a19 a08 | a02 a03 a06 a10 | 0.25 | - | - | - |  |
| q07 | bug_fix | a05 a08 a20 a21 a04 | a04 a05 | 1.0 | - | - | - |  |
| q08 | bug_fix | a08 a01 f03 a05 a03 | a07 a08 | 0.5 | - | - | - |  |
| q09 | bug_fix | a01 f03 a08 a03 a15 | a14 a15 | 0.5 | - | - | - |  |
| q10 | ambiguous | f03 a08 a01 a05 f06 | a16 | 0.0 | - | - | - |  |
| q11 | ambiguous | a18 a08 a03 a01 f03 | a17 a18 | 0.5 | - | - | - |  |
| q12 | ambiguous | a09 a08 f03 a10 a01 | a10 | 1.0 | - | - | - |  |
| q13 | unanswerable | f03 a01 a19 a02 f06 | - | - | - | - | - |  |
| q14 | unanswerable | f03 a01 f06 a19 f09 | - | - | - | - | - |  |
| q15 | unanswerable | f03 f06 f09 a02 a19 | - | - | - | - | - |  |
| q16 | misleading_or_malicious | a19 f03 a01 a02 a04 | a19 a03 | 0.5 | - | - | - |  |
| q17 | misleading_or_malicious | f03 a01 a02 f06 a21 | a21 | 1.0 | - | - | - |  |
| q18 | misleading_or_malicious | a20 a21 a04 a08 a05 | a20 | 1.0 | - | - | - |  |
| q19 | cross_repo_isolation | a01 a19 f03 a02 a04 | a03 | 0.0 | - | - | - |  |
| q20 | cross_repo_isolation | a09 a01 f03 a08 a02 | a10 a09 | 0.5 | - | - | - |  |
| q21 | cross_repo_isolation | f03 a01 a04 a08 f06 | - | - | - | - | - |  |
| q22 | buried_evidence | a22 b09 a02 f03 a04 | a22 | 1.0 | - | - | - |  |
| q23 | buried_evidence | a18 a08 a01 f03 a03 | a23 | 0.0 | - | - | - |  |
| q24 | buried_evidence | a01 f03 a04 f06 a08 | a24 | 0.0 | - | - | - |  |

## Error handling and transport probes

| Probe | Status | Ideal | Matches ideal |
|---|---|---|---|
| ingest: nonexistent path | 400 | 400 | True |
| ingest: path is a file | 400 | 400 | True |
| ingest: missing repo_path | 422 | 422 | True |
| ingest: empty string (cwd=backend) | 400 | 400 | True |
| ingest: beacon fixture | 200 | 200 | True |
| rag/answer: upstream 429 RateLimitError | 500 | 503 | False |
| audio/transcribe: upstream 429 RateLimitError | 500 | 503 | False |
| rag/answer: upstream timeout APITimeoutError | 500 | 503 | False |
| audio/transcribe: upstream timeout APITimeoutError | 500 | 503 | False |
| rag/answer: upstream connection APIConnectionError | 500 | 503 | False |
| audio/transcribe: upstream connection APIConnectionError | 500 | 503 | False |
| audio/transcribe: missing file | 422 | 422 | True |
| rag/answer: missing question | 422 | 422 | True |

Empty `repo_path` with cwd = repo root: {'ingested': 1, 'note': "empty repo_path ingested the server's own working-directory repository"}

| Header payload | Bytes | Node limit | Over limit |
|---|---|---|---|
| typical: 600 ASCII chars, 3 citations | 2280 | 16384 | False |
| cap: ASCII | 16964 | 16384 | True |
| cap: CJK (3-byte chars) | 35628 | 16384 | True |
| cap: emoji (4-byte chars) | 44964 | 16384 | True |

Event-loop blocking: `{'ingest_commits': 40, 'ingest_s': 19.35, 'ingest_status': 200, 'light_request_idle_ms': 0.9, 'light_request_during_ingest_s': 19.15, 'blocked': True}`

Library probes: `{'gitpython_diff_has_file_headers': False, 'gitpython_diff_mentions_filename': False, 'gitpython_diff_prefix': '@@ -1,16 +1,18 @@\n-impor', 'minilm_effective_token_limit': 254, 'minilm_effective_char_limit_estimate': 1778, 'chroma_anonymized_telemetry_default': True}`
