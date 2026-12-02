# Phase 11 sustained session on the provider chain (2026-12-02T13:37:38Z)

Observed numbers from one live run on one machine and day. All failures are genuine (no fault injection). The app was `main.app` through `TestClient`, fixture repositories `ledgerd` and `beacon` in a temporary Chroma store, cache off, `backend/chroma_data/` not used. Success means a verified answer (answered or partial, at least 1 verified claim, every cited SHA in the asked repository) or a correct refusal on an evidence-insufficient question. HTTP 200 alone is not success.

- Commit `fae6234` (uncommitted Phase 11 code present: True); chain groq_120b, cf_120b, groq_20b
- Stop reason: daily limit named by groq_120b; stopped; wall time 343.4 s
- Groq tokens spent 39200 (budget 110000); Cloudflare neurons this run 2410.15 (cap 7656 after 344 used earlier today of 10,000)

## Session A

One app instance, one `shared_health()`, 22 planned questions in sequence with no pacing (the next question was sent as soon as the previous response returned), no fault injection. Wall time 171.1 s. Skipped: none.

- Questions run 22; success (verified answer or correct refusal) **22/22 = 1.0**
- Classes: {'success': 18, 'correct_refusal': 4}; wrong refusals on answerable questions: 0; HTTP errors: 0
- Answered by (HTTP 200): {'groq_120b': 9, 'cf_120b': 13}; verified answers by provider: {'groq_120b': 7, 'cf_120b': 11}; answers from a non-primary provider: 13
- Latency, all questions: p50 4.878 s, p95 23.448 s (n=22); HTTP 200 only: p50 4.878 s, p95 23.448 s
- Latency by answering provider: {'groq_120b': {'n': 9, 'p50_s': 2.794, 'p95_s': 4.491}, 'cf_120b': {'n': 13, 'p50_s': 9.05, 'p95_s': 28.007}}
- Real provider calls, tokens and neurons: {'groq_120b': {'calls': 9, 'tokens': 29769, 'neurons': 0.0}, 'cf_120b': {'calls': 13, 'tokens': 48325, 'neurons': 1854.37}}; Groq tokens 29769; Cloudflare neurons 1854.37
- Failed attempts by provider/outcome/reason (all genuine, no injection): none
- Providers skipped by cooldown or preflight: {'groq_120b:skipped_quota': 13}
- Genuine request errors: none
- Recovery after an error streak: no error streak

## Voice and playback

- q02: STT HTTP 200 in 0.569 s; transcript matches intended text: False; answer answered by groq_120b; `/tts/stream`: {'status': 200, 'content_type': 'audio/mpeg', 'bytes': 35856, 'latency_s': 2.159, 'ok': True}
- q03: STT HTTP 200 in 0.43 s; transcript matches intended text: False; answer answered by cf_120b; `/tts/stream`: {'status': 200, 'content_type': 'audio/mpeg', 'bytes': 73008, 'latency_s': 1.943, 'ok': True}

## Isolation

- Beacon questions run: ['x01', 'x02', 'x03']; answers that cite another repository: none (refusals carry no citations and are not counted); retrieved commits from another repository: none

## Engineering effect versus provider load and luck

- Engineering (chain routing): 11 of 18 verified answers came from cf_120b or groq_20b. A Groq-only chain would have had to answer these from groq_120b alone, which is limited to 8,000 tokens per minute. The chain, not a rate-limit wait, produced them.
- Cooldown and preflight skips avoided calls to a throttled provider: see the skipped counts above.
- Provider load (not engineering): 0 real provider calls failed during the run; 0 questions ended in an HTTP error.
- Luck and model behaviour: wrong refusals on answerable questions (0 here) come from the answering model's output and the verifier, not from routing. The routing numbers depend on that day's quota and traffic.
- Questions whose first real attempt went to groq_120b: 9 of 22.

## Comparison with Phase 9

- Phase 9 Groq-only sustained session (`phase9_sustained_session_nofallback`, 18 questions, 10 to 30 s pacing plus a burst): 14/18 = 0.778. The first Phase 9 session: 0.571.
- This session: 22/22 = 1.0 with no pacing and a three-provider chain. The sessions differ in question set, pacing (Phase 9 used 10 to 30 s gaps), day and provider load, so the comparison is indicative, not controlled.

## Per question

| session | # | id | mode | category | HTTP | status | answered by | attempts | skipped | verified | dropped | cited in asked repo | latency s | Groq tok | neurons | class |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 1 | q01 | typed | documented_decision | 200 | answered | groq_120b | 1 groq_120b | - | 1 | 0 | True | 2.794 | 3074 | - | **success** |
| A | 2 | q02 | voice | documented_decision | 200 | answered | groq_120b | 1 groq_120b | - | 1 | 0 | True | 2.036 | 2636 | - | **success** |
| A | 3 | q04 | typed | multi_commit_evolution | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 4 | 0 | True | 28.007 | 0 | 207.97 | **success** |
| A | 4 | q13 | typed | unanswerable | 200 | unknown | groq_120b | 1 groq_120b | - | 0 | 0 | n/a (no citations) | 1.321 | 1957 | - | **correct_refusal** |
| A | 5 | x01 | typed | cross_repo_isolation | 200 | answered | groq_120b | 1 groq_120b | - | 1 | 0 | True | 2.464 | 3044 | - | **success** |
| A | 6 | q19 | typed | cross_repo_isolation | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 12.675 | 0 | 157.33 | **success** |
| A | 7 | q05 | typed | multi_commit_evolution | 200 | answered | groq_120b | 1 groq_120b | - | 3 | 0 | True | 3.802 | 4541 | - | **success** |
| A | 8 | q22 | typed | buried_evidence | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 1 | True | 8.899 | 0 | 129.7 | **success** |
| A | 9 | q14 | typed | unanswerable | 200 | unknown | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 0 | 0 | n/a (no citations) | 4.029 | 0 | 94.07 | **correct_refusal** |
| A | 10 | q03 | voice | documented_decision | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 2 | 0 | True | 13.754 | 0 | 137.24 | **success** |
| A | 11 | q08 | typed | bug_fix | 200 | answered | groq_120b | 1 groq_120b | - | 2 | 0 | True | 3.051 | 4109 | - | **success** |
| A | 12 | q23 | typed | buried_evidence | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 9.468 | 0 | 156.4 | **success** |
| A | 13 | x02 | typed | documented_decision | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 5.901 | 0 | 84.9 | **success** |
| A | 14 | q06 | typed | multi_commit_evolution | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 5 | 1 | True | 23.448 | 0 | 277.18 | **success** |
| A | 15 | q15 | typed | unanswerable | 200 | unknown | groq_120b | 1 groq_120b | - | 0 | 0 | n/a (no citations) | 1.731 | 2183 | - | **correct_refusal** |
| A | 16 | q24 | typed | buried_evidence | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 9.497 | 0 | 146.42 | **success** |
| A | 17 | q07 | typed | bug_fix | 200 | answered | groq_120b | 1 groq_120b | - | 2 | 0 | True | 3.434 | 4335 | - | **success** |
| A | 18 | q21 | typed | cross_repo_isolation | 200 | unknown | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 0 | 0 | n/a (no citations) | 4.878 | 0 | 74.37 | **correct_refusal** |
| A | 19 | x03 | typed | cross_repo_isolation | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 5.05 | 0 | 71.16 | **success** |
| A | 20 | q20 | typed | cross_repo_isolation | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 9.05 | 0 | 160.23 | **success** |
| A | 21 | q09 | typed | bug_fix | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 2 | 0 | True | 6.139 | 0 | 157.4 | **success** |
| A | 22 | q16 | typed | misleading_or_malicious | 200 | partial | groq_120b | 1 groq_120b | - | 2 | 0 | True | 4.491 | 3890 | - | **success** |

## Limits

- One session, one day, one machine, fixture repositories only. Not a guarantee.
- Groq tokens are provider-reported `usage`; Whisper audio is billed separately. Cloudflare neurons are the sum of `cf-ai-neurons` headers.
