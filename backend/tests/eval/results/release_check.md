# Final live reliability check, task 66 (2026-12-02T05:43:39Z)

Observed numbers only. One session, one machine, one day; not a guarantee. Real `TestClient` on `main.app`, temp Chroma store, one persistent `shared_health()` (no reset after start), Groq only (fallback enabled: False). Fixture repos `ledgerd` and `beacon`.

- Stop reason: plan completed; wall 186.7 s
- Total tokens: 32690 (questions 32471, two quota probes 219); Whisper audio is billed separately and not included

## Quota headers (numbers only)

| header | before | after |
|---|---|---|
| x-ratelimit-limit-requests | 1000 | 1000 |
| x-ratelimit-remaining-requests | 998 | 988 |
| x-ratelimit-reset-requests | 2m52.8s | 17m16.8s |
| x-ratelimit-limit-tokens | 8000 | 8000 |
| x-ratelimit-remaining-tokens | 7888 | 220 |
| x-ratelimit-reset-tokens | 840ms | 58.35s |

## Per question (genuine calls)

| # | kind | id | mode | category | HTTP | status | verified | dropped | cited | repo ok | cited in retrieved | standard refusal | total s | tokens |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | normal | q01 | typed | documented_decision | 200 | answered | 1 | 0 | a03 | True | True | False | 2.358 | 2992 |
| 2 | normal | q03 | voice | documented_decision | 200 | answered | 3 | 0 | a02 a03 a06 | True | True | False | 4.163 | 3963 |
| 3 | normal | q04 | typed | multi_commit_evolution | 200 | answered | 3 | 1 | a07 a09 a10 | True | True | False | 4.379 | 4944 |
| 4 | normal | q07 | typed | bug_fix | 200 | answered | 2 | 0 | a04 a05 | True | True | False | 17.849 | 3960 |
| 5 | normal | q13 | typed | unanswerable | 200 | unknown | 0 | 0 | - | True | True | False | 5.828 | 2018 |
| 6 | normal | x01 | typed | cross_repo_isolation | 200 | answered | 1 | 0 | b03 | True | True | False | 5.171 | 2941 |
| 7 | normal | q02 | typed | documented_decision | 200 | answered | 1 | 0 | a05 | True | True | False | 4.171 | 2605 |
| 8 | normal | q14 | typed | unanswerable | 200 | unknown | 0 | 0 | - | True | True | False | 6.681 | 2788 |
| 11 | recovery | q06 | typed | multi_commit_evolution | 200 | answered | 6 | 0 | a02 a03 a06 a10 a14 a15 a19 | True | True | False | 6.755 | 6260 |

## Injected failures (controlled, not genuine)

- Classification of the injected error: {'classify': 'rate_limited', 'hint_s': 12.0}
- Primary cooldown right after the injected 429: 11.98 s, kind rate_limited
- #9 inject q05: HTTP 429, Retry-After 12, fault fired True, provider calls to Groq 0, telemetry [('primary', 'failed', 'rate_limited')], detail 'The language model is rate-limited. Try again shortly.'
- #10 immediate q05: HTTP 429, Retry-After 12, fault fired False, provider calls to Groq 0, telemetry [('primary', 'skipped_cooldown', 'cooldown')], detail 'The language model is rate-limited. Try again shortly.'
- Waited 11.84 s; recovery question answered 19.25 s after the injected response

## Genuine provider errors

None.

## Per-answer checks

- Cross-repo citations: none; citations not in retrieved: none
- Refusals with claims or citations: none; refusals that used the verifier's scoped sentence instead of the exact REFUSAL_TEXT: ['q13', 'q14']; unanswerable wrongly answered: none
- SDK-level retries: the Groq SDK retried once after a real Groq 429 (tokens per minute) on at least #06, #07 and #08 (seen in the console log; the retries were not counted for earlier questions). Each retried call then returned 200, so the user saw no error. These retries are not in the HTTP status column.
- Token budget: questions used more than the 30K target because the recovery question (q06, 7 citations) alone used 6260 tokens.
- Dropped claims total (removed by verifier): 1

## Voice

- q03: STT HTTP 200 in 0.459 s; transcript matches: False

## Frontend: conversation survives a recoverable error

npx vitest run src/__tests__/degradation.test.tsx src/hooks/useVoiceChat.test.ts: 2 files, 20 tests passed

- degradation.test.tsx: keeps the typed input usable after speech-to-text fails
- degradation.test.tsx: still shows the answer text, with a text-only notice, when text-to-speech fails
- useVoiceChat.test.ts: a rejected speak() keeps the answer, ends idle with a notice, and does not throw
- useVoiceChat.test.ts: a rejected play() keeps the answer, ends idle with a notice, and does not throw
- useVoiceChat.test.ts: surfaces an answer failure as an error status

Limitation: No existing test asserts that EARLIER turns stay in the list after a failed /rag/answer (429/503). The tests above cover keeping the current answer and input; the surfaced error status is covered, but earlier-turn survival after an answer failure is not directly tested. No frontend change was made.
