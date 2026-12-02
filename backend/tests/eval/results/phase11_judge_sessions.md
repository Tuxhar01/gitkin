# Phase 11 judge-like sessions on the provider chain (2026-12-02T13:37:38Z)

Observed numbers from one live run on one machine and day. All failures are genuine (no fault injection). The app was `main.app` through `TestClient`, fixture repositories `ledgerd` and `beacon` in a temporary Chroma store, cache off, `backend/chroma_data/` not used. Success means a verified answer (answered or partial, at least 1 verified claim, every cited SHA in the asked repository) or a correct refusal on an evidence-insufficient question. HTTP 200 alone is not success.

- Commit `fae6234` (uncommitted Phase 11 code present: True); chain groq_120b, cf_120b, groq_20b
- Stop reason: daily limit named by groq_120b; stopped; wall time 343.4 s
- Groq tokens spent 39200 (budget 110000); Cloudflare neurons this run 2410.15 (cap 7656 after 344 used earlier today of 10,000)

Each session is a fresh app instance: a new `TestClient`, `shared_health()` reset, a new temporary Chroma store with a re-ingest and new engines. Gaps of 0 to 5 s between questions (seeded) mimic a person reading the answer; they are not rate-limit pacing. In a real deployment provider health persists across judges in one backend process, so a fresh-app session here is a worst case (no learned cooldowns) or an approximation, not an exact replay.

## Per session

| session | seed | questions run | success | rate | answered by | p50 s | p95 s |
|---|---|---|---|---|---|---|---|
| B1 | 1101 | 6/6 | 6 | 1.0 | {'groq_120b': 3, 'cf_120b': 3} | 5.368 | 14.922 |
| B2 | 2202 | 1/6 | 0 | 0.0 | {'cf_120b': 1} | 6.439 | 6.439 |
| B3 | 3303 | 0/6 | 0 | None | {} | None | None |

## Incomplete run

The run stopped early: daily limit named by groq_120b; stopped. 11 planned judge questions were NOT run (B2 and B3 are partial or empty). The stop followed the rule to stop on a daily-limit error without repeated retries. The daily-limit classification came from the provider's 429 message text (the message itself is not stored). The success rates below cover only the questions that ran and must not be read as full 6-question session rates.

## Overall (all judge sessions)

- Questions run 7; success (verified answer or correct refusal) **6/7 = 0.857**
- Classes: {'success': 5, 'correct_refusal': 1, 'wrong_refusal': 1}; wrong refusals on answerable questions: 1; HTTP errors: 0
- Answered by (HTTP 200): {'groq_120b': 3, 'cf_120b': 4}; verified answers by provider: {'groq_120b': 2, 'cf_120b': 3}; answers from a non-primary provider: 4
- Latency, all questions: p50 6.439 s, p95 14.922 s (n=7); HTTP 200 only: p50 6.439 s, p95 14.922 s
- Latency by answering provider: {'groq_120b': {'n': 3, 'p50_s': 1.8, 'p95_s': 5.368}, 'cf_120b': {'n': 4, 'p50_s': 9.995, 'p95_s': 14.922}}
- Real provider calls, tokens and neurons: {'groq_120b': {'calls': 4, 'tokens': 9431, 'neurons': 0.0}, 'cf_120b': {'calls': 4, 'tokens': 14594, 'neurons': 555.78}}; Groq tokens 9431; Cloudflare neurons 555.78
- Failed attempts by provider/outcome/reason (all genuine, no injection): {'groq_120b/failed/quota_exhausted': 1}
- Providers skipped by cooldown or preflight: {'groq_120b:skipped_quota': 3}
- Genuine request errors: none
- Recovery after an error streak: no error streak

## Session B1

Wall time 58.3 s; skipped none.

- Questions run 6; success (verified answer or correct refusal) **6/6 = 1.0**
- Classes: {'success': 5, 'correct_refusal': 1}; wrong refusals on answerable questions: 0; HTTP errors: 0
- Answered by (HTTP 200): {'groq_120b': 3, 'cf_120b': 3}; verified answers by provider: {'groq_120b': 2, 'cf_120b': 3}; answers from a non-primary provider: 3
- Latency, all questions: p50 5.368 s, p95 14.922 s (n=6); HTTP 200 only: p50 5.368 s, p95 14.922 s
- Latency by answering provider: {'groq_120b': {'n': 3, 'p50_s': 1.8, 'p95_s': 5.368}, 'cf_120b': {'n': 3, 'p50_s': 13.559, 'p95_s': 14.922}}
- Real provider calls, tokens and neurons: {'groq_120b': {'calls': 3, 'tokens': 9431, 'neurons': 0.0}, 'cf_120b': {'calls': 3, 'tokens': 11644, 'neurons': 446.64}}; Groq tokens 9431; Cloudflare neurons 446.64
- Failed attempts by provider/outcome/reason (all genuine, no injection): none
- Providers skipped by cooldown or preflight: {'groq_120b:skipped_quota': 3}
- Genuine request errors: none
- Recovery after an error streak: no error streak

## Session B2

Wall time 6.4 s; skipped [{'qid': 'q14', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'q06', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'q05', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'x02', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'q02', 'reason': 'daily limit named by groq_120b; stopped'}].

- Questions run 1; success (verified answer or correct refusal) **0/1 = 0.0**
- Classes: {'wrong_refusal': 1}; wrong refusals on answerable questions: 1; HTTP errors: 0
- Answered by (HTTP 200): {'cf_120b': 1}; verified answers by provider: {}; answers from a non-primary provider: 1
- Latency, all questions: p50 6.439 s, p95 6.439 s (n=1); HTTP 200 only: p50 6.439 s, p95 6.439 s
- Latency by answering provider: {'cf_120b': {'n': 1, 'p50_s': 6.439, 'p95_s': 6.439}}
- Real provider calls, tokens and neurons: {'groq_120b': {'calls': 1, 'tokens': 0, 'neurons': 0.0}, 'cf_120b': {'calls': 1, 'tokens': 2950, 'neurons': 109.14}}; Groq tokens 0; Cloudflare neurons 109.14
- Failed attempts by provider/outcome/reason (all genuine, no injection): {'groq_120b/failed/quota_exhausted': 1}
- Providers skipped by cooldown or preflight: none
- Genuine request errors: none
- Recovery after an error streak: no error streak

## Session B3

Wall time 0.0 s; skipped [{'qid': 'q24', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'q15', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'q03', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'x03', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'q07', 'reason': 'daily limit named by groq_120b; stopped'}, {'qid': 'q23', 'reason': 'daily limit named by groq_120b; stopped'}].

- Questions run 0; success (verified answer or correct refusal) **0/0 = None**
- Classes: {}; wrong refusals on answerable questions: 0; HTTP errors: 0
- Answered by (HTTP 200): {}; verified answers by provider: {}; answers from a non-primary provider: 0
- Latency, all questions: p50 None s, p95 None s (n=0); HTTP 200 only: p50 None s, p95 None s
- Latency by answering provider: {}
- Real provider calls, tokens and neurons: {}; Groq tokens 0; Cloudflare neurons 0
- Failed attempts by provider/outcome/reason (all genuine, no injection): none
- Providers skipped by cooldown or preflight: none
- Genuine request errors: none
- Recovery after an error streak: no error streak

## Engineering effect versus provider load and luck

- Engineering (chain routing): 3 of 5 verified answers came from cf_120b or groq_20b. A Groq-only chain would have had to answer these from groq_120b alone, which is limited to 8,000 tokens per minute. The chain, not a rate-limit wait, produced them.
- Cooldown and preflight skips avoided calls to a throttled provider: see the skipped counts above.
- Provider load (not engineering): 1 real provider calls failed during the run; 0 questions ended in an HTTP error.
- Luck and model behaviour: wrong refusals on answerable questions (1 here) come from the answering model's output and the verifier, not from routing. The routing numbers depend on that day's quota and traffic.
- Questions whose first real attempt went to groq_120b: 4 of 7.

## Comparison with Phase 9

- Phase 9 Groq-only sustained session (`phase9_sustained_session_nofallback`, 18 questions, 10 to 30 s pacing plus a burst): 14/18 = 0.778. The first Phase 9 session: 0.571.
- Judge sessions here: 6/7 = 0.857. Different question sets, fewer questions and short gaps; indicative only.

## Per question

| session | # | id | mode | category | HTTP | status | answered by | attempts | skipped | verified | dropped | cited in asked repo | latency s | Groq tok | neurons | class |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B1 | 1 | q04 | typed | multi_commit_evolution | 200 | answered | groq_120b | 1 groq_120b | - | 4 | 0 | True | 5.368 | 4609 | - | **success** |
| B1 | 2 | q08 | typed | bug_fix | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 13.559 | 0 | 167.06 | **success** |
| B1 | 3 | q01 | typed | documented_decision | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 9.995 | 0 | 110.73 | **success** |
| B1 | 4 | x01 | typed | cross_repo_isolation | 200 | answered | groq_120b | 1 groq_120b | - | 1 | 0 | True | 1.8 | 2820 | - | **success** |
| B1 | 5 | q19 | typed | cross_repo_isolation | 200 | answered | cf_120b | 1 cf_120b | groq_120b:skipped_quota | 1 | 0 | True | 14.922 | 0 | 168.85 | **success** |
| B1 | 6 | q13 | typed | unanswerable | 200 | unknown | groq_120b | 1 groq_120b | - | 0 | 0 | n/a (no citations) | 1.625 | 2002 | - | **correct_refusal** |
| B2 | 1 | q22 | typed | buried_evidence | 200 | unknown | cf_120b | 2 groq_120b>cf_120b | - | 0 | 1 | n/a (no citations) | 6.439 | 0 | 109.14 | **wrong_refusal** |

## Limits

- Single samples on one machine and day. The question counts are small, so one failure moves a rate by 5 points or more.
