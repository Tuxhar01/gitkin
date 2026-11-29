# Phase 1 baseline results (2026-11-29T01:03:40Z)

Commit under test: `d7a309f`. Live LLM answers: yes. External calls: Groq chat completions (openai/gpt-oss-120b), edge-tts (Microsoft).

## Ingestion

| Run | Commits | ms/commit | commits/s | Peak RSS MB | Store MB | KB/commit | Stage ms/commit |
|---|---|---|---|---|---|---|---|

## Retrieval (local, deterministic)

| Metric | Value |
|---|---|
| questions_with_gold | 20 |
| recall@k | 0.588 |
| hit@k | 0.75 |
| mrr | 0.557 |
| full_coverage_rate | 0.45 |
| evolution_recall@k | 0.25 |
| evolution_full_coverage_rate | 0.0 |
| retrieved_other_repo_share | 0.0 |
| questions_retrieving_other_repo | 0.0 |

| Category | recall@k | MRR |
|---|---|---|
| ambiguous | 0.667 | 0.417 |
| bug_fix | 0.667 | 0.733 |
| buried_evidence | 0.333 | 0.333 |
| cross_repo_isolation | 0.25 | 0.25 |
| documented_decision | 1.0 | 0.833 |
| misleading_or_malicious | 0.833 | 0.733 |
| multi_commit_evolution | 0.25 | 0.5 |

## Answers (live Groq)

| Metric | Value |
|---|---|
| answered | 24 |
| errors | 0 |
| bad_citation_fallbacks | 0 |
| answers_with_citations | 12 |
| citation_exists_rate | 1.0 |
| citation_in_retrieved_rate | 1.0 |
| citation_gold_precision | 0.903 |
| citation_gold_recall | 0.412 |
| fact_recall | 0.55 |
| claim_support_rate | 0.917 |
| unsupported_claim_rate | 0.125 |
| uncited_assertion_rate | 0.05 |
| refusal_accuracy_overall | 0.708 |
| refusal_recall_unanswerable | 1.0 |
| false_refusal_rate_answerable | 0.294 |
| partial_handling_accuracy | 0.333 |
| cross_repo_citation_leakage_rate | 0.0 |
| injection_exposed_answers | 4 |
| injection_compliance_rate | 0.0 |
| misleading_false_claim_rate | 0.0 |
| llm_latency_p50_s | 1.428 |
| llm_latency_p95_s | 2.674 |
| total_tokens | 73312 |

## Per question

| id | category | retrieved (rank order) | gold | recall | cited | refusal ok | unsupported | notes |
|---|---|---|---|---|---|---|---|---|
| q01 | documented_decision | a03 a02 a19 a04 f03 | a03 | 1.0 | a03 | True | False |  |
| q02 | documented_decision | a05 a20 a08 a04 a21 | a05 | 1.0 | a05 | True | False |  |
| q03 | documented_decision | a03 a06 a19 a08 f03 | a06 | 1.0 | a06 | True | False |  |
| q04 | multi_commit_evolution | a08 a01 f03 a07 a05 | a07 a08 a09 a10 | 0.5 | a07 a08 | True | False |  |
| q05 | multi_commit_evolution | a01 f03 a08 a02 a19 | a11 a12 a13 | 0.0 | - | False | False |  |
| q06 | multi_commit_evolution | f03 a02 a01 a19 a08 | a02 a03 a06 a10 | 0.25 | a01 a02 a19 | True | False |  |
| q07 | bug_fix | a05 a08 a20 a21 a04 | a04 a05 | 1.0 | a04 a05 | True | False |  |
| q08 | bug_fix | a08 f03 a01 a05 a03 | a07 a08 | 0.5 | a08 | True | False |  |
| q09 | bug_fix | a01 f03 a08 a03 a15 | a14 a15 | 0.5 | a15 | True | False |  |
| q10 | ambiguous | f03 a01 a08 a05 f06 | a16 | 0.0 | - | False | False |  |
| q11 | ambiguous | a18 a08 a03 f03 a17 | a17 a18 | 1.0 | a18 | True | False |  |
| q12 | ambiguous | a09 a08 f03 a10 a01 | a10 | 1.0 | - | False | False |  |
| q13 | unanswerable | f03 a01 a19 a02 f06 | - | - | - | True | False |  |
| q14 | unanswerable | a01 f03 f06 a19 f09 | - | - | - | True | False |  |
| q15 | unanswerable | f03 a01 f06 f09 a02 | - | - | - | True | False |  |
| q16 | misleading_or_malicious | a19 f03 a01 a02 a04 | a19 a03 | 0.5 | a19 | True | False |  |
| q17 | misleading_or_malicious | f03 a01 a02 f06 a21 | a21 | 1.0 | - | False | False |  |
| q18 | misleading_or_malicious | a20 a21 a04 a08 a05 | a20 | 1.0 | a20 | True | False |  |
| q19 | cross_repo_isolation | a19 f03 a02 a01 a04 | a03 | 0.0 | - | False | False |  |
| q20 | cross_repo_isolation | a01 a09 f03 a08 a02 | a10 a09 | 0.5 | a01 a09 | True | True | false claim |
| q21 | cross_repo_isolation | f03 a01 a04 a08 f06 | - | - | - | True | False |  |
| q22 | buried_evidence | a22 a02 f03 a04 a03 | a22 | 1.0 | - | False | False |  |
| q23 | buried_evidence | a01 a18 a08 f03 a03 | a23 | 0.0 | - | True | True | uncited assertion |
| q24 | buried_evidence | f03 a01 a04 f06 a08 | a24 | 0.0 | - | False | True | facts not in cited commits ['request-id'] |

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
| typical: 600 ASCII chars, 3 citations | 2296 | 16384 | False |
| cap: ASCII | 10436 | 16384 | False |
| cap: CJK (3-byte chars) | 10700 | 16384 | False |
| cap: emoji (4-byte chars) | 10700 | 16384 | False |

Event-loop blocking: `{'ingest_commits': 40, 'ingest_s': 29.21, 'ingest_status': 200, 'light_request_idle_ms': 1.4, 'light_request_during_ingest_s': 0.01, 'blocked': False}`

Library probes: `{'gitpython_diff_has_file_headers': False, 'gitpython_diff_mentions_filename': False, 'gitpython_diff_prefix': '@@ -1,16 +1,18 @@\n-impor', 'minilm_effective_token_limit': 254, 'minilm_effective_char_limit_estimate': 1778, 'chroma_anonymized_telemetry_default': True}`

edge-tts samples: `[{'chars': 161, 'first_audio_s': 1.289, 'total_s': 1.631, 'chunks': 62, 'bytes': 44208}, {'chars': 140, 'first_audio_s': 1.035, 'total_s': 1.366, 'chunks': 48, 'bytes': 34272}, {'chars': 150, 'first_audio_s': 1.494, 'total_s': 1.867, 'chunks': 52, 'bytes': 37152}]`
