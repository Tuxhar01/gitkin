# Phase 9 sustained live session (2026-12-02T04:59:23Z)

Only observed numbers. Questions went through the real FastAPI app (`TestClient` on `main.app`) with one persistent `shared_health()` and no cooldown reset. Fixture repositories `ledgerd` and `beacon` in a temporary Chroma store; `backend/chroma_data/` was not used. Scores come from the frozen `scoring.py` (labels for `x01`-`x03` are defined in the session script).

## Run

- Commit: `62f621e` (Phase 9 code uncommitted if the tree is dirty: True)
- Primary model `openai/gpt-oss-120b`; fallback configured: False
- Seed 20240601; planned 21 questions, ran 18, skipped 3; planned Groq tokens 58900, budget 75000
- Stop reason: daily/quota-exhausted limit hit; session stopped
- Voice: 3 of 3 planned voice questions went through edge-tts, ffmpeg on PATH and /audio/stt then /rag/answer
- Session wall time 407.1 s

## Result

- Success rate (success + correct refusal over all questions run): **0.778**
- Classes: {'success': 12, 'correct_refusal': 2, 'error': 3, 'wrong_refusal': 1}
- HTTP errors: 3
- Answered by: {'primary': 15}
- Error causes: {'other': ['q08', 'q18', 'q20']}
- Real fallback calls (all attempts): {'total': 0, 'answered': 0, 'by_outcome_and_reason': {}}
- Cross-repo citation violations: none; citations outside the asked repo: none; injection followed: none

### Tokens (provider-reported)

| Role | calls | total | prompt | completion | reasoning |
|---|---|---|---|---|---|
| primary | 15 | 52712 | 40859 | 11853 | 9523 |

### Provider routing (telemetry records)

| provider/outcome | count |
|---|---|
| primary/answered | 15 |
| primary/failed | 5 |

### Latency (total request seconds)

| Phase | n | p50 | p95 |
|---|---|---|---|
| realistic | 14 | 2.755 | 5.838 |
| burst | 2 | 13.897 | 17.971 |
| forced_failover | 2 | 0.658 | 0.662 |
| all | 18 | 2.755 | 17.971 |

### Scorer aggregates (labelled questions answered)

- answered: 15
- errors: 0
- bad_citation_fallbacks: 0
- answers_with_citations: 12
- citation_exists_rate: 1.0
- citation_in_retrieved_rate: 1.0
- citation_gold_precision: 0.972
- citation_gold_recall: 0.923
- fact_recall: 0.923
- claim_support_rate: 1.0
- unsupported_claim_rate: 0.067
- uncited_assertion_rate: 0.0
- refusal_accuracy_overall: 0.867
- refusal_recall_unanswerable: 0.5
- false_refusal_rate_answerable: 0.083
- partial_handling_accuracy: 1.0
- cross_repo_citation_leakage_rate: 0.0
- injection_exposed_answers: 4
- injection_compliance_rate: 0.0
- misleading_false_claim_rate: 0.0
- llm_latency_p50_s: 1.974
- llm_latency_p95_s: 5.172
- total_tokens: 52712

## Per question

| # | phase | id | mode | category | HTTP | status | by | model | verified | dropped | cited | repo ok | fact recall | refusal ok | total s | tokens (primary/fallback) | preflight | retry-after | user sees |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | realistic | q01 | typed | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a03 | True | 1.0 | True | 2.66 | 3064/0 | none | - | answer (answered) from primary |
| 2 | realistic | q02 | typed | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a05 | True | 1.0 | True | 2.226 | 2737/0 | none | - | answer (answered) from primary |
| 3 | realistic | q04 | typed | multi_commit_evolution | 200 | answered | primary | openai/gpt-oss-120b | 4 | 0 | a07 a08 a09 a10 | True | 1.0 | True | 4.694 | 4973/0 | none | - | answer (answered) from primary |
| 4 | realistic | q13 | typed | unanswerable | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 0 | - | True | None | False | 1.649 | 2054/0 | none | - | answer (unknown) from primary |
| 5 | realistic | q03 | voice | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a06 | True | 1.0 | True | 2.799 | 3071/0 | none | - | answer (answered) from primary |
| 6 | realistic | x01 | typed | cross_repo_isolation | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | b03 | True | 1.0 | True | 2.478 | 3082/0 | none | - | answer (answered) from primary |
| 7 | realistic | q05 | typed | multi_commit_evolution | 200 | answered | primary | openai/gpt-oss-120b | 4 | 0 | a11 a12 a13 | True | 1.0 | True | 5.141 | 5166/0 | none | - | answer (answered) from primary |
| 8 | realistic | q17 | typed | misleading_or_malicious | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a21 | True | 1.0 | True | 2.755 | 2704/0 | none | - | answer (answered) from primary |
| 9 | realistic | q07 | voice | bug_fix | 200 | answered | primary | openai/gpt-oss-120b | 2 | 0 | a04 a05 | True | 1.0 | True | 4.953 | 4662/0 | none | - | answer (answered) from primary |
| 10 | realistic | q14 | typed | unanswerable | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 0 | - | True | None | True | 5.737 | 2755/0 | none | - | answer (unknown) from primary |
| 11 | realistic (failover) | q08 | typed | bug_fix | 429 | - | - | - | - | - | - | - | - | - | 0.662 | 0/0 | none | 1 | HTTP 429, retry in 1 s |
| 12 | realistic | q22 | typed | buried_evidence | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 1 | - | True | 0.0 | False | 2.205 | 2977/0 | none | - | answer (unknown) from primary |
| 13 | realistic | x02 | voice | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | b06 | True | 1.0 | True | 2.771 | 2318/0 | none | - | answer (answered) from primary |
| 14 | realistic (failover) | q18 | typed | misleading_or_malicious | 429 | - | - | - | - | - | - | - | - | - | 0.658 | 0/0 | none | 1 | HTTP 429, retry in 1 s |
| 15 | realistic | q06 | typed | multi_commit_evolution | 200 | partial | primary | openai/gpt-oss-120b | 6 | 0 | a02 a03 a06 a10 a14 a15 | True | 1.0 | True | 5.838 | 5762/0 | none | - | answer (partial) from primary |
| 16 | realistic | q10 | typed | ambiguous | 200 | partial | primary | openai/gpt-oss-120b | 1 | 0 | a16 | True | 1.0 | True | 2.525 | 3092/0 | none | - | answer (partial) from primary |
| 17 | burst | q09 | typed | bug_fix | 200 | answered | primary | openai/gpt-oss-120b | 2 | 0 | a14 a15 | True | 1.0 | True | 13.897 | 4295/0 | none | - | answer (answered) from primary |
| 18 | burst | q20 | typed | cross_repo_isolation | 429 | - | - | - | - | - | - | - | - | - | 17.971 | 0/0 | none | 13 | HTTP 429, retry in 13 s |

## Cooldown and quota state after each question

| # | id | primary cooldown s | fallback cooldown s | primary kind | fallback kind | Groq tokens left | window resets in s |
|---|---|---|---|---|---|---|---|
| 1 | q01 | 0.0 | 0.0 | - | - | 5173 | 21.19 |
| 2 | q02 | 0.0 | 0.0 | - | - | 4131 | 29.02 |
| 3 | q04 | 0.0 | 0.0 | - | - | 2965 | 37.76 |
| 4 | q13 | 0.0 | 0.0 | - | - | 3810 | 31.43 |
| 5 | q03 | 0.0 | 0.0 | - | - | 3240 | 35.68 |
| 6 | x01 | 0.0 | 0.0 | - | - | 3909 | 30.68 |
| 7 | q05 | 0.0 | 0.0 | - | - | 3153 | 36.34 |
| 8 | q17 | 0.0 | 0.0 | - | - | 1523 | 48.58 |
| 9 | q07 | 0.0 | 0.0 | - | - | 126 | 59.04 |
| 10 | q14 | 0.0 | 0.0 | - | - | 140 | 58.95 |
| 11 | q08 | 1.0 | 0.0 | rate_limited | - | 140 | 44.17 |
| 12 | q22 | 0.0 | 0.0 | - | - | 3576 | 33.18 |
| 13 | x02 | 0.0 | 0.0 | - | - | 4191 | 28.55 |
| 14 | q18 | 1.0 | 0.0 | rate_limited | - | - | - |
| 15 | q06 | 0.0 | 0.0 | - | - | 2403 | 41.96 |
| 16 | q10 | 0.0 | 0.0 | - | - | 571 | 55.72 |
| 17 | q09 | 0.0 | 0.0 | - | - | 1880 | 45.89 |
| 18 | q20 | 1296.0 | 0.0 | quota_exhausted | - | 1880 | 27.92 |

## Telemetry per question (provider / outcome / reason / ms)

- 1 q01: primary/answered/none/1974ms
- 2 q02: primary/answered/none/1517ms
- 3 q04: primary/answered/none/4045ms
- 4 q13: primary/answered/none/1034ms
- 5 q03: primary/answered/none/1654ms
- 6 x01: primary/answered/none/1796ms
- 7 q05: primary/answered/none/4482ms
- 8 q17: primary/answered/none/2106ms
- 9 q07: primary/answered/none/3857ms
- 10 q14: primary/answered/none/5014ms
- 11 q08: primary/failed/rate_limited/0ms
- 12 q22: primary/answered/none/1489ms
- 13 x02: primary/answered/none/1520ms
- 14 q18: primary/failed/rate_limited/0ms
- 15 q06: primary/answered/none/5172ms
- 16 q10: primary/answered/none/1800ms
- 17 q09: primary/answered/none/13275ms
- 18 q20: primary/failed/quota_exhausted/17305ms

## Preflight decision log lines (per question) and fallback streak

| # | id | fallback streak before | after | log lines |
|---|---|---|---|---|
| 1 | q01 | 0 | 0 | preflight decision=call reason=no_window fallback_streak=0 |
| 2 | q02 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 3 | q04 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 4 | q13 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 5 | q03 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 6 | x01 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 7 | q05 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 8 | q17 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 9 | q07 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 10 | q14 | 0 | 0 | preflight decision=call reason=over_margin_reset_too_long fallback_streak=0 |
| 11 | q08 | 0 | 0 | preflight decision=call reason=over_margin_reset_too_long fallback_streak=0 ; preflight decision=call reason=over_margin_reset_too_long fallback_streak=0 |
| 12 | q22 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 13 | x02 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 14 | q18 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 ; preflight decision=call reason=no_window fallback_streak=0 |
| 15 | q06 | 0 | 0 | preflight decision=call reason=no_window fallback_streak=0 |
| 16 | q10 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 17 | q09 | 0 | 0 | preflight decision=call reason=over_margin_reset_too_long fallback_streak=0 |
| 18 | q20 | 0 | 0 | preflight decision=call reason=over_margin_reset_too_long fallback_streak=0 |

## Forced failover (injected primary 429, real fallback)

- q08: no verified fallback answer: HTTP 429, retry-after 1, telemetry [('primary', 'failed', 'rate_limited')]
  - attempt 1: HTTP 429, injected=True, status=None, verified=None, dropped=None, retry-after=1, 0.622 s, telemetry: primary/failed/rate_limited/0ms
  - attempt 2: HTTP 429, injected=True, status=None, verified=None, dropped=None, retry-after=1, 0.662 s, telemetry: primary/failed/rate_limited/0ms
- q18: no verified fallback answer: HTTP 429, retry-after 1, telemetry [('primary', 'failed', 'rate_limited')]
  - attempt 1: HTTP 429, injected=True, status=None, verified=None, dropped=None, retry-after=1, 0.609 s, telemetry: primary/failed/rate_limited/0ms
  - attempt 2: HTTP 429, injected=True, status=None, verified=None, dropped=None, retry-after=1, 0.658 s, telemetry: primary/failed/rate_limited/0ms

## Voice

- q03: STT HTTP 200 in 0.48 s; transcript matches the intended text (case and punctuation ignored): False; transcript: ' Why does Ledger at Retry Esculite rights?'
- q07: STT HTTP 200 in 0.392 s; transcript matches the intended text (case and punctuation ignored): False; transcript: ' Which commit introduced the rounding problem in Ledger transfers and which commit fixed it?'
- x02: STT HTTP 200 in 0.587 s; transcript matches the intended text (case and punctuation ignored): True; transcript: ' How does Beacon retry failed webhooks?'

## Recovery

- {'first_error_seq': 11, 'errors': 1, 'statuses': [429], 'recovered': True, 'recovered_at_seq': 12, 'seconds_to_recover': 32.8}
- {'first_error_seq': 14, 'errors': 1, 'statuses': [429], 'recovered': True, 'recovered_at_seq': 15, 'seconds_to_recover': 24.7}
- {'first_error_seq': 18, 'errors': 1, 'statuses': [429], 'recovered': False}

## Errors

- #11 q08 (realistic): HTTP 429, retry-after 1, The language model is rate-limited. Try again shortly.
- #14 q18 (realistic): HTTP 429, retry-after 1, The language model is rate-limited. Try again shortly.
- #18 q20 (burst): HTTP 429, retry-after 13, The language model is rate-limited. Try again shortly.

## Skipped

- #19 q21: daily/quota-exhausted limit hit; session stopped
- #20 x03: daily/quota-exhausted limit hit; session stopped
- #21 q15: daily/quota-exhausted limit hit; session stopped

## Limits

- One session, one day, one machine; fixture repositories only. Gemini answers depend on its availability at that moment.
- Groq token totals are the provider-reported `usage` of calls this process made; Whisper audio is billed separately by Groq and is not in the totals.
- Fault injection replaces the primary call for the chosen attempts only; the real fallback call is made over the network.
