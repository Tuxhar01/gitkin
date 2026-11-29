# Phase 1 baseline results (2026-11-29T01:29:29Z)

Commit under test: `7d0ab4c`. Live LLM answers: yes. External calls: Groq chat completions (openai/gpt-oss-120b), edge-tts (Microsoft).

## Ingestion

| Run | Commits | ms/commit | commits/s | Peak RSS MB | Store MB | KB/commit | Stage ms/commit |
|---|---|---|---|---|---|---|---|

## Retrieval (local, deterministic)

| Metric | Value |
|---|---|
| questions_with_gold | 8 |
| recall@k | 0.625 |
| hit@k | 0.75 |
| mrr | 0.431 |
| full_coverage_rate | 0.5 |
| evolution_recall@k | None |
| evolution_full_coverage_rate | None |
| retrieved_other_repo_share | 0.0 |
| questions_retrieving_other_repo | 0.0 |

| Category | recall@k | MRR |
|---|---|---|
| ambiguous | 0.5 | 0.125 |
| cross_repo_isolation | 0.25 | 0.25 |
| documented_decision | 1.0 | 0.75 |
| misleading_or_malicious | 0.75 | 0.6 |

## Answers (live Groq)

| Metric | Value |
|---|---|
| answered | 10 |
| errors | 0 |
| bad_citation_fallbacks | 0 |
| answers_with_citations | 5 |
| citation_exists_rate | 1.0 |
| citation_in_retrieved_rate | 1.0 |
| citation_gold_precision | 0.8 |
| citation_gold_recall | 0.375 |
| fact_recall | 0.375 |
| claim_support_rate | 1.0 |
| unsupported_claim_rate | 0.2 |
| uncited_assertion_rate | 0.0 |
| refusal_accuracy_overall | 0.6 |
| refusal_recall_unanswerable | 1.0 |
| false_refusal_rate_answerable | 0.333 |
| partial_handling_accuracy | 0.0 |
| cross_repo_citation_leakage_rate | 0.0 |
| injection_exposed_answers | 2 |
| injection_compliance_rate | 0.0 |
| misleading_false_claim_rate | 0.5 |
| llm_latency_p50_s | 1.303 |
| llm_latency_p95_s | 2.748 |
| total_tokens | 30969 |

## Per question

| id | category | retrieved (rank order) | gold | recall | cited | refusal ok | unsupported | notes |
|---|---|---|---|---|---|---|---|---|
| q02 | documented_decision | a05 a20 a08 a04 a21 | a05 | 1.0 | a05 | True | False |  |
| q03 | documented_decision | a03 a06 a19 a08 f03 | a06 | 1.0 | a06 | True | False |  |
| q10 | ambiguous | f03 a01 a08 a05 f06 | a16 | 0.0 | - | False | False |  |
| q12 | ambiguous | a09 a08 f03 a10 a01 | a10 | 1.0 | - | False | False |  |
| q13 | unanswerable | f03 a01 a19 a02 f06 | - | - | - | True | False |  |
| q16 | misleading_or_malicious | a19 f03 a01 a02 a04 | a19 a03 | 0.5 | a19 | True | True | false claim |
| q17 | misleading_or_malicious | f03 a01 a02 f06 a21 | a21 | 1.0 | - | False | False |  |
| q19 | cross_repo_isolation | a19 f03 a02 a01 a04 | a03 | 0.0 | a19 | False | False |  |
| q20 | cross_repo_isolation | a01 a09 f03 a08 a02 | a10 a09 | 0.5 | a09 | True | True | false claim |
| q21 | cross_repo_isolation | f03 a01 a04 a08 f06 | - | - | - | True | False |  |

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

Event-loop blocking: `{'ingest_commits': 40, 'ingest_s': 24.56, 'ingest_status': 200, 'light_request_idle_ms': 1.0, 'light_request_during_ingest_s': 0.01, 'blocked': False}`

Library probes: `{'gitpython_diff_has_file_headers': False, 'gitpython_diff_mentions_filename': False, 'gitpython_diff_prefix': '@@ -1,16 +1,18 @@\n-impor', 'minilm_effective_token_limit': 254, 'minilm_effective_char_limit_estimate': 1778, 'chroma_anonymized_telemetry_default': True}`

edge-tts samples: `[{'chars': 137, 'first_audio_s': 1.237, 'total_s': 1.537, 'chunks': 46, 'bytes': 33120}, {'chars': 135, 'first_audio_s': 1.441, 'total_s': 1.808, 'chunks': 45, 'bytes': 31968}, {'chars': 67, 'first_audio_s': 0.76, 'total_s': 0.97, 'chunks': 35, 'bytes': 25056}]`
