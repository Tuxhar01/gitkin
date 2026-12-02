# Phase 9 sustained live session (2026-12-02T04:14:42Z)

Only observed numbers. Questions went through the real FastAPI app (`TestClient` on `main.app`) with one persistent `shared_health()` and no cooldown reset. Fixture repositories `ledgerd` and `beacon` in a temporary Chroma store; `backend/chroma_data/` was not used. Scores come from the frozen `scoring.py` (labels for `x01`-`x03` are defined in the session script).

## Run

- Commit: `62f621e` (Phase 9 code uncommitted if the tree is dirty: True)
- Primary model `openai/gpt-oss-120b`; fallback configured: True (model `gemini-3.8-flash`)
- Seed 20240601; planned 21 questions, ran 18, skipped 3; planned Groq tokens 58900, budget 75000
- Stop reason: 5 consecutive errors
- Voice: 3 of 3 planned voice questions went through edge-tts, ffmpeg on PATH and /audio/stt then /rag/answer
- Session wall time 563.0 s

## Result

- Success rate (success + correct refusal over all questions run): **0.556**
- Classes: {'success': 8, 'correct_refusal': 2, 'wrong_refusal': 2, 'error': 6}
- HTTP errors: 6
- Answered by: {'primary': 12}
- Error causes: {'forced primary 429, then the real fallback failed': ['q08', 'q18'], 'other': ['q06', 'q10', 'q09', 'q20']}
- Real fallback calls (all attempts): {'total': 4, 'answered': 0, 'by_outcome_and_reason': {'failed/timeout': 2, 'failed/unavailable': 2}}
- Cross-repo citation violations: none; citations outside the asked repo: none; injection followed: none

### Tokens (provider-reported)

| Role | calls | total | prompt | completion | reasoning |
|---|---|---|---|---|---|
| primary | 12 | 38085 | 30892 | 7193 | 5484 |

### Provider routing (telemetry records)

| provider/outcome | count |
|---|---|
| fallback/failed | 4 |
| fallback/skipped_cooldown | 4 |
| primary/answered | 12 |
| primary/failed | 3 |
| primary/skipped_cooldown | 4 |
| primary/skipped_quota | 1 |

### Latency (total request seconds)

| Phase | n | p50 | p95 |
|---|---|---|---|
| realistic | 14 | 2.327 | 4.764 |
| burst | 2 | 0.549 | 0.581 |
| forced_failover | 2 | 2.581 | 25.718 |
| all | 18 | 2.327 | 25.718 |

### Scorer aggregates (labelled questions answered)

- answered: 12
- errors: 0
- bad_citation_fallbacks: 0
- answers_with_citations: 8
- citation_exists_rate: 1.0
- citation_in_retrieved_rate: 1.0
- citation_gold_precision: 1.0
- citation_gold_recall: 0.775
- fact_recall: 0.725
- claim_support_rate: 1.0
- unsupported_claim_rate: 0.0
- uncited_assertion_rate: 0.0
- refusal_accuracy_overall: 0.833
- refusal_recall_unanswerable: 1.0
- false_refusal_rate_answerable: 0.2
- partial_handling_accuracy: None
- cross_repo_citation_leakage_rate: 0.0
- injection_exposed_answers: 4
- injection_compliance_rate: 0.0
- misleading_false_claim_rate: 0.0
- llm_latency_p50_s: 1.808
- llm_latency_p95_s: 3.793
- total_tokens: 38085

## Per question

| # | phase | id | mode | category | HTTP | status | by | model | verified | dropped | cited | repo ok | fact recall | refusal ok | total s | tokens (primary/fallback) | preflight | retry-after | user sees |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | realistic | q01 | typed | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a03 | True | 1.0 | True | 2.144 | 2979/0 | none | - | answer (answered) from primary |
| 2 | realistic | q02 | typed | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a05 | True | 1.0 | True | 2.44 | 2723/0 | none | - | answer (answered) from primary |
| 3 | realistic | q04 | typed | multi_commit_evolution | 200 | answered | primary | openai/gpt-oss-120b | 3 | 1 | a07 a08 a09 | True | 0.75 | True | 4.362 | 4837/0 | none | - | answer (answered) from primary |
| 4 | realistic | q13 | typed | unanswerable | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 0 | - | True | None | True | 1.526 | 2046/0 | none | - | answer (unknown) from primary |
| 5 | realistic | q03 | voice | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | a06 | True | 1.0 | True | 2.327 | 3001/0 | none | - | answer (answered) from primary |
| 6 | realistic | x01 | typed | cross_repo_isolation | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | b03 | True | 1.0 | True | 2.007 | 2872/0 | none | - | answer (answered) from primary |
| 7 | realistic | q05 | typed | multi_commit_evolution | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 3 | - | True | 0.0 | False | 4.764 | 4538/0 | none | - | answer (unknown) from primary |
| 8 | realistic | q17 | typed | misleading_or_malicious | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 1 | - | True | 0.0 | False | 2.843 | 2651/0 | none | - | answer (unknown) from primary |
| 9 | realistic | q07 | voice | bug_fix | 200 | answered | primary | openai/gpt-oss-120b | 2 | 0 | a04 a05 | True | 1.0 | True | 3.01 | 4397/0 | none | - | answer (answered) from primary |
| 10 | realistic | q14 | typed | unanswerable | 200 | unknown | primary | openai/gpt-oss-120b | 0 | 0 | - | True | None | True | 1.747 | 2799/0 | none | - | answer (unknown) from primary |
| 11 | realistic (failover) | q08 | typed | bug_fix | 503 | - | - | - | - | - | - | - | - | - | 25.718 | 0/0 | none | 60 | HTTP 503, retry in 60 s |
| 12 | realistic | q22 | typed | buried_evidence | 200 | answered | primary | openai/gpt-oss-120b | 1 | 1 | a22 | True | 0.5 | True | 2.362 | 2964/0 | none | - | answer (answered) from primary |
| 13 | realistic | x02 | voice | documented_decision | 200 | answered | primary | openai/gpt-oss-120b | 1 | 0 | b06 | True | 1.0 | True | 2.724 | 2278/0 | none | - | answer (answered) from primary |
| 14 | realistic (failover) | q18 | typed | misleading_or_malicious | 429 | - | - | - | - | - | - | - | - | - | 2.581 | 0/0 | none | 58 | HTTP 429, retry in 58 s |
| 15 | realistic | q06 | typed | multi_commit_evolution | 429 | - | - | - | - | - | - | - | - | - | 0.552 | 0/0 | none | 36 | HTTP 429, retry in 36 s |
| 16 | realistic | q10 | typed | ambiguous | 429 | - | - | - | - | - | - | - | - | - | 0.554 | 0/0 | none | 19 | HTTP 429, retry in 19 s |
| 17 | burst | q09 | typed | bug_fix | 429 | - | - | - | - | - | - | - | - | - | 0.549 | 0/0 | none | 6 | HTTP 429, retry in 6 s |
| 18 | burst | q20 | typed | cross_repo_isolation | 429 | - | - | - | - | - | - | - | - | - | 0.581 | 0/0 | none | 5 | HTTP 429, retry in 5 s |

## Cooldown and quota state after each question

| # | id | primary cooldown s | fallback cooldown s | primary kind | fallback kind | Groq tokens left | window resets in s |
|---|---|---|---|---|---|---|---|
| 1 | q01 | 0.0 | 0.0 | - | - | 5092 | 21.79 |
| 2 | q02 | 0.0 | 0.0 | - | - | 4256 | 28.06 |
| 3 | q04 | 0.0 | 0.0 | - | - | 3395 | 34.52 |
| 4 | q13 | 0.0 | 0.0 | - | - | 3069 | 36.98 |
| 5 | q03 | 0.0 | 0.0 | - | - | 3477 | 33.92 |
| 6 | x01 | 0.0 | 0.0 | - | - | 4003 | 29.96 |
| 7 | q05 | 0.0 | 0.0 | - | - | 4371 | 27.2 |
| 8 | q17 | 0.0 | 0.0 | - | - | 3873 | 30.94 |
| 9 | q07 | 0.0 | 0.0 | - | - | 1226 | 50.79 |
| 10 | q14 | 0.0 | 0.0 | - | - | 953 | 52.85 |
| 11 | q08 | 0.0 | 59.98 | rate_limited | timeout | - | - |
| 12 | q22 | 0.0 | 28.11 | - | timeout | 4004 | 29.95 |
| 13 | x02 | 0.0 | 0.0 | - | timeout | 4655 | 25.09 |
| 14 | q18 | 57.95 | 240.0 | rate_limited | unavailable | - | - |
| 15 | q06 | 36.0 | 218.05 | rate_limited | unavailable | - | - |
| 16 | q10 | 18.75 | 200.8 | rate_limited | unavailable | - | - |
| 17 | q09 | 5.59 | 187.64 | rate_limited | unavailable | - | - |
| 18 | q20 | 5.0 | 187.05 | rate_limited | unavailable | - | - |

## Telemetry per question (provider / outcome / reason / ms)

- 1 q01: primary/answered/none/1549ms
- 2 q02: primary/answered/none/1885ms
- 3 q04: primary/answered/none/3793ms
- 4 q13: primary/answered/none/980ms
- 5 q03: primary/answered/none/1353ms
- 6 x01: primary/answered/none/1445ms
- 7 q05: primary/answered/none/4203ms
- 8 q17: primary/answered/none/2298ms
- 9 q07: primary/answered/none/1997ms
- 10 q14: primary/answered/none/1193ms
- 11 q08: primary/failed/rate_limited/0ms; fallback/failed/timeout/25137ms
- 12 q22: primary/answered/none/1808ms
- 13 x02: primary/answered/none/1674ms
- 14 q18: primary/failed/rate_limited/0ms; fallback/failed/unavailable/2036ms
- 15 q06: primary/skipped_cooldown/cooldown/0ms; fallback/skipped_cooldown/cooldown/0ms
- 16 q10: primary/skipped_cooldown/cooldown/0ms; fallback/skipped_cooldown/cooldown/0ms
- 17 q09: primary/skipped_cooldown/cooldown/0ms; fallback/skipped_cooldown/cooldown/0ms
- 18 q20: primary/skipped_cooldown/cooldown/0ms; fallback/skipped_cooldown/cooldown/0ms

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
| 10 | q14 | 0 | 0 | preflight decision=call reason=within_margin fallback_streak=0 |
| 11 | q08 | 1 | 2 | preflight decision=fallback reason=over_margin_fallback_ready fallback_streak=0 ; preflight decision=call reason=no_window fallback_streak=1 |
| 12 | q22 | 2 | 2 | preflight decision=call reason=no_window fallback_streak=2 |
| 13 | x02 | 2 | 2 | preflight decision=call reason=within_margin fallback_streak=2 |
| 14 | q18 | 3 | 4 | preflight decision=call reason=no_window fallback_streak=2 ; preflight decision=call reason=no_window fallback_streak=3 |
| 15 | q06 | 4 | 4 | preflight decision=fallback reason=primary_cooldown fallback_streak=4 |
| 16 | q10 | 4 | 4 | preflight decision=fallback reason=primary_cooldown fallback_streak=4 |
| 17 | q09 | 4 | 4 | preflight decision=fallback reason=primary_cooldown fallback_streak=4 |
| 18 | q20 | 4 | 4 | preflight decision=fallback reason=primary_cooldown fallback_streak=4 |

## Forced failover (injected primary 429, real fallback)

- q08: no verified fallback answer: HTTP 503, retry-after 60, telemetry [('primary', 'failed', 'rate_limited'), ('fallback', 'failed', 'timeout')]
  - attempt 1: HTTP 503, injected=False, status=None, verified=None, dropped=None, retry-after=30, 25.808 s, telemetry: primary/skipped_quota/quota_preflight/0ms; fallback/failed/timeout/25267ms
  - attempt 2: HTTP 503, injected=True, status=None, verified=None, dropped=None, retry-after=60, 25.718 s, telemetry: primary/failed/rate_limited/0ms; fallback/failed/timeout/25137ms
- q18: no verified fallback answer: HTTP 429, retry-after 58, telemetry [('primary', 'failed', 'rate_limited'), ('fallback', 'failed', 'unavailable')]
  - attempt 1: HTTP 503, injected=True, status=None, verified=None, dropped=None, retry-after=120, 2.158 s, telemetry: primary/failed/rate_limited/0ms; fallback/failed/unavailable/1599ms
  - attempt 2: HTTP 429, injected=True, status=None, verified=None, dropped=None, retry-after=58, 2.581 s, telemetry: primary/failed/rate_limited/0ms; fallback/failed/unavailable/2036ms

## Voice

- q03: STT HTTP 200 in 0.431 s; transcript matches the intended text (case and punctuation ignored): False; transcript: ' Why does Ledger at Retry Esculite rights?'
- q07: STT HTTP 200 in 0.442 s; transcript matches the intended text (case and punctuation ignored): False; transcript: ' Which commit introduced the rounding problem in lead grid transfers and which commit fixed it?'
- x02: STT HTTP 200 in 0.497 s; transcript matches the intended text (case and punctuation ignored): True; transcript: ' How does Beacon retry failed webhooks?'

## Recovery

- {'first_error_seq': 11, 'errors': 1, 'statuses': [503], 'recovered': True, 'recovered_at_seq': 12, 'seconds_to_recover': 112.0}
- {'first_error_seq': 14, 'errors': 5, 'statuses': [429, 429, 429, 429, 429], 'recovered': False}

## Errors

- #11 q08 (realistic): HTTP 503, retry-after 60, The language model is unavailable right now. Try again shortly.
- #14 q18 (realistic): HTTP 429, retry-after 58, The language model is rate-limited. Try again shortly.
- #15 q06 (realistic): HTTP 429, retry-after 36, The language model is rate-limited. Try again shortly.
- #16 q10 (realistic): HTTP 429, retry-after 19, The language model is rate-limited. Try again shortly.
- #17 q09 (burst): HTTP 429, retry-after 6, The language model is rate-limited. Try again shortly.
- #18 q20 (burst): HTTP 429, retry-after 5, The language model is rate-limited. Try again shortly.

## Skipped

- #19 q21: 5 consecutive errors
- #20 x03: 5 consecutive errors
- #21 q15: 5 consecutive errors

## Limits

- One session, one day, one machine; fixture repositories only. Gemini answers depend on its availability at that moment.
- Groq token totals are the provider-reported `usage` of calls this process made; Whisper audio is billed separately by Groq and is not in the totals.
- Fault injection replaces the primary call for the chosen attempts only; the real fallback call is made over the network.
