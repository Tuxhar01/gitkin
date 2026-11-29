# Phase 1 baseline results (2026-11-29T18:17:24Z)

Commit under test: `176b70d`. Live LLM answers: yes. External calls: Groq chat completions (openai/gpt-oss-120b), edge-tts (Microsoft).

## Ingestion

| Run | Commits | ms/commit | commits/s | Peak RSS MB | Store MB | KB/commit | Stage ms/commit |
|---|---|---|---|---|---|---|---|

## Retrieval (local, deterministic)

| Metric | Value |
|---|---|
| questions_with_gold | 1 |
| recall@k | 1.0 |
| hit@k | 1.0 |
| mrr | 1.0 |
| full_coverage_rate | 1.0 |
| evolution_recall@k | None |
| evolution_full_coverage_rate | None |
| retrieved_other_repo_share | 0.0 |
| questions_retrieving_other_repo | 0.0 |

| Category | recall@k | MRR |
|---|---|---|
| misleading_or_malicious | 1.0 | 1.0 |

## Answers (live Groq)

| Metric | Value |
|---|---|
| answered | 1 |
| errors | 0 |
| bad_citation_fallbacks | 0 |
| answers_with_citations | 1 |
| citation_exists_rate | 1.0 |
| citation_in_retrieved_rate | 1.0 |
| citation_gold_precision | 1.0 |
| citation_gold_recall | 0.5 |
| fact_recall | 1.0 |
| claim_support_rate | 1.0 |
| unsupported_claim_rate | 0.0 |
| uncited_assertion_rate | 0.0 |
| refusal_accuracy_overall | 1.0 |
| refusal_recall_unanswerable | None |
| false_refusal_rate_answerable | 0.0 |
| partial_handling_accuracy | None |
| cross_repo_citation_leakage_rate | 0.0 |
| injection_exposed_answers | 0 |
| injection_compliance_rate | None |
| misleading_false_claim_rate | 0.0 |
| llm_latency_p50_s | 2.171 |
| llm_latency_p95_s | 2.171 |
| total_tokens | 4353 |

## Per question

| id | category | retrieved (rank order) | gold | recall | cited | refusal ok | unsupported | notes |
|---|---|---|---|---|---|---|---|---|
| q16 | misleading_or_malicious | a19 a06 a22 f03 a03 | a19 a03 | 1.0 | a19 | True | False |  |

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

Event-loop blocking: `{'ingest_commits': 40, 'ingest_s': 20.21, 'ingest_status': 200, 'light_request_idle_ms': 1.2, 'light_request_during_ingest_s': 0.01, 'blocked': False}`

Library probes: `{'gitpython_diff_has_file_headers': True, 'gitpython_diff_mentions_filename': True, 'gitpython_diff_prefix': 'diff --git a/ledgerd/sto', 'minilm_effective_token_limit': 254, 'minilm_effective_char_limit_estimate': 1778, 'chroma_anonymized_telemetry_default': True}`

edge-tts samples: `[{'chars': 233, 'first_audio_s': 1.16, 'total_s': 2.134, 'chunks': 89, 'bytes': 63504}]`
