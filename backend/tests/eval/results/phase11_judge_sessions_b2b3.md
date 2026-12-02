# Phase 11 judge-like sessions on the provider chain (2026-12-02T15:03:09Z)

Observed numbers from one live run on one machine and day. All failures are genuine (no fault injection). The app was `main.app` through `TestClient`, fixture repositories `ledgerd` and `beacon` in a temporary Chroma store, cache off, `backend/chroma_data/` not used. Success means a verified answer (answered or partial, at least 1 verified claim, every cited SHA in the asked repository) or a correct refusal on an evidence-insufficient question. HTTP 200 alone is not success.

- Commit `fae6234` (uncommitted Phase 11 code present: True); chain groq_120b, cf_120b, groq_20b
- Stop reason: all planned sessions ran; wall time 201.4 s
- Groq tokens spent 18325 (budget 110000); Cloudflare neurons this run 699.49 (cap 5246 after 2754 used earlier today of 10,000)

Each session is a fresh app instance: a new `TestClient`, `shared_health()` reset, a new temporary Chroma store with a re-ingest and new engines. Gaps of 0 to 5 s between questions (seeded) mimic a person reading the answer; they are not rate-limit pacing. In a real deployment provider health persists across judges in one backend process, so a fresh-app session here is a worst case (no learned cooldowns) or an approximation, not an exact replay.

## Per session

| session | seed | questions run | success | rate | answered by | p50 s | p95 s |
|---|---|---|---|---|---|---|---|
| B2 | 2202 | 6/6 | 4 | 0.667 | {'groq_120b': 4, 'none': 1} | 2.118 | 42.229 |
| B3 | 3303 | 6/6 | 6 | 1.0 | {'cf_120b': 6} | 10.155 | 12.454 |

## Overall (all judge sessions)

- Questions run 12; success (verified answer or correct refusal) **10/12 = 0.833**
- Classes: {'success': 8, 'correct_refusal': 2, 'wrong_refusal': 1, 'error': 1}; wrong refusals on answerable questions: 1; HTTP errors: 1
- Answered by (HTTP 200): {'groq_120b': 4, 'none': 1, 'cf_120b': 6}; verified answers by provider: {'groq_120b': 3, 'cf_120b': 5}; answers from a non-primary provider: 6
- Latency, all questions: p50 4.776 s, p95 42.229 s (n=12); HTTP 200 only: p50 9.293 s, p95 42.229 s
- Latency by answering provider: {'groq_120b': {'n': 4, 'p50_s': 2.118, 'p95_s': 3.595}, 'cf_120b': {'n': 6, 'p50_s': 10.155, 'p95_s': 12.454}}
- Real provider calls, tokens and neurons: {'groq_120b': {'calls': 5, 'tokens': 12616, 'neurons': 0.0}, 'cf_120b': {'calls': 7, 'tokens': 19487, 'neurons': 699.49}, 'groq_20b': {'calls': 3, 'tokens': 5709, 'neurons': 0.0}}; Groq tokens 18325; Cloudflare neurons 699.49
- Failed attempts by provider/outcome/reason (all genuine, no injection): {'cf_120b/failed/timeout': 1, 'groq_20b/invalid_output/invalid_output': 1, 'groq_20b/failed/rate_limited': 1, 'groq_120b/failed/quota_exhausted': 1}
- Providers skipped by cooldown or preflight: {'groq_120b:skipped_quota': 2, 'cf_120b:skipped_cooldown': 1, 'groq_120b:skipped_cooldown': 5}
- Genuine request errors: [{'session': 'B2', 'seq': 6, 'qid': 'q02', 'http_status': 429, 'category': 'rate_limited', 'failures': [{'provider': 'groq_20b', 'outcome': 'failed', 'reason': 'rate_limited'}]}]
- Recovery after an error streak: [{'first_error': 'B2#6', 'errors': 1, 'recovered_at': 'B3#1', 'seconds': -66.7}]

## Session B2

Wall time 67.7 s; skipped none.

- Questions run 6; success (verified answer or correct refusal) **4/6 = 0.667**
- Classes: {'success': 3, 'correct_refusal': 1, 'wrong_refusal': 1, 'error': 1}; wrong refusals on answerable questions: 1; HTTP errors: 1
- Answered by (HTTP 200): {'groq_120b': 4, 'none': 1}; verified answers by provider: {'groq_120b': 3}; answers from a non-primary provider: 0
- Latency, all questions: p50 2.118 s, p95 42.229 s (n=6); HTTP 200 only: p50 3.345 s, p95 42.229 s
- Latency by answering provider: {'groq_120b': {'n': 4, 'p50_s': 2.118, 'p95_s': 3.595}}
- Real provider calls, tokens and neurons: {'groq_120b': {'calls': 4, 'tokens': 12616, 'neurons': 0.0}, 'cf_120b': {'calls': 1, 'tokens': 0, 'neurons': 0.0}, 'groq_20b': {'calls': 3, 'tokens': 5709, 'neurons': 0.0}}; Groq tokens 18325; Cloudflare neurons 0.0
- Failed attempts by provider/outcome/reason (all genuine, no injection): {'cf_120b/failed/timeout': 1, 'groq_20b/invalid_output/invalid_output': 1, 'groq_20b/failed/rate_limited': 1}
- Providers skipped by cooldown or preflight: {'groq_120b:skipped_quota': 2, 'cf_120b:skipped_cooldown': 1}
- Genuine request errors: [{'session': 'B2', 'seq': 6, 'qid': 'q02', 'http_status': 429, 'category': 'rate_limited', 'failures': [{'provider': 'groq_20b', 'outcome': 'failed', 'reason': 'rate_limited'}]}]
- Recovery after an error streak: [{'first_error': 'B2#6', 'errors': 1, 'recovered_at': None}]

## Session B3

Wall time 68.4 s; skipped none.

- Questions run 6; success (verified answer or correct refusal) **6/6 = 1.0**
- Classes: {'success': 5, 'correct_refusal': 1}; wrong refusals on answerable questions: 0; HTTP errors: 0
- Answered by (HTTP 200): {'cf_120b': 6}; verified answers by provider: {'cf_120b': 5}; answers from a non-primary provider: 6
- Latency, all questions: p50 10.155 s, p95 12.454 s (n=6); HTTP 200 only: p50 10.155 s, p95 12.454 s
- Latency by answering provider: {'cf_120b': {'n': 6, 'p50_s': 10.155, 'p95_s': 12.454}}
- Real provider calls, tokens and neurons: {'groq_120b': {'calls': 1, 'tokens': 0, 'neurons': 0.0}, 'cf_120b': {'calls': 6, 'tokens': 19487, 'neurons': 699.49}}; Groq tokens 0; Cloudflare neurons 699.49
- Failed attempts by provider/outcome/reason (all genuine, no injection): {'groq_120b/failed/quota_exhausted': 1}
- Providers skipped by cooldown or preflight: {'groq_120b:skipped_cooldown': 5}
- Genuine request errors: none
- Recovery after an error streak: no error streak

## Engineering effect versus provider load and luck

- Engineering (chain routing): 5 of 8 verified answers came from cf_120b or groq_20b. A Groq-only chain would have had to answer these from groq_120b alone, which is limited to 8,000 tokens per minute. The chain, not a rate-limit wait, produced them.
- Cooldown and preflight skips avoided calls to a throttled provider: see the skipped counts above.
- Provider load (not engineering): 3 real provider calls failed during the run; 1 questions ended in an HTTP error.
- Luck and model behaviour: wrong refusals on answerable questions (1 here) come from the answering model's output and the verifier, not from routing. The routing numbers depend on that day's quota and traffic.
- Questions whose first real attempt went to groq_120b: 5 of 12.

## Comparison with Phase 9

- Phase 9 Groq-only sustained session (`phase9_sustained_session_nofallback`, 18 questions, 10 to 30 s pacing plus a burst): 14/18 = 0.778. The first Phase 9 session: 0.571.
- Judge sessions here: 10/12 = 0.833. Different question sets, fewer questions and short gaps; indicative only.

## Per question

| session | # | id | mode | category | HTTP | status | answered by | attempts | skipped | verified | dropped | cited in asked repo | latency s | Groq tok | neurons | class |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B2 | 1 | q22 | typed | buried_evidence | 200 | answered | groq_120b | 1 groq_120b | - | 1 | 1 | True | 3.345 | 3352 | - | **success** |
| B2 | 2 | q14 | typed | unanswerable | 200 | unknown | groq_120b | 1 groq_120b | - | 0 | 0 | n/a (no citations) | 2.043 | 2701 | - | **correct_refusal** |
| B2 | 3 | q06 | typed | multi_commit_evolution | 200 | unknown | - | 2 cf_120b>groq_20b | groq_120b:skipped_quota | 0 | 0 | n/a (no citations) | 42.229 | 5709 | - | **wrong_refusal** |
| B2 | 4 | q05 | typed | multi_commit_evolution | 200 | answered | groq_120b | 1 groq_120b | - | 3 | 0 | True | 3.595 | 4279 | - | **success** |
| B2 | 5 | x02 | typed | documented_decision | 200 | answered | groq_120b | 1 groq_120b | - | 1 | 0 | True | 2.118 | 2284 | - | **success** |
| B2 | 6 | q02 | typed | documented_decision | 429 | - | - | 1 groq_20b | groq_120b:skipped_quota, cf_120b:skipped_cooldown | - | - | n/a (no citations) | 0.916 | 0 | - | **error** |
| B3 | 1 | q24 | typed | buried_evidence | 200 | answered | cf_120b | 2 groq_120b>cf_120b | - | 1 | 0 | True | 9.293 | 0 | 144.3 | **success** |
| B3 | 2 | q15 | typed | unanswerable | 200 | unknown | cf_120b | 1 cf_120b | groq_120b:skipped_cooldown | 0 | 0 | n/a (no citations) | 4.776 | 0 | 77.65 | **correct_refusal** |
| B3 | 3 | q03 | typed | documented_decision | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_cooldown | 1 | 0 | True | 10.354 | 0 | 96.32 | **success** |
| B3 | 4 | x03 | typed | cross_repo_isolation | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_cooldown | 1 | 0 | True | 10.532 | 0 | 77.45 | **success** |
| B3 | 5 | q07 | typed | bug_fix | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_cooldown | 2 | 0 | True | 12.454 | 0 | 152.03 | **success** |
| B3 | 6 | q23 | typed | buried_evidence | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_cooldown | 1 | 0 | True | 10.155 | 0 | 151.74 | **success** |

## Limits

- Single samples on one machine and day. The question counts are small, so one failure moves a rate by 5 points or more.

## Follow-up notes (B2 and B3 re-run, added by hand from the telemetry and rows above)

- B1 is unchanged in `phase11_judge_sessions.*` and was not re-run. The earlier aborted B2 attempt (1 question, q22, wrong refusal from cf_120b after a groq_120b daily-limit 429) stays in that file and is **excluded** from the totals below. This run is a fresh B2 and B3 (same seeds and plans, `--only B2,B3`).
- New stop rule: the run stops only when every provider is daily-exhausted or disabled, or when groq_20b exceeds about 40K tokens or Cloudflare projects past 8,000 neurons per day. It did not trip (groq_20b used 5,709 tokens; Cloudflare 699 neurons this run, about 3,453 today).
- Cache off, no fault injection, `LLM_PROVIDERS=groq_120b,cf_120b,groq_20b` in the process only.

### Routing and genuine events

- B2: groq_120b was NOT in a daily-limit state at the start. It answered 4 of 6 (q22 success, q14 correct refusal, q05 success, x02 success). At q06 and q02 the token-window preflight skipped it (`skipped_quota`, 0 ms). q06: cf_120b timed out after 35.1 s, then groq_20b returned invalid output, so the question ended as a wrong refusal (42.2 s). q02: groq_120b skipped, cf_120b skipped by its timeout cooldown, groq_20b answered 429 `rate_limited` in 0.2 s, so the API returned HTTP 429 (genuine error, 0.9 s).
- B3: groq_120b returned the daily-limit 429 on the first call (265 ms, `quota_exhausted`). The engine then answered from cf_120b in the same request (attempt 2, 8.3 s). The other 5 questions each skipped groq_120b by cooldown (0 ms) and went to cf_120b, 6 of 6 answered.
- Daily exhaustion handling: exactly 1 real groq_120b call failed with the daily limit (265 ms), followed by 5 zero-latency cooldown skips. There were no repeated slow calls to groq_120b. In B3 the first request paid about 0.27 s extra before failing over.
- Not exercised: groq_20b as a verified answerer in B3 (cf_120b answered everything), and the case of all three providers exhausted.

### Per session and combined judge totals (B1 + B2 + B3)

| session | success (answer or correct refusal) | rate | p50 s | p95 s | answered by |
|---|---|---|---|---|---|
| B1 | 6/6 | 1.0 | 5.368 | 14.922 | groq_120b 3, cf_120b 3 |
| B2 | 4/6 | 0.667 | 2.118 | 42.229 | groq_120b 4, none 1 (wrong refusal), HTTP 429 1 |
| B3 | 6/6 | 1.0 | 10.155 | 12.454 | cf_120b 6 |
| B1 + B2 + B3 | 16/18 | 0.889 | 5.368 | 42.229 | |

- Genuine failures in B2: one wrong refusal (q06, cf_120b timeout then groq_20b invalid output) and one HTTP 429 (q02, all providers throttled or cooling down). Neither came from a fault injection. The recovery line printed above for B2#6 is an artifact of the two sessions being joined (negative seconds) and should be ignored.
- Latencies: groq_120b answers 1.3 to 3.6 s; cf_120b answers 4.2 to 12.5 s; the 42.2 s outlier is the cf_120b 35 s timeout plus the groq_20b call.
- Single samples on one machine and day; 18 questions, so one failure moves the rate by about 5.6 points.
