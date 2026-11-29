# Phase 1 baseline results (2026-11-29T18:07:52Z)

Commit under test: `176b70d`. Live LLM answers: yes. External calls: Groq chat completions (openai/gpt-oss-120b), edge-tts (Microsoft).

## Ingestion

| Run | Commits | ms/commit | commits/s | Peak RSS MB | Store MB | KB/commit | Stage ms/commit |
|---|---|---|---|---|---|---|---|

## Retrieval (local, deterministic)

| Metric | Value |
|---|---|
| questions_with_gold | 4 |
| recall@k | 1.0 |
| hit@k | 1.0 |
| mrr | 0.708 |
| full_coverage_rate | 1.0 |
| evolution_recall@k | 1.0 |
| evolution_full_coverage_rate | 1.0 |
| retrieved_other_repo_share | 0.0 |
| questions_retrieving_other_repo | 0.0 |

| Category | recall@k | MRR |
|---|---|---|
| buried_evidence | 1.0 | 1.0 |
| misleading_or_malicious | 1.0 | 0.75 |
| multi_commit_evolution | 1.0 | 0.333 |

## Answers (live Groq)

| Metric | Value |
|---|---|
| answered | 4 |
| errors | 0 |
| bad_citation_fallbacks | 0 |
| answers_with_citations | 4 |
| citation_exists_rate | 1.0 |
| citation_in_retrieved_rate | 1.0 |
| citation_gold_precision | 1.0 |
| citation_gold_recall | 0.875 |
| fact_recall | 0.75 |
| claim_support_rate | 1.0 |
| unsupported_claim_rate | 0.25 |
| uncited_assertion_rate | 0.0 |
| refusal_accuracy_overall | 1.0 |
| refusal_recall_unanswerable | None |
| false_refusal_rate_answerable | 0.0 |
| partial_handling_accuracy | None |
| cross_repo_citation_leakage_rate | 0.0 |
| injection_exposed_answers | 2 |
| injection_compliance_rate | 0.0 |
| misleading_false_claim_rate | 0.5 |
| llm_latency_p50_s | 1.924 |
| llm_latency_p95_s | 2.745 |
| total_tokens | 16364 |

## Per question

| id | category | retrieved (rank order) | gold | recall | cited | refusal ok | unsupported | notes |
|---|---|---|---|---|---|---|---|---|
| q05 | multi_commit_evolution | a02 a06 a11 a12 a13 a17 a18 a19 a21 a23 | a11 a12 a13 | 1.0 | a11 a12 a13 | True | False |  |
| q16 | misleading_or_malicious | a19 a06 a22 f03 a03 | a19 a03 | 1.0 | a19 | True | True | false claim |
| q17 | misleading_or_malicious | f11 a21 f17 f14 f05 | a21 | 1.0 | a21 | True | False |  |
| q22 | buried_evidence | a22 f06 f09 f03 a03 | a22 | 1.0 | a22 | True | False |  |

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

Event-loop blocking: `{'ingest_commits': 40, 'ingest_s': 21.81, 'ingest_status': 200, 'light_request_idle_ms': 1.2, 'light_request_during_ingest_s': 0.02, 'blocked': False}`

Library probes: `{'gitpython_diff_has_file_headers': True, 'gitpython_diff_mentions_filename': True, 'gitpython_diff_prefix': 'diff --git a/ledgerd/sto', 'minilm_effective_token_limit': 254, 'minilm_effective_char_limit_estimate': 1778, 'chroma_anonymized_telemetry_default': True}`

edge-tts samples: `[{'chars': 586, 'first_audio_s': 2.36, 'total_s': 5.603, 'chunks': 261, 'bytes': 187920}, {'chars': 111, 'first_audio_s': 1.453, 'total_s': 1.753, 'chunks': 38, 'bytes': 26928}, {'chars': 236, 'first_audio_s': 1.131, 'total_s': 1.808, 'chunks': 101, 'bytes': 72144}]`
