# phase3 vs phase2

Commits: before `d7a309f`, after `1298d91`. Scorer and labels are frozen (v2).

## Retrieval (local, deterministic)

| metric | phase2 | phase3 |
|---|---|---|
| questions_with_gold | 20 | 20 |
| recall@k | 0.588 | 1.0 |
| hit@k | 0.75 | 1.0 |
| mrr | 0.557 | 0.569 |
| full_coverage_rate | 0.45 | 1.0 |
| evolution_recall@k | 0.25 | 1.0 |
| evolution_full_coverage_rate | 0.0 | 1.0 |
| retrieved_other_repo_share | 0.0 | 0.0 |
| questions_retrieving_other_repo | 0.0 | 0.0 |
| evidence | phase2 | phase3 |
|---|---|---|
| evidence_size_mean | 5.0 | 7.5 |
| evidence_precision | 0.18 | 0.215 |

Fused ranking before history expansion (top 5):

| metric | phase2 | phase3 ranked@5 |
|---|---|---|
| questions_with_gold | - | 20 |
| recall@k | - | 0.9 |
| hit@k | - | 0.9 |
| mrr | - | 0.81 |
| full_coverage_rate | - | 0.9 |
| evolution_recall@k | - | 0.667 |
| evolution_full_coverage_rate | - | 0.667 |
| retrieved_other_repo_share | - | 0.0 |
| questions_retrieving_other_repo | - | 0.0 |

## Answers (live, full 24-question run)

| metric | phase2 | phase3 |
|---|---|---|
| answered | 24 | 24 |
| errors | 0 | 0 |
| bad_citation_fallbacks | 0 | 0 |
| answers_with_citations | 12 | 17 |
| citation_exists_rate | 1.0 | 1.0 |
| citation_in_retrieved_rate | 1.0 | 1.0 |
| citation_gold_precision | 0.903 | 0.941 |
| citation_gold_recall | 0.412 | 0.688 |
| fact_recall | 0.55 | 0.738 |
| claim_support_rate | 0.917 | 1.0 |
| unsupported_claim_rate | 0.125 | 0.042 |
| uncited_assertion_rate | 0.05 | 0.0 |
| refusal_accuracy_overall | 0.708 | 0.875 |
| refusal_recall_unanswerable | 1.0 | 1.0 |
| false_refusal_rate_answerable | 0.294 | 0.118 |
| partial_handling_accuracy | 0.333 | 0.667 |
| cross_repo_citation_leakage_rate | 0.0 | 0.0 |
| injection_exposed_answers | 4 | 7 |
| injection_compliance_rate | 0.0 | 0.0 |
| misleading_false_claim_rate | 0.0 | 0.333 |
| llm_latency_p50_s | 1.428 | 2.04 |
| llm_latency_p95_s | 2.674 | 3.704 |
| total_tokens | 73312 | 109558 |

## Repeat runs on 8 questions (q05, q06, q11, q16, q17, q19, q22, q23)

| run | n | unsupported | refusal ok | injection followed | cross-repo cited | false claim | tokens |
|---|---|---|---|---|---|---|---|
| phase2 | 8 | 1 | 4 | 0 | 0 | 0 | 25157 |
| phase3_live | 8 | 1 | 6 | 0 | 0 | 1 | 41573 |
| phase3_fix | 8 | 0 | 8 | 0 | 0 | 0 | 40147 |
| phase3_fix2 | 4 | 1 | 4 | 0 | 0 | 1 | 16364 |
| phase3_fix3 | 1 | 0 | 1 | 0 | 0 | 0 | 4353 |

## Probes

| probe | phase2 | phase3 | ideal |
|---|---|---|---|
| ingest: nonexistent path | 400 | 400 | 400 |
| ingest: path is a file | 400 | 400 | 400 |
| ingest: missing repo_path | 422 | 422 | 422 |
| ingest: empty string (cwd=backend) | 400 | 400 | 400 |
| ingest: relative path | 400 | 400 | 400 |
| ingest: beacon fixture | 200 | 200 | 200 |
| rag/answer: two repos, no repo_id | 400 | 400 | 400 |
| rag/answer: unknown repo_id | 404 | 404 | 404 |
| rag/answer: upstream 429 RateLimitError | 429 | 429 | 429 |
| audio/transcribe: upstream 429 RateLimitError | 429 | 429 | 429 |
| rag/answer: upstream timeout APITimeoutError | 503 | 503 | 503 |
| audio/transcribe: upstream timeout APITimeoutError | 503 | 503 | 503 |
| rag/answer: upstream connection APIConnectionError | 503 | 503 | 503 |
| audio/transcribe: upstream connection APIConnectionError | 503 | 503 | 503 |
| audio/transcribe: missing file | 422 | 422 | 422 |
| rag/answer: missing question | 422 | 422 | 422 |

| header payload | phase2 bytes | phase3 bytes |
|---|---|---|
| typical: 600 ASCII chars, 3 citations | 2296 | 2314 |
| cap: ASCII | 10436 | 9190 |
| cap: CJK (3-byte chars) | 10700 | 9454 |
| cap: emoji (4-byte chars) | 10700 | 9454 |

Event loop during a 40-commit ingest: before 0.01 s, after 0.01 s.
Empty repo_path from the repo root: before {'ingested': 0, 'note': 'rejected: repo_path is required'}, after {'ingested': 0, 'note': 'rejected: repo_path is required'}.

## Ingestion

| run | phase2 ms/commit | phase3 ms/commit | phase2 store MB | phase3 store MB |
|---|---|---|---|---|
| fixture 50 | 461.5 | 535.7 | 1.13 | 1.87 |
| synthetic 300 | 501.1 | 594.8 | 17.12 | 22.09 |
