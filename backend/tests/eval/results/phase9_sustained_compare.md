# Phase 9 sustained session: before (task 58) vs after the task 60 fix

Only observed numbers. Sources: `phase9_sustained_session.json` (before) and `phase9_sustained_session_after.json` (after). Same seed 20240601, same 21-question plan, same forced-failover questions (q08, q18, one retry each), one persistent `shared_health()` with no resets, real Groq primary and real Gemini fallback (`gemini-3.8-flash`), temp Chroma store. Both runs used commit `62f621e` plus uncommitted Phase 9 code (the "before" run before task 60, the "after" run with it).

**The after run did not complete the plan.** The runner's stop rule (5 consecutive errors) ended it after 18 of 21 questions; q21, x03 and q15 were skipped. No daily-limit (TPD) 429 occurred, so the task 61 quota stop did not trigger.

## Headline numbers

| | Before | After |
|---|---|---|
| Questions run / skipped | 21 / 0 | 18 / 3 |
| HTTP 200 | 13 | 12 |
| HTTP errors | 8 | 6 |
| Success rate (success + correct refusal, over questions run) | 0.571 (12/21) | 0.556 (10/18) |
| Classes | success 9, correct_refusal 3, wrong_refusal 1, error 8 | success 8, correct_refusal 2, wrong_refusal 2, error 6 |
| Wrong refusals (answerable question, verifier refused) | q22 | q05, q17 |
| Answered by | primary 13 | primary 12 |
| Real Groq 429 | 0 | 0 |
| Groq daily-limit 429 | 0 | 0 |
| Session wall time | 499.3 s | 563.0 s |

The two runs ran different numbers of questions, so see "Like for like" below for the comparison on the same questions.

## Errors by cause

| Cause | Before | After |
|---|---|---|
| Preflight sent the call to the fallback, which then failed | 3 (q03, q07, q10) | 0 as the terminal error. q08 started this way, and its retry failed on an injected 429 followed by another Gemini timeout |
| Preflight rejected (window not reset, fallback not ready) | 3 (q20, x03, q15) | 0 |
| Forced primary 429, then the real fallback failed | 2 (q08, q18) | 2 (q08, q18) |
| Both providers in cooldown, request refused before any network call | 0 | 4 (q06, q10, q09, q20) |
| Real Groq 429 | 0 | 0 |
| Speech-to-text failure | 0 | 0 |

Preflight outcomes: before 3 skipped-to-fallback, 1 waited, 3 rejected; after 1 skipped-to-fallback (q08) and nothing waited or rejected. The first-session errors on q03, q07 and q10 (healthy Groq, call sent to a failing Gemini) and the three rejections did not recur. In the after run every question in the realistic phase before q08 went to Groq with `reason=within_margin` or `no_window`.

### Decision logs, error by error (after run)

- q08 (forced failover, #11): first attempt, no fault was fired because the preflight skipped the primary: `decision=fallback reason=over_margin_fallback_ready fallback_streak=0`. Groq reported 953 tokens left against an expected 3,100, so the shortfall was above 15% and the fallback was healthy by the rule. Gemini timed out after 25,267 ms (streak 1). The harness waited 31 s and retried; the retry hit the injected 429 on the primary (`decision=call reason=no_window fallback_streak=1`), then Gemini timed out again at 25,137 ms (streak 2). Result HTTP 503, retry-after 60. The preflight did what the design says; the failure is Gemini timing out.
- q22 (#12) and x02 (#13) recovered on Groq (`decision=call`, fallback_streak=2, so the streak-2 fallback was correctly not treated as healthy).
- q18 (forced failover, #14): attempt 1 injected 429 on the primary, then Gemini 503 in 1,599 ms (streak 3). Retry after 121 s: injected 429 again, Gemini 503 in 2,036 ms (streak 4, fallback cooldown 240 s). Result HTTP 429 (retry-after 58) because the primary cooldown was still running.
- q06, q10, q09, q20 (#15-#18): `decision=fallback reason=primary_cooldown fallback_streak=4`. Primary cooldown was 36, 19, 6 and 5 s remaining, fallback cooldown about 218, 201, 188 and 187 s. Both providers skipped, HTTP 429 in 0.55 s each, no network call. Real Groq was never asked and was not the cause.

## What is the fix and what is luck

- Fix, visible in the logs: no preflight rejection (3 before, 0 after), no preflight routing of a healthy-Groq question to a fallback with a failure streak (the streak-2 fallback was never chosen at #12 and #13), and no "waited" stalls. Groq answered 12 of the 12 questions it was actually called for. The burst-phase rejections from the first session (q20, x03, q15) did not occur at the preflight.
- Luck / environment: Gemini was unavailable again (503 in 1.6 s and 2.0 s, timeouts at 25.1 s and 25.3 s; 4 real fallback calls, 0 answered, versus 7 calls and 0 answered before). The forced failover can only succeed if Gemini answers, so it failed in both sessions for a reason outside the fix. Groq load was also lower in the after run: no real 429 either time.
- A consequence of the fix that looks bad in the numbers: the circuit breaker plus the harness's fault injection produced the late errors. Each injected 429 is recorded by `shared_health()` as a primary failure. Two injections (q08 retry, q18 attempt 1 and retry) built a primary failure streak of 2, giving a 60 s primary cooldown (the injected Retry-After of 1 s was overridden by the escalating cooldown), while Gemini failures took the fallback streak to 4 (240 s). The next four questions arrived inside those windows and were refused locally. The first session had no such escalation (it predates task 60); I did not verify what its cooldowns were. This is the breaker working as designed, but with a fallback that keeps failing it turns a genuine Groq-healthy situation into 4 refused questions. It is a design trade-off to review, not a regression in the preflight.
- Also not from the fix: two additional wrong refusals (q05, q17) are the verifier refusing answerable questions on Groq output; q22 was the one in the before run. That is LLM run-to-run variance.

## Like for like (plan questions 1-14, the same in both runs)

| Plan questions 1-14 | Before | After |
|---|---|---|
| HTTP 200 | 10 of 14 | 12 of 14 |
| Errors | q03, q07, q08, q18 | q08, q18 |

Both q08 and q18 are forced-failover questions that need Gemini to answer. The two before-only errors (q03, q07) were preflight routing to a failing Gemini and did not recur. After q14, the before run also lost q10 (#16) the same way, and had three burst rejections; the after run lost four questions to the cooldowns described above.
## Routing counts (telemetry records, all attempts)

| provider/outcome | Before | After |
|---|---|---|
| primary/answered | 13 | 12 |
| primary/skipped_quota | 7 | 1 |
| primary/waited | 1 | 0 |
| primary/failed (all injected) | 3 | 3 |
| primary/skipped_cooldown | 0 | 4 |
| fallback/failed | 7 | 4 |
| fallback/skipped_cooldown | 0 | 4 |
| fallback/answered | 0 | 0 |

## Tokens (Groq, provider-reported)

| | Before | After |
|---|---|---|
| Groq calls | 13 | 12 |
| Total tokens | 43,112 | 38,085 |
| Prompt / completion / reasoning | 33,989 / 9,123 / 7,150 | 30,892 / 7,193 / 5,484 |
| Realistic phase | 36,791 | 38,085 |
| Burst phase | 6,321 | 0 (2 burst questions ran, both refused locally) |
| Tokens per Groq call | 3,316 | 3,174 |

Gemini token usage is not captured by the harness (fallback role had no usage in either run).

Day total: about 119K used before today's runs plus 38,085 in this run is about 157K by the task's estimate. The no-fallback run (about 45K more) would reach about 202K, which does not clearly fit, so it was not run.

## Latency (total request seconds)

| Phase | Before n | p50 | p95 | After n | p50 | p95 |
|---|---|---|---|---|---|---|
| realistic (not forced) | 14 | 2.501 | 6.912 | 14 | 2.327 | 4.764 |
| burst | 5 | 0.571 | 2.538 | 2 | 0.549 | 0.581 |
| forced failover | 2 | 2.331 | 4.792 | 2 | 2.581 | 25.718 |
| all | 21 | 2.418 | 6.897 | 18 | 2.327 | 25.718 |

The after run's forced-failover and overall p95 (25.7 s) is one Gemini timeout (the call waited the full `LLM_TIMEOUT_S`). The burst figures in the after run are 0.55-0.58 s because those requests were refused locally, not answered. Realistic-phase latency is lower in the after run (p95 4.8 s against 6.9 s) because the "waited" preflight and Gemini round trips are gone from that phase.

## Burst behaviour

- Before: 5 burst questions, 2 answered (#17, #19), 3 errors (q20, x03, q15: preflight rejections), each HTTP 429 in under 1 s.
- After: the burst phase was reached with both providers in cooldown from the q18 failover. q09 and q20 were refused (HTTP 429, retry-after 6 and 5 s). The runner stopped after 5 consecutive errors, so q21, x03 and q15 were never run. The burst was not tested against a healthy system, so no conclusion about burst quota handling can be drawn from this run.

## Recovery

- Before: 7 error streaks. Six were single questions that recovered at the next question, 0.5 s to 88.6 s after the first error. The last streak (x03, q15) was still open at the end.
- After: 2 streaks. q08 (503) recovered at the next question after 112.0 s. The second streak (q18 onward, 5 consecutive 429s over 178.2 s, seq 14 to 18, 178.2 s after the first) was still open when the runner stopped. The cooldown states show the primary would have become available about 5 s after #18 and the fallback after about 187 s; a healthy-Groq path was blocked only by the primary cooldown.

## Forced-failover outcome

| | Before | After |
|---|---|---|
| q08 | no verified fallback answer: HTTP 503 (Gemini unavailable) | no verified fallback answer: HTTP 503 (Gemini timeout, 25.1 s) |
| q18 | no verified fallback answer: HTTP 503 (Gemini unavailable) | no verified fallback answer: HTTP 429 (Gemini 503, then primary cooldown) |
| Real Gemini answers verified | 0 | 0 |

The failover path through the verifier remains unverified live because Gemini never answered in either session.

## Optional fallback-disabled run

Skipped. The after run spent 38,085 Groq tokens and stopped early, and the day total would reach about 202K with another full session, which is not clearly within quota. The `--no-fallback` option was added to the runner (blank `LLM_FALLBACK_*` for that process only, `backend/.env` untouched) and has only an offline test, so the run is ready for when quota allows: `python -m tests.eval.run_sustained_session --tag phase9_sustained_session_nofallback --no-fallback`.

## Limits

One session per condition, one day, one machine. The two sessions differ in Gemini availability and LLM output variance, so the success rates (0.571 and 0.556) do not show the fix helping or hurting on their own; the routing and decision-log evidence above does.


---

# Three-way comparison: before, after task 60, Groq-only after task 62

Task 63. Sources: `phase9_sustained_session.json` (A, before), `phase9_sustained_session_after.json` (B, after task 60, Groq plus Gemini fallback) and `phase9_sustained_session_nofallback.json` / `.md` (C, task 62 code, `--no-fallback`, Groq only). Same seed 20240601, same 21-question plan, same forced-failover questions (q08, q18, one retry each), one persistent `shared_health()` with no resets, temp Chroma store, `backend/chroma_data/` untouched. C ran at commit `62f621e` plus the uncommitted Phase 9 code.

**C did not complete the plan.** It ran 18 of 21 questions. q21, x03 and q15 were skipped by the runner's quota stop ("daily/quota-exhausted limit hit"). **That stop was a false trigger, not a daily limit.** The q20 429 message from Groq was a per-minute limit: tokens per minute (TPM), limit 8000, used 3481, requested 6144, "try again in 12.1875s". No TPD/daily message appeared. The runner stopped because the health tracker recorded the failure as `quota_exhausted` with a 1,296 s cooldown, so the Retry-After sent to the client was 13 s but the cooldown row was 1,296 s; the runner's stop test reads the cooldown/kind. The likely cause is `extract_hint()` in `backend/rag/provider_health.py`, which takes the largest of `retry-after`, `x-ratelimit-reset-requests` and `x-ratelimit-reset-tokens`. A 1,296 s (21.6 min) value is probably the requests-per-day reset header, which pushes `classify()` over the 120 s short-throttle cap into the quota kind. I did not capture the raw headers, so this is an inference. I did not change any code. It is a bug to review (a TPM 429 should be a short throttle).

## Headline numbers

| | A before | B after task 60 | C Groq-only after task 62 |
|---|---|---|---|
| Questions run / skipped | 21 / 0 | 18 / 3 | 18 / 3 |
| HTTP 200 | 13 | 12 | 15 |
| HTTP errors | 8 | 6 | 3 |
| Success rate (success + correct refusal, over run) | 0.571 (12/21) | 0.556 (10/18) | 0.778 (14/18) |
| Classes | success 9, correct_refusal 3, wrong_refusal 1, error 8 | success 8, correct_refusal 2, wrong_refusal 2, error 6 | success 12, correct_refusal 2, wrong_refusal 1, error 3 |
| Answered by | primary 13 | primary 12 | primary 15 |
| Stop reason | plan completed | 5 consecutive errors | quota stop (false trigger, see above) |
| Session wall time | 499.3 s | 563.0 s | 407.1 s |

The three runs ran different question sets after q14. On plan questions 1-16 (the realistic phase, same in all): HTTP 200 on 11/16 (A), 12/16 (B), 14/16 (C).

## Errors by cause

| Cause | A | B | C |
|---|---|---|---|
| Healthy Groq, call preflight-routed to failing Gemini | 3 (q03, q07, q10) | 0 as terminal error | 0 (no fallback) |
| Preflight rejected | 3 (q20, x03, q15) | 0 | 0 (all 18 decisions were `call`) |
| Injected primary 429, fallback failed | 2 (q08, q18) | 2 (q08, q18) | 0 |
| Injected primary 429, clean 429 with Retry-After 1, no fallback | n/a | n/a | 2 (q08, q18) |
| Both providers in cooldown, refused locally | 0 | 4 (q06, q10, q09, q20) | 0 |
| Real Groq 429 returned to the client | 0 | 0 | 1 (q20, TPM) |
| Speech-to-text failure | 0 | 0 | 0 |

Preflight decisions in C: 18 questions, 20 decision lines (q08 and q18 logged two attempts). All were `decision=call`. Reasons: `within_margin` and `no_window` normally, and `over_margin_reset_too_long` on q14, q08 (both attempts), q09 and q20. With no fallback configured, an over-margin shortfall with a long reset has nowhere to go, so the call is made. No question was waited or rejected.

## Routing counts (telemetry records, all attempts)

| provider/outcome | A | B | C |
|---|---|---|---|
| primary/answered | 13 | 12 | 15 |
| primary/skipped_quota | 7 | 1 | 0 |
| primary/waited | 1 | 0 | 0 |
| primary/failed | 3 (injected) | 3 (injected) | 5 (4 injected on q08, q18; 1 real TPM 429 on q20) |
| primary/skipped_cooldown | 0 | 4 | 0 |
| fallback/failed | 7 | 4 | 0 |
| fallback/skipped_cooldown | 0 | 4 | 0 |
| fallback/answered | 0 | 0 | 0 |

## Tokens (Groq, provider-reported)

| | A | B | C |
|---|---|---|---|
| Groq calls answered | 13 | 12 | 15 |
| Total tokens | 43,112 | 38,085 | 52,712 |
| Prompt / completion / reasoning | 33,989 / 9,123 / 7,150 | 30,892 / 7,193 / 5,484 | 40,859 / 11,853 / 9,523 |
| Tokens per answered call | 3,316 | 3,174 | 3,514 |
| Burst phase | 6,321 | 0 | 4,295 (q09 only) |

C used 52,712 tokens against the task's estimate of about 40K, because it answered more questions (15 against 12-13). Estimated day total is about 157K + 52.7K = about 210K. No TPD limit was hit. Whisper audio is not in these totals.

## Latency (total request seconds)

| Phase | A n / p50 / p95 | B n / p50 / p95 | C n / p50 / p95 |
|---|---|---|---|
| realistic (not forced) | 14 / 2.501 / 6.912 | 14 / 2.327 / 4.764 | 14 / 2.755 / 5.838 |
| burst | 5 / 0.571 / 2.538 | 2 / 0.549 / 0.581 | 2 / 13.897 / 17.971 |
| forced failover | 2 / 2.331 / 4.792 | 2 / 2.581 / 25.718 | 2 / 0.658 / 0.662 |
| all | 21 / 2.418 / 6.897 | 18 / 2.327 / 25.718 | 18 / 2.755 / 17.971 |

C's burst times are real Groq waits. q09 took 13.9 s (a 429, an SDK retry after 11 s, then success). q20 took 18.0 s (429, SDK retry after 17 s, 429 again). A's and B's fast burst figures are local refusals, not answers. Forced-failover requests in C are 0.66 s because the injected 429 never reaches the network and there is no fallback call to wait for (B's 25.7 s was a Gemini timeout).

## Burst behaviour

- A: 5 burst questions, 2 answered, 3 rejected by preflight.
- B: both reached burst questions were refused locally by cooldowns; 3 never ran.
- C: against a healthy Groq, 1 of 2 reached burst questions completed (q09, after one real TPM 429 and an SDK retry). q20 failed with a real TPM 429 (requested 6,144 against 4,519 of 8,000 free) after one SDK retry. The runner then stopped, so q21, x03 and q15 were not run. The burst does not fully complete against a healthy Groq with an 8,000 TPM limit when the requests are about 3K to 6K tokens each: q09 needed one SDK retry, q20 needed a longer wait than the SDK's single retry gave. There is no other provider to take over, so the user gets a clean 429 with Retry-After 13.

## Recovery after the injected 429s

| | A | B | C |
|---|---|---|---|
| q08 | 503; recovered at next question | 503 after 112.0 s; recovered at next | clean 429, Retry-After 1; q22 succeeded 32.8 s after the first error (includes the 2 s retry wait and the 10-30 s plan gap) |
| q18 | 503 | streak of 5 429s, still open at stop | clean 429, Retry-After 1; q06 succeeded 24.7 s after the first error |
| Cooldown after injected 429 | not recorded | 60 s (escalating streak) | 1.0 s (matches the injected hint, as task 62 intends) |

The cooldown after each injected 429 in C was 1.0 s (kind `rate_limited`) and the next question went straight to Groq. The task 62 hint-equals-cooldown change removed the B failure mode where two injected 429s built a 60 s cooldown and refused four following questions.

## Real Groq 429s and TPM behaviour (C)

- q09 (#17): preflight `over_margin_reset_too_long`, left 571 tokens beforehand. Groq 429, SDK retried after 11 s (`max_retries=1` with no fallback), then 200 at 13.3 s. Answered.
- q20 (#18): preflight `over_margin_reset_too_long`, left 1,880 tokens. Groq 429 (used 3,481, requested 6,144, limit 8,000, retry in 12.2 s), SDK retry after 17 s, 429 again at 17.3 s. Failed with HTTP 429, Retry-After 13, cooldown recorded as 1,296 s `quota_exhausted` (misclassified, see top).
- Tokens-left snapshots show the 8,000 TPM window being used hard: after q07 and q14 only 126 and 140 tokens remained, and calls still succeeded (q14 at #10, q08 retry at #11 was injected). The preflight never waited or rejected. Without a fallback, the preflight cannot avoid a call, so it only logs `over_margin_*`. The refill worked: after q08's injected 429, 33 s later q22 saw 3,576 tokens left.

## Engineering effects versus environment effects

Engineering (visible in logs):
- Task 60: no preflight rejections (A had 3), no routing of healthy-Groq questions to a failing fallback (A had 3).
- Task 62: injected 429s cool down for the hint (1 s) and recover at the next question, with 0 cascade refusals (B had 4). With no fallback, a 429 is returned with Retry-After and Groq answers 15 of 15 non-injected, non-rate-limited calls.
- Bug found in C: a TPM 429 was recorded as a quota failure with a 1,296 s cooldown and tripped the runner's daily-limit stop. In a long-running server this would block Groq for 21 minutes after a one-minute throttle. This needs review before commit.

Environment:
- Gemini availability: 0 verified fallback answers in A and B (503 or timeout); C removed Gemini altogether, so C's recovery and success numbers are not a test of failover.
- Groq load: A and B saw no real 429; C saw 3 (q09 once, q20 twice) because it answered more questions in the same window and the burst questions are 4K to 6K tokens against an 8,000 TPM limit.
- Stochasticity: wrong refusals changed question to question (A q22; B q05, q17; C q22).

## Verifier refusals on answerable questions (C)

- q22 (buried_evidence): HTTP 200, status `unknown`, 1 claim dropped with `quote_not_in_cited_evidence`. The model's quote began with a `# Semicolon, not comma: ...` comment-style prefix, which is not a verbatim substring of the cited commit evidence, so the verifier dropped the only claim and refused. This is the same question that was a wrong refusal in A, so it is repeatable and probably tied to how this evidence is laid out, not to noise. Not investigated further.
- q14 and q13 were unanswerable and correctly refused. q05 and q17 answered correctly in C.

## Limits

One session per condition, one day, one machine; C is incomplete (18 of 21) because of the false-trigger stop. C's higher success rate (0.778) is mainly due to the absence of Gemini failures and cooldown cascades; it should not be read as a quality gain. The q20 TPM misclassification and the q22 verifier refusal are open items.
