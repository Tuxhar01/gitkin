# Phase 11 chain acceptance (2026-12-02T13:23:18Z)

Observed numbers from one live run on one machine and day. Real provider calls are marked genuine; faults created by the harness are marked injected. The app was `main.app` through `TestClient` with a temporary Chroma store (`ledgerd` and `beacon` fixtures), one persistent `shared_health()` and no cooldown reset after start (the runner only waited for cooldowns to expire). The answer cache was off. `backend/chroma_data/` was not used.

## Run

- Commit `fae6234` (uncommitted Phase 11 code present: True)
- Chain: groq_120b, cf_120b, groq_20b; stop reason: all scenarios ran; wall time 135.3 s
- Groq tokens spent 18719 of 40000; Cloudflare neurons used 343.64 (cap 6000 of 10000 per day)
- Passed 9 of 10 scenarios run; failed ['4a']; skipped none
- Injected failures fired: 10; genuine provider failures: [{'sid': '4a', 'provider': 'groq_20b', 'outcome': 'failed', 'reason': 'rate_limited'}]
- Latency of HTTP 200 answers: p50 2.802 s, p95 11.376 s (n small)
- Verified live answers per provider (passed scenarios): {'groq_120b': 3, 'cf_120b': 3, 'groq_20b': 2}

## Scenarios

| # | scenario | HTTP | status | answered by | verified | dropped | cited in asked repo | latency s | Groq tokens | neurons | injected | result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Primary success | 200 | answered | groq_120b | 1 | 0 | True | 2.802 | 3048 | - | none | **PASS** |
| 2 | Real secondary after an injected primary 429 | 200 | answered | cf_120b | 1 | 0 | True | 9.376 | 0 | 96.07 | groq_120b:429/3 | **PASS** |
| 3 | Real third provider after injected 429 and 503 | 200 | answered | groq_20b | 4 | 0 | True | 2.452 | 4572 | - | groq_120b:429/20, cf_120b:503 | **PASS** |
| 4a | Cooldown: next request skips the cooled providers | 429 | - | - | - | - | - | 3.785 | 0 | - | none | **FAIL** |
| 4b | Recovery: groq_120b used again after Retry-After | 200 | answered | groq_120b | 6 | 0 | True | 5.148 | 5544 | - | none | **PASS** |
| 5 | Invalid structured output from groq_120b | 200 | answered | cf_120b | 2 | 0 | True | 11.376 | 0 | 143.1 | groq_120b:invalid | **PASS** |
| 6 | All providers unavailable | 429 | - | - | - | - | - | 0.536 | 0 | - | groq_120b:429/5, cf_120b:503, groq_20b:429/5 | **PASS** |
| 7a | Isolation: beacon answered by cf_120b | 200 | answered | cf_120b | 1 | 0 | True | 9.43 | 0 | 104.47 | groq_120b:429/3 | **PASS** |
| 7b | Isolation: beacon answered by groq_20b | 200 | answered | groq_20b | 1 | 0 | True | 2.072 | 2529 | - | groq_120b:429/3, cf_120b:429/3 | **PASS** |
| 8 | Voice: edge-tts, ffmpeg, /audio/stt, answer, /tts/stream | 200 | answered | groq_120b | 1 | 0 | True | 2.153 | 3026 | - | none | **PASS** |

## Detail

### 1. Primary success (PASS)

- Question `q01` on `ledgerd`; no injection
- Injected (fired): none; genuine failures: none
- Real provider calls: ['groq_120b']; waited before 0.0 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 0.0, 'cf_120b': 0.0, 'groq_20b': 0.0}
- Citations: ['a03']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(no_window); groq_120b/answered/none/2202ms; chain:answered attempts=1 providers=groq_120b

### 2. Real secondary after an injected primary 429 (PASS)

- Question `q02` on `ledgerd`; TPM-style 429 with retry-after 3 on groq_120b
- Injected (fired): ['groq_120b']; genuine failures: none
- Real provider calls: ['cf_120b']; waited before 0.0 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 0.0, 'cf_120b': 0.0, 'groq_20b': 0.0}
- Citations: ['a05']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(within_margin); groq_120b/failed/rate_limited/16ms; preflight:cf_120b=call(no_window); cf_120b/answered/rate_limited/8796ms; chain:answered attempts=2 providers=groq_120b,cf_120b

### 3. Real third provider after injected 429 and 503 (PASS)

- Question `q04` on `ledgerd`; 429 (retry-after 20) on groq_120b, 503 on cf_120b; the longer hint lets scenario 4 observe the skip
- Injected (fired): ['groq_120b', 'cf_120b']; genuine failures: none
- Real provider calls: ['groq_20b']; waited before 0.0 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 18.1, 'cf_120b': 28.1, 'groq_20b': 0.0}
- Citations: ['a07', 'a08', 'a09', 'a10']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(within_margin); groq_120b/failed/rate_limited/0ms; preflight:cf_120b=call(no_window); cf_120b/failed/unavailable/0ms; preflight:groq_20b=call(no_window); groq_20b/answered/unavailable/1875ms; chain:answered attempts=3 providers=groq_120b,cf_120b,groq_20b

### 4a. Cooldown: next request skips the cooled providers (FAIL)

- Question `q05` on `ledgerd`; no injection, no wait after scenario 3
- Injected (fired): none; genuine failures: [{'provider': 'groq_20b', 'outcome': 'failed', 'reason': 'rate_limited'}]
- Real provider calls: ['groq_20b', 'groq_20b']; waited before 0.0 s
- Retry-After: 15; cooldowns after (s): {'groq_120b': 14.3, 'cf_120b': 24.3, 'groq_20b': 28.0}
- Citations: None; retrieved from another repo: None; dropped reasons: None
- Telemetry: groq_120b/skipped_cooldown/cooldown/0ms; cf_120b/skipped_cooldown/cooldown/0ms; preflight:groq_20b=call(within_margin); groq_20b/failed/rate_limited/3234ms; chain:unavailable attempts=1 providers=groq_20b
- FAIL reasons: ['HTTP 429', 'no verified claims', "answered by None, expected 'groq_20b'", 'cited SHAs not all in the asked repository', "genuine provider failure: [{'provider': 'groq_20b', 'outcome': 'failed', 'reason': 'rate_limited'}]"]

### 4b. Recovery: groq_120b used again after Retry-After (PASS)

- Question `q06` on `ledgerd`; waits only for groq_120b
- Injected (fired): none; genuine failures: none
- Real provider calls: ['groq_120b']; waited before 14.8 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 0.0, 'cf_120b': 4.4, 'groq_20b': 8.0}
- Citations: ['a02', 'a03', 'a06', 'a10', 'a14', 'a15']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(no_window); groq_120b/answered/none/4579ms; chain:answered attempts=1 providers=groq_120b

### 5. Invalid structured output from groq_120b (PASS)

- Question `q07` on `ledgerd`; wrapper returns non-JSON content in a 200 reply
- Injected (fired): ['groq_120b']; genuine failures: none
- Real provider calls: ['cf_120b']; waited before 8.5 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 0.0, 'cf_120b': 0.0, 'groq_20b': 0.0}
- Citations: ['a04', 'a05']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(within_margin); groq_120b/invalid_output/invalid_output/0ms; preflight:cf_120b=call(no_window); cf_120b/answered/invalid_output/10780ms; chain:answered attempts=2 providers=groq_120b,cf_120b

### 6. All providers unavailable (PASS)

- Question `q01` on `ledgerd`; injected failure on all three providers
- Injected (fired): ['groq_120b', 'cf_120b', 'groq_20b']; genuine failures: none
- Real provider calls: []; waited before 0.0 s
- Retry-After: 5; cooldowns after (s): {'groq_120b': 5.0, 'cf_120b': 30.0, 'groq_20b': 5.0}
- Citations: None; retrieved from another repo: None; dropped reasons: None
- Telemetry: preflight:groq_120b=call(within_margin); groq_120b/failed/rate_limited/0ms; preflight:cf_120b=call(no_window); cf_120b/failed/unavailable/0ms; preflight:groq_20b=call(no_window); groq_20b/failed/rate_limited/0ms; chain:unavailable attempts=3 providers=groq_120b,cf_120b,groq_20b

### 7a. Isolation: beacon answered by cf_120b (PASS)

- Question `x01` on `beacon`; 
- Injected (fired): ['groq_120b']; genuine failures: none
- Real provider calls: ['cf_120b']; waited before 30.5 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 0.0, 'cf_120b': 0.0, 'groq_20b': 0.0}
- Citations: ['b03']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(no_window); groq_120b/failed/rate_limited/0ms; preflight:cf_120b=call(no_window); cf_120b/answered/rate_limited/8875ms; chain:answered attempts=2 providers=groq_120b,cf_120b

### 7b. Isolation: beacon answered by groq_20b (PASS)

- Question `x02` on `beacon`; 
- Injected (fired): ['groq_120b', 'cf_120b']; genuine failures: none
- Real provider calls: ['groq_20b']; waited before 0.0 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 1.5, 'cf_120b': 1.5, 'groq_20b': 0.0}
- Citations: ['b06']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(no_window); groq_120b/failed/rate_limited/0ms; preflight:cf_120b=call(no_window); cf_120b/failed/rate_limited/0ms; preflight:groq_20b=call(no_window); groq_20b/answered/rate_limited/1531ms; chain:answered attempts=3 providers=groq_120b,cf_120b,groq_20b

### 8. Voice: edge-tts, ffmpeg, /audio/stt, answer, /tts/stream (PASS)

- Question `q03` on `ledgerd`; 
- Injected (fired): none; genuine failures: none
- Real provider calls: ['groq_120b']; waited before 2.0 s
- Retry-After: None; cooldowns after (s): {'groq_120b': 0.0, 'cf_120b': 0.0, 'groq_20b': 0.0}
- Citations: ['a06']; retrieved from another repo: 0; dropped reasons: []
- Telemetry: preflight:groq_120b=call(no_window); groq_120b/answered/none/1609ms; chain:answered attempts=1 providers=groq_120b
- Voice: STT HTTP 200 in 0.473 s; transcript matches intended text: False; TTS {'status': 200, 'content_type': 'audio/mpeg', 'bytes': 29952, 'latency_s': 2.044}

## Limits

- Single samples. Injected failures never reached the network; the answering provider in each scenario was a real call.
- Scenario 4 uses a 20 s injected hint (not 3 s) on groq_120b so the next request can observe the skip while the real Cloudflare and Groq calls run.
- A scenario that needed a provider skipped for budget is marked SKIPPED, not PASS.
- Cloudflare neurons are the sum of the `cf-ai-neurons` response header over real calls.
