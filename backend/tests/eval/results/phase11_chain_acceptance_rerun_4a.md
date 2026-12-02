# Phase 11 chain acceptance (2026-12-02T13:26:30Z)

Observed numbers from one live run on one machine and day. Real provider calls are marked genuine; faults created by the harness are marked injected. The app was `main.app` through `TestClient` with a temporary Chroma store (`ledgerd` and `beacon` fixtures), one persistent `shared_health()` and no cooldown reset after start (the runner only waited for cooldowns to expire). The answer cache was off. `backend/chroma_data/` was not used.

## Run

- Commit `fae6234` (uncommitted Phase 11 code present: True)
- Chain: groq_120b, cf_120b, groq_20b; stop reason: all scenarios ran; wall time 113.6 s
- Groq tokens spent 14551 of 40000; Cloudflare neurons used 0.0 (cap 6000 of 10000 per day)
- Passed 3 of 3 scenarios run; failed none; skipped none
- Injected failures fired: 2; genuine provider failures: none
- Latency of HTTP 200 answers: p50 2.965 s, p95 4.83 s (n small)
- Verified live answers per provider (passed scenarios): {'groq_120b': 1, 'cf_120b': 0, 'groq_20b': 2}

## Scenarios

| # | scenario | HTTP | status | answered by | verified | dropped | cited in asked repo | latency s | Groq tokens | neurons | injected | result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3r | Real third provider after injected 429 on both (re-run) | 200 | answered | groq_20b | 4 | 0 | True | 2.348 | 4405 | - | groq_120b:429/80, cf_120b:429/80 | **PASS** |
| 4ar | Cooldown: next request skips the cooled providers (re-run) | 200 | answered | groq_20b | 3 | 0 | True | 2.965 | 4785 | - | none | **PASS** |
| 4br | Recovery: groq_120b used again after Retry-After (re-run) | 200 | answered | groq_120b | 6 | 0 | True | 4.83 | 5361 | - | none | **PASS** |

## Detail

### 3r. Real third provider after injected 429 on both (re-run) (PASS)

- Question `q04` on `ledgerd`; 429 (retry-after 80) on groq_120b and cf_120b
- Injected (fired): ['groq_120b', 'cf_120b']; genuine failures: none
- Real provider calls: ['groq_20b']; waited before 0.0 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 78.2, 'cf_120b': 78.2, 'groq_20b': 0.0}
- Citations: ['a07', 'a08', 'a09', 'a10']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(no_window); groq_120b/failed/rate_limited/0ms; preflight:cf_120b=call(no_window); cf_120b/failed/rate_limited/0ms; preflight:groq_20b=call(no_window); groq_20b/answered/rate_limited/1750ms; chain:answered attempts=3 providers=groq_120b,cf_120b,groq_20b

### 4ar. Cooldown: next request skips the cooled providers (re-run) (PASS)

- Question `q05` on `ledgerd`; no injection; 60 s pause so the groq_20b window refills
- Injected (fired): none; genuine failures: none
- Real provider calls: ['groq_20b']; waited before 60.0 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 15.3, 'cf_120b': 15.3, 'groq_20b': 0.0}
- Citations: ['a11', 'a12', 'a13']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: groq_120b/skipped_cooldown/cooldown/0ms; cf_120b/skipped_cooldown/cooldown/0ms; preflight:groq_20b=call(no_window); groq_20b/answered/none/2421ms; chain:answered attempts=1 providers=groq_20b

### 4br. Recovery: groq_120b used again after Retry-After (re-run) (PASS)

- Question `q06` on `ledgerd`; waits only for groq_120b
- Injected (fired): none; genuine failures: none
- Real provider calls: ['groq_120b']; waited before 15.8 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 0.0, 'cf_120b': 0.0, 'groq_20b': 0.0}
- Citations: ['a02', 'a03', 'a06', 'a10', 'a14', 'a15']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(no_window); groq_120b/answered/none/4280ms; chain:answered attempts=1 providers=groq_120b

## Limits

- Single samples. Injected failures never reached the network; the answering provider in each scenario was a real call.
- Scenario 4 uses a 20 s injected hint (not 3 s) on groq_120b so the next request can observe the skip while the real Cloudflare and Groq calls run.
- A scenario that needed a provider skipped for budget is marked SKIPPED, not PASS.
- Cloudflare neurons are the sum of the `cf-ai-neurons` response header over real calls.
