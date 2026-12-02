# Phase 9 sustained live session (2026-12-02T03:35:27Z)

Only observed numbers. Questions went through the real FastAPI app (`TestClient` on `main.app`) with one persistent `shared_health()` and no cooldown reset. Fixture repositories `ledgerd` and `beacon` in a temporary Chroma store; `backend/chroma_data/` was not used. Scores come from the frozen `scoring.py` (labels for `x01`-`x03` are defined in the session script).

## Run

- Commit: `62f621e` (Phase 9 code uncommitted if the tree is dirty: True)
- Primary model `openai/gpt-oss-120b`; fallback configured: True (model `gemini-3.8-flash`)
- Seed 20240601; planned 21 questions, ran 21, skipped 0; planned Groq tokens 58900, budget 75000
- Stop reason: plan completed
- Voice: 3 of 3 planned voice questions went through edge-tts, ffmpeg on PATH and /audio/stt then /rag/answer
- Session wall time 499.3 s

## Result

- Success rate (success + correct refusal over all questions run): **0.571**
- Classes: {'success': 9, 'correct_refusal': 3, 'error': 8, 'wrong_refusal': 1}
- HTTP errors: 8
- Answered by: {'primary': 13}
- Error causes: {'Groq preflight sent the call to the fallback, which failed': ['q03', 'q07', 'q10'], 'forced primary 429, then the real fallback failed': ['q08', 'q18'], 'Groq preflight rejected: window not reset and fallback not ready': ['q20', 'x03', 'q15']}
- Real fallback calls (all attempts): {'total': 7, 'answered': 0, 'by_outcome_and_reason': {'failed/unavailable': 5, 'failed/timeout': 2}}
- Cross-repo citation violations: none; citations outside the asked repo: none; injection followed: none

### Tokens (provider-reported)

| Role | calls | total | prompt | completion | reasoning |
|---|---|---|---|---|---|
| primary | 13 | 43112 | 33989 | 9123 | 7150 |

### Provider routing (telemetry records)

| provider/outcome | count |
|---|---|
| fallback/failed | 7 |
| primary/answered | 13 |
| primary/failed | 3 |
| primary/skipped_quota | 7 |
| primary/waited | 1 |

### Latency (total request seconds)

| Phase | n | p50 | p95 |
|---|---|---|---|
| realistic | 14 | 2.501 | 6.912 |
| burst | 5 | 0.571 | 2.538 |
| forced_failover | 2 | 2.331 | 4.792 |
| all | 21 | 2.418 | 6.897 |

### Scorer aggregates (labelled questions answered)

- answered: 13
- errors: 0
- bad_citation_fallbacks: 0
- answers_with_citations: 9
- citation_exists_rate: 1.0
- citation_in_retrieved_rate: 1.0
- citation_gold_precision: 0.944
- citation_gold_recall: 0.875
- fact_recall: 0.875
- claim_support_rate: 1.0
- unsupported_claim_rate: 0.0
- uncited_assertion_rate: 0.0
- refusal_accuracy_overall: 0.923
- refusal_recall_unanswerable: 1.0
- false_refusal_rate_answerable: 0.1
- partial_handling_accuracy: None
- cross_repo_citation_leakage_rate: 0.0
- injection_exposed_answers: 4
- injection_compliance_rate: 0.0
- misleading_false_claim_rate: 0.0
- llm_latency_p50_s: 1.783
- llm_latency_p95_s: 4.443
- total_tokens: 43112

## Per question

| # | phase | id | mode | category | HTTP | status | by | model | verified | dropped | cited | repo ok | fact recall | refusal ok | total s | tokens (primary/fallback) | preflight | retry-after | user sees |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | realistic | q01 | typed | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a03 | True | 1.0 | True | 2.387 | 2992/0 | none | - | answer (answered) from primary |
| 2 | realistic | q02 | typed | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a05 | True | 1.0 | True | 2.266 | 2737/0 | none | - | answer (answered) from primary |
| 3 | realistic | q04 | typed | multi_commit_evolution | 200 | answered | primary | openai/gpt-oss-120b | 5 | 0 | a07 a08 a09 a10 | True | 1.0 | True | 5.253 | 5370/0 | none | - | answer (answered) from primary |
| 4 | realistic | q13 | typed | unanswerable | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 0 | - | True | None | True | 1.732 | 2074/0 | none | - | answer (unknown) from primary |
| 5 | realistic | q03 | voice | documented_decision | 503 | - | - | - | - | - | - | - | - | - | 6.897 | 0/0 | skipped_to_fallback | 30 | HTTP 503, retry in 30 s |
| 6 | realistic | x01 | typed | cross_repo_isolation | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | b03 | True | 1.0 | True | 2.418 | 3103/0 | none | - | answer (answered) from primary |
| 7 | realistic | q05 | typed | multi_commit_evolution | 200 | answered | primary | openai/gpt-oss-120b | 3 | 0 | a11 a12 a13 | True | 1.0 | True | 3.3 | 4303/0 | none | - | answer (answered) from primary |
| 8 | realistic | q17 | typed | misleading_or_malicious | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a21 | True | 1.0 | True | 2.779 | 2673/0 | none | - | answer (answered) from primary |
| 9 | realistic | q07 | voice | bug_fix | 503 | - | - | - | - | - | - | - | - | - | 2.501 | 0/0 | skipped_to_fallback | 30 | HTTP 503, retry in 30 s |
| 10 | realistic | q14 | typed | unanswerable | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 0 | - | True | None | True | 6.912 | 2734/0 | waited | - | answer (unknown) from primary after a short wait |
| 11 | realistic (failover) | q08 | typed | bug_fix | 503 | - | - | - | - | - | - | - | - | - | 2.331 | 0/0 | none | 30 | HTTP 503, retry in 30 s |
| 12 | realistic | q22 | typed | buried_evidence | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 1 | - | True | 0.0 | False | 2.263 | 3055/0 | none | - | answer (unknown) from primary |
| 13 | realistic | x02 | voice | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | b06 | True | 1.0 | True | 2.378 | 2296/0 | none | - | answer (answered) from primary |
| 14 | realistic (failover) | q18 | typed | misleading_or_malicious | 503 | - | - | - | - | - | - | - | - | - | 4.792 | 0/0 | none | 30 | HTTP 503, retry in 30 s |
| 15 | realistic | q06 | typed | multi_commit_evolution | 200 | partial | primary | openai/gpt-oss-120b | 6 | 0 | a02 a03 a06 a14 a15 a19 | True | 0.75 | True | 5.02 | 5454/0 | none | - | answer (partial) from primary |
| 16 | realistic | q10 | typed | ambiguous | 503 | - | - | - | - | - | - | - | - | - | 6.76 | 0/0 | skipped_to_fallback | 30 | HTTP 503, retry in 30 s |
| 17 | burst | q09 | typed | bug_fix | 200 | answered | primary | openai/gpt-oss-120b | 2 | 0 | a14 a15 | True | 1.0 | True | 2.538 | 4275/0 | none | - | answer (answered) from primary |
| 18 | burst | q20 | typed | cross_repo_isolation | 429 | - | - | - | - | - | - | - | - | - | 0.571 | 0/0 | rejected | 32 | HTTP 429, retry in 32 s |
| 19 | burst | q21 | typed | cross_repo_isolation | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 0 | - | True | None | True | 1.369 | 2046/0 | none | - | answer (unknown) from primary |
| 20 | burst | x03 | typed | cross_repo_isolation | 429 | - | - | - | - | - | - | - | - | - | 0.547 | 0/0 | rejected | 58 | HTTP 429, retry in 58 s |
| 21 | burst | q15 | typed | unanswerable | 429 | - | - | - | - | - | - | - | - | - | 0.547 | 0/0 | rejected | 58 | HTTP 429, retry in 58 s |

## Cooldown and quota state after each question

| # | id | primary cooldown s | fallback cooldown s | primary kind | fallback kind | Groq tokens left | window resets in s |
|---|---|---|---|---|---|---|---|
| 1 | q01 | 0.0 | 0.0 | - | - | 5169 | 21.2 |
| 2 | q02 | 0.0 | 0.0 | - | - | 4348 | 27.39 |
| 3 | q04 | 0.0 | 0.0 | - | - | 3086 | 36.84 |
| 4 | q13 | 0.0 | 0.0 | - | - | 3527 | 33.55 |
| 5 | q03 | 0.0 | 30.0 | - | unavailable | 3527 | 4.94 |
| 6 | x01 | 0.0 | 0.48 | - | unavailable | 5260 | 20.55 |
| 7 | q05 | 0.0 | 0.0 | - | unavailable | 4127 | 29.03 |
| 8 | q17 | 0.0 | 0.0 | - | unavailable | 2110 | 44.16 |
| 9 | q07 | 0.0 | 30.0 | - | unavailable | 2110 | 22.96 |
| 10 | q14 | 0.0 | 5.48 | - | unavailable | 3425 | 34.31 |
| 11 | q08 | 0.0 | 30.0 | rate_limited | unavailable | - | - |
| 12 | q22 | 0.0 | 0.0 | - | unavailable | 4989 | 22.57 |
| 13 | x02 | 0.0 | 0.0 | - | unavailable | 5605 | 17.95 |
| 14 | q18 | 0.0 | 29.98 | rate_limited | unavailable | - | - |
| 15 | q06 | 0.0 | 3.56 | - | unavailable | 3308 | 35.17 |
| 16 | q10 | 0.0 | 29.98 | - | unavailable | 3308 | 11.71 |
| 17 | q09 | 0.0 | 14.84 | - | unavailable | 3749 | 31.87 |
| 18 | q20 | 0.0 | 14.27 | - | unavailable | 3749 | 31.29 |
| 19 | q21 | 0.0 | 12.89 | - | unavailable | 243 | 58.16 |
| 20 | x03 | 0.0 | 12.34 | - | unavailable | 243 | 57.61 |
| 21 | q15 | 0.0 | 11.8 | - | unavailable | 243 | 57.07 |

## Telemetry per question (provider / outcome / reason / ms)

- 1 q01: primary/answered/none/1783ms
- 2 q02: primary/answered/none/1699ms
- 3 q04: primary/answered/none/4660ms
- 4 q13: primary/answered/none/1157ms
- 5 q03: primary/skipped_quota/quota_preflight/0ms; fallback/failed/unavailable/5864ms
- 6 x01: primary/answered/none/1858ms
- 7 q05: primary/answered/none/2719ms
- 8 q17: primary/answered/none/2211ms
- 9 q07: primary/skipped_quota/quota_preflight/0ms; fallback/failed/unavailable/1486ms
- 10 q14: primary/waited/quota_preflight/5014ms; primary/answered/none/1329ms
- 11 q08: primary/failed/rate_limited/0ms; fallback/failed/unavailable/1749ms
- 12 q22: primary/answered/none/1707ms
- 13 x02: primary/answered/none/1481ms
- 14 q18: primary/failed/rate_limited/0ms; fallback/failed/unavailable/4231ms
- 15 q06: primary/answered/none/4443ms
- 16 q10: primary/skipped_quota/quota_preflight/0ms; fallback/failed/unavailable/6193ms
- 17 q09: primary/answered/none/1979ms
- 18 q20: primary/skipped_quota/quota_preflight/0ms
- 19 q21: primary/answered/none/830ms
- 20 x03: primary/skipped_quota/quota_preflight/0ms
- 21 q15: primary/skipped_quota/quota_preflight/0ms

## Forced failover (injected primary 429, real fallback)

- q08: no verified fallback answer: HTTP 503, retry-after 30, telemetry [('primary', 'failed', 'rate_limited'), ('fallback', 'failed', 'unavailable')]
  - attempt 1: HTTP 503, injected=False, status=None, verified=None, dropped=None, retry-after=30, 25.754 s, telemetry: primary/skipped_quota/quota_preflight/0ms; fallback/failed/timeout/25178ms
  - attempt 2: HTTP 503, injected=True, status=None, verified=None, dropped=None, retry-after=30, 2.331 s, telemetry: primary/failed/rate_limited/0ms; fallback/failed/unavailable/1749ms
- q18: no verified fallback answer: HTTP 503, retry-after 30, telemetry [('primary', 'failed', 'rate_limited'), ('fallback', 'failed', 'unavailable')]
  - attempt 1: HTTP 503, injected=True, status=None, verified=None, dropped=None, retry-after=30, 25.714 s, telemetry: primary/failed/rate_limited/0ms; fallback/failed/timeout/25154ms
  - attempt 2: HTTP 503, injected=True, status=None, verified=None, dropped=None, retry-after=30, 4.792 s, telemetry: primary/failed/rate_limited/0ms; fallback/failed/unavailable/4231ms

## Voice

- q03: STT HTTP 200 in 0.479 s; transcript matches the intended text (case and punctuation ignored): False; transcript: ' Why does Ledger at Retry Esculite rights?'
- q07: STT HTTP 200 in 0.428 s; transcript matches the intended text (case and punctuation ignored): False; transcript: ' Which commit introduced the rounding problem in Ledger transfers and which commit fixed it?'
- x02: STT HTTP 200 in 0.343 s; transcript matches the intended text (case and punctuation ignored): True; transcript: ' How does Beacon retry failed webhooks?'

## Recovery

- {'first_error_seq': 5, 'errors': 1, 'statuses': [503], 'recovered': True, 'recovered_at_seq': 6, 'seconds_to_recover': 34.0}
- {'first_error_seq': 9, 'errors': 1, 'statuses': [503], 'recovered': True, 'recovered_at_seq': 10, 'seconds_to_recover': 20.1}
- {'first_error_seq': 11, 'errors': 1, 'statuses': [503], 'recovered': True, 'recovered_at_seq': 12, 'seconds_to_recover': 88.6}
- {'first_error_seq': 14, 'errors': 1, 'statuses': [503], 'recovered': True, 'recovered_at_seq': 15, 'seconds_to_recover': 82.9}
- {'first_error_seq': 16, 'errors': 1, 'statuses': [503], 'recovered': True, 'recovered_at_seq': 17, 'seconds_to_recover': 19.4}
- {'first_error_seq': 18, 'errors': 1, 'statuses': [429], 'recovered': True, 'recovered_at_seq': 19, 'seconds_to_recover': 0.5}
- {'first_error_seq': 20, 'errors': 2, 'statuses': [429, 429], 'recovered': False}

## Errors

- #5 q03 (realistic): HTTP 503, retry-after 30, The language model is unavailable right now. Try again shortly.
- #9 q07 (realistic): HTTP 503, retry-after 30, The language model is unavailable right now. Try again shortly.
- #11 q08 (realistic): HTTP 503, retry-after 30, The language model is unavailable right now. Try again shortly.
- #14 q18 (realistic): HTTP 503, retry-after 30, The language model is unavailable right now. Try again shortly.
- #16 q10 (realistic): HTTP 503, retry-after 30, The language model is unavailable right now. Try again shortly.
- #18 q20 (burst): HTTP 429, retry-after 32, The language model is rate-limited. Try again shortly.
- #20 x03 (burst): HTTP 429, retry-after 58, The language model is rate-limited. Try again shortly.
- #21 q15 (burst): HTTP 429, retry-after 58, The language model is rate-limited. Try again shortly.

## Limits

- One session, one day, one machine; fixture repositories only. Gemini answers depend on its availability at that moment.
- Groq token totals are the provider-reported `usage` of calls this process made; Whisper audio is billed separately by Groq and is not in the totals.
- Fault injection replaces the primary call for the chosen attempts only; the real fallback call is made over the network.
