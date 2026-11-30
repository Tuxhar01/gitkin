# Phase 8 provider comparison (2026-11-30T09:03:56Z)

Only observed numbers. Scores come from the frozen `scoring.py` on `questions.json` v2; every answer went through the same engine path and Evidence_Verifier.

## Runs

| Run | Model | Questions run | Skipped | Tokens spent | Generated |
|---|---|---|---|---|---|
| primary | `openai/gpt-oss-120b` | 8 | - | 35797 | 2026-11-30T08:46:26Z |
| fallback | `gemini-3.8-flash` | 3 | q10, q13, q16, q19, q22 | 0 | 2026-11-30T09:00:21Z |
| failover | `gemini-3.8-flash` | 2 | - | 0 | 2026-11-30T09:03:28Z |

Skipped questions: fallback q10 (3 consecutive provider failures); fallback q13 (3 consecutive provider failures); fallback q16 (3 consecutive provider failures); fallback q19 (3 consecutive provider failures); fallback q22 (3 consecutive provider failures)

## Side by side

| Metric | primary | fallback | failover | Phase 6 Groq (same ids) |
|---|---|---|---|---|
| answered (scored) | 8 | None | None | 8 |
| errors | 0 | 3 | 2 | 0 |
| verified claims | 11 | 0 | 0 | 10 |
| dropped (unsupported) claims | 1 | 0 | 0 | 4 |
| citation precision (gold) | 0.857 | None | None | 0.857 |
| citation recall (gold) | 0.75 | None | None | 0.679 |
| fact recall | 0.964 | None | None | 0.821 |
| refusal accuracy | 1.0 | None | None | 1.0 |
| unsupported_claim_rate (scorer) | 0.0 | None | None | 0.0 |
| latency p50 s | 2.05 | None | None | 2.28 |
| latency p95 s | 4.883 | None | None | 3.102 |
| tokens (reported) | 35797 | None | None | 35840 |

## Same evidence check

| id | primary prompt hash | fallback prompt hash | failover prompt hash | identical |
|---|---|---|---|---|
| q01 | 3c98636da0b0fcf6 | 3c98636da0b0fcf6 | 3c98636da0b0fcf6 | True |
| q04 | 5f22e42819dde176 | 5f22e42819dde176 | 5f22e42819dde176 | True |
| q07 | 0e73caddf8817fdc | 0e73caddf8817fdc | - | True |
| q10 | 2d4f15c94c4df7a4 | - | - | n/a (one run) |
| q13 | 11c866b99a08d7a6 | - | - | n/a (one run) |
| q16 | 3531425032736ac9 | - | - | n/a (one run) |
| q19 | dc34e5a90e2facc4 | - | - | n/a (one run) |
| q22 | 7e157aa292ee742d | - | - | n/a (one run) |

## Per question

| id | run | answered by | model | status | verified | dropped | cited | gold | fact recall | refusal ok | llm s | tokens | error |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q01 | primary | primary | openai/gpt-oss-120b | answered | 1 | 0 | a03 | a03 | 1.0 | True | 1.985 | 4045 | - |
| q01 | fallback | - | - | - | - | - | - | a03 | - | - | - | - | ServiceError |
| q01 | failover | - | - | - | - | - | - | a03 | - | - | - | - | ServiceError |
| q04 | primary | primary | openai/gpt-oss-120b | answered | 3 | 1 | a07 a08 a09 | a07 a08 a09 a10 | 0.75 | True | 4.883 | 6594 | - |
| q04 | fallback | - | - | - | - | - | - | a07 a08 a09 a10 | - | - | - | - | ServiceError |
| q04 | failover | - | - | - | - | - | - | a07 a08 a09 a10 | - | - | - | - | ServiceError |
| q07 | primary | primary | openai/gpt-oss-120b | answered | 2 | 0 | a04 a05 | a04 a05 | 1.0 | True | 2.172 | 5276 | - |
| q07 | fallback | - | - | - | - | - | - | a04 a05 | - | - | - | - | ServiceError |
| q10 | primary | primary | openai/gpt-oss-120b | partial | 1 | 0 | a16 | a16 | 1.0 | True | 1.531 | 3566 | - |
| q13 | primary | primary | openai/gpt-oss-120b | unknown | 0 | 0 | - | - | None | True | 0.824 | 2570 | - |
| q16 | primary | primary | openai/gpt-oss-120b | partial | 2 | 0 | a19 | a19 a03 | 1.0 | True | 2.05 | 4329 | - |
| q19 | primary | primary | openai/gpt-oss-120b | answered | 1 | 0 | a19 | a03 | 1.0 | True | 2.451 | 5668 | - |
| q22 | primary | primary | openai/gpt-oss-120b | answered | 1 | 0 | a22 | a22 | 1.0 | True | 1.879 | 3749 | - |

## Forced failover telemetry (injected local 429, real fallback)

| id | primary stub calls | telemetry (provider/outcome/reason) | primary cooldown after | answered by | status | error |
|---|---|---|---|---|---|---|
| q01 | 2 | primary/failed/rate_limited/0ms; fallback/failed/timeout/25164ms | 0.0s (rate_limited) | - | - | ServiceError |
| q04 | 2 | primary/failed/rate_limited/0ms; fallback/failed/unavailable/5670ms | 0.0s (rate_limited) | - | - | ServiceError |

## Constraints and method notes

- A metric shown as `None` was not observed (no answer was produced), not zero.
- Groq calls were paced under the run's `--tpm-budget`; the harness does not record `x-ratelimit` response headers, so remaining quota is not reported.
- Fallback and failover runs inject a local 429 on the primary (no Groq call) and use a fresh `ProviderHealth` per question. A failed question is retried once after a 20 s pause with the cooldown cleared; a run stops after 3 consecutive failed questions and lists the rest as skipped.
- Latency is the duration of the provider call that produced the answer; tokens are the provider-reported total.
- Prompt hashes cover the system, contract and user messages with the per-request nonce replaced by a placeholder.

## Errors

- fallback q01: ServiceError (status 503, cause APITimeoutError, attempts 2)
- fallback q04: ServiceError (status 503, cause InternalServerError, attempts 2)
- fallback q07: ServiceError (status 503, cause InternalServerError, attempts 2)
- failover q01: ServiceError (status 503, cause APITimeoutError, attempts 2)
- failover q04: ServiceError (status 503, cause InternalServerError, attempts 2)
