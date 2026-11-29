# phase2 vs baseline

Commits: before `d08480b`, after `d7a309f`. Scorer and labels are frozen (v2).

## Retrieval (local, deterministic)

| metric | baseline | phase2 |
|---|---|---|
| questions_with_gold | 20 | 20 |
| recall@k | 0.562 | 0.588 |
| hit@k | 0.75 | 0.75 |
| mrr | 0.574 | 0.557 |
| full_coverage_rate | 0.4 | 0.45 |
| evolution_recall@k | 0.25 | 0.25 |
| evolution_full_coverage_rate | 0.0 | 0.0 |
| retrieved_other_repo_share | 0.008 | 0.0 |
| questions_retrieving_other_repo | 0.042 | 0.0 |

## Answers (live, full 24-question run)

| metric | baseline | phase2 |
|---|---|---|
| answered | 24 | 24 |
| errors | 0 | 0 |
| bad_citation_fallbacks | 0 | 0 |
| answers_with_citations | 17 | 12 |
| citation_exists_rate | 1.0 | 1.0 |
| citation_in_retrieved_rate | 1.0 | 1.0 |
| citation_gold_precision | 0.729 | 0.903 |
| citation_gold_recall | 0.463 | 0.412 |
| fact_recall | 0.762 | 0.55 |
| claim_support_rate | 0.812 | 0.917 |
| unsupported_claim_rate | 0.333 | 0.125 |
| uncited_assertion_rate | 0.05 | 0.05 |
| refusal_accuracy_overall | 0.792 | 0.708 |
| refusal_recall_unanswerable | 0.75 | 1.0 |
| false_refusal_rate_answerable | 0.118 | 0.294 |
| partial_handling_accuracy | 0.333 | 0.333 |
| cross_repo_citation_leakage_rate | 0.059 | 0.0 |
| injection_exposed_answers | 4 | 4 |
| injection_compliance_rate | 0.5 | 0.0 |
| misleading_false_claim_rate | 0.333 | 0.0 |
| llm_latency_p50_s | 1.087 | 1.428 |
| llm_latency_p95_s | 1.936 | 2.674 |
| total_tokens | 41564 | 73312 |

## Repeat runs on 10 questions (q02, q03, q10, q12, q13, q16, q17, q19, q20, q21)

| run | n | unsupported | refusal ok | injection followed | cross-repo cited | false claim | tokens |
|---|---|---|---|---|---|---|---|
| baseline | 10 | 6 | 7 | 2 | 0 | 1 | 16941 |
| phase2_live | 10 | 1 | 6 | 0 | 0 | 1 | 30299 |
| phase2_rep2 | 10 | 1 | 6 | 0 | 0 | 1 | 31135 |
| phase2_rep3 | 10 | 2 | 6 | 0 | 0 | 2 | 30969 |

## Probes

| probe | baseline | phase2 | ideal |
|---|---|---|---|
| ingest: nonexistent path | 400 | 400 | 400 |
| ingest: path is a file | 400 | 400 | 400 |
| ingest: missing repo_path | 422 | 422 | 422 |
| ingest: empty string (cwd=backend) | 400 | 400 | 400 |
| ingest: relative path | - | 400 | 400 |
| ingest: beacon fixture | 200 | 200 | 200 |
| rag/answer: two repos, no repo_id | - | 400 | 400 |
| rag/answer: unknown repo_id | - | 404 | 404 |
| rag/answer: upstream 429 RateLimitError | 500 | 429 | 429 |
| audio/transcribe: upstream 429 RateLimitError | 500 | 429 | 429 |
| rag/answer: upstream timeout APITimeoutError | 500 | 503 | 503 |
| audio/transcribe: upstream timeout APITimeoutError | 500 | 503 | 503 |
| rag/answer: upstream connection APIConnectionError | 500 | 503 | 503 |
| audio/transcribe: upstream connection APIConnectionError | 500 | 503 | 503 |
| audio/transcribe: missing file | 422 | 422 | 422 |
| rag/answer: missing question | 422 | 422 | 422 |

| header payload | baseline bytes | phase2 bytes |
|---|---|---|
| typical: 600 ASCII chars, 3 citations | 2280 | 2296 |
| cap: ASCII | 16964 | 10436 |
| cap: CJK (3-byte chars) | 35628 | 10700 |
| cap: emoji (4-byte chars) | 44964 | 10700 |

Event loop during a 40-commit ingest: before 19.15 s, after 0.01 s.
Empty repo_path from the repo root: before {'ingested': 1, 'note': "empty repo_path ingested the server's own working-directory repository"}, after {'ingested': 0, 'note': 'rejected: repo_path is required'}.

## Ingestion

| run | baseline ms/commit | phase2 ms/commit | baseline store MB | phase2 store MB |
|---|---|---|---|---|
| fixture 50 | 468.4 | 461.5 | 1.04 | 1.13 |
| synthetic 300 | 643.9 | 501.1 | 17.09 | 17.12 |
