# Phase 17 gates A, B, C and real checks (2026-12-03)

Single runs on one machine and day, not guarantees. No keys, password, cookies, account ID, prompts or commit text are recorded.

## Gate A: security
- Fail-closed (`DEMO_PASSWORD` empty): healthz 503 `{"status": "not_ready", "ready": false}`, `/api/repos` 503.
- `tools/verify_hosted.py` against native `serve:app` (test-only fake LLM): exit 0, 33/33 checks.

| Check | Result | Detail |
|---|---|---|
| healthz ready | PASS | got 200 |
| status demo:true | PASS | got 200 |
| status authenticated with a demo repo summary | PASS |  |
| no cookie: GET /api/repos -> 401 | PASS | got 401 |
| no cookie: POST /api/rag/answer -> 401 | PASS | got 401 |
| no cookie: POST /api/audio/stt -> 401 | PASS | got 401 |
| no cookie: POST /api/audio/transcribe -> 401 | PASS | got 401 |
| no cookie: GET /api/tts/stream -> 401 | PASS | got 401 |
| no cookie: POST /api/tts/stream -> 401 | PASS | got 401 |
| no cookie: GET /api/turns/0123456789abcdef -> 401 | PASS | got 401 |
| no cookie: GET /api/repos/0123456789abcdef/commits/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa -> 401 | PASS | got 401 |
| no cookie: POST /api/ingest -> 401 | PASS | got 401 |
| no cookie: DELETE /api/repos/0123456789abcdef -> 401 | PASS | got 401 |
| no cookie: GET /api/nope -> 401 | PASS | got 401 |
| wrong password -> 401 | PASS | got 401 |
| login with the real password -> 200 (two sessions) | PASS | got 200/200 |
| session cookie is HttpOnly | PASS |  |
| Origin mismatch on POST -> 403 | PASS | got 403 |
| POST without Origin or Referer -> 403 | PASS | got 403 |
| POST /api/ingest -> 403 | PASS | got 403 |
| DELETE /api/repos/x -> 403 | PASS | got 403 |
| foreign repo_id commit lookup -> 404 | PASS | got 404 |
| foreign repo_id question -> 404 | PASS | got 404 |
| /api/repos lists only the demo repo, no path field | PASS | got 200, 1 repo(s) |
| oversized audio -> 413 | PASS | got 413 |
| oversized JSON body -> 413 | PASS | got 413 |
| over-long question -> 413 | PASS | got 413 |
| over-long TTS text -> 413 | PASS | got 413 |
| /api/nope -> JSON 404 | PASS | got 404 application/json |
| 429 carries Retry-After | PASS |  |
| 6 quick questions with different X-Forwarded-For: the 6th is 429 | PASS | codes [200, 200, 200, 200, 200, 429] |
| owner session reads its own turn -> 200 | PASS | got 200 |
| another session reads that turn -> 404 | PASS | got 404 |

- Bundle scan of `frontend/dist` (9 files) for `gsk_`, `AIza`, `cfut_`, `DEMO_PASSWORD`, the test password: hits {"gsk_": 0, "AIza": 0, "cfut_": 0, "DEMO_PASSWORD": 0, "<test password>": 0}.
- Server log scan (7190 bytes): found {"password": false, "session_secret": false, "cookie_name_with_value": false, "GROQ_API_KEY_value": false, "CF_ACCOUNT_ID_value": false, "CF_API_TOKEN_value": false, "gsk_": false, "AIza": false, "cfut_": false}; session-token-shaped strings: 0.

## Gate B: regression
- Backend pytest: 698 passed (690 before this task plus 8 new tests in `test_fake_llm.py`).
- Frontend `npm test`: 372 passed in 37 files. `npm run build`: OK.
- Local mode ingest, list and delete: `tests/test_demo_mode.py::test_local_mode_ingest_list_delete_still_work` (part of the 698).

## Gate C: native resources
**Native Windows process, no CPU cap, not a container.** Real local MiniLM embeddings, real edge-tts. The chat provider is the test-only fake (`DEMO_FAKE_LLM=1`, 1.5 s simulated latency), so latencies below exclude real inference. Target 450 MB. The container gate is deferred to Render.

Process start to healthz ready: 7.6 s.

| Phase | Peak RSS MB | End RSS MB |
|---|---|---|
| 1 start to ready | 145.2 | 145.2 |
| 2 idle 10 s | 146.1 | 146.1 |
| 3 first query | 302.6 | 201.3 |
| 4 ten sequential queries | 337.3 | 203.4 |
| 5 three concurrent queries | 313.5 | 204.0 |
| 6 TTS stream ~1000 chars | 206.3 | 206.3 |
| 7 idle after load 5 s | 206.3 | 206.3 |

Overall peak: **337.3 MB** against the 450 MB target.
- First query: {"http": 200, "status": "answered", "cited": 1, "latency_s": 3.14}.
- Ten sequential queries: codes [200, 200, 200, 200, 200, 200, 200, 200, 200, 200], latency 2.08 to 2.12 s.
- Three concurrent (LLM pool 2): [{"http": 503, "latency_s": 2.07, "retry_after": "5"}, {"http": 200, "latency_s": 2.1, "retry_after": null}, {"http": 200, "latency_s": 2.67, "retry_after": null}]. One request got 503 `Kin is busy` with Retry-After 5, as designed.
- TTS about 1000 characters (real edge-tts): {"http": 200, "chars": 1000, "bytes": 398448, "first_byte_s": 3.04, "total_s": 7.89}.
- The server was stopped with `terminate()`; on Windows that reports exit code 1, and no process was left running.

## Real inference (Groq/Cloudflare chain, native process)
Server ready in 7.4 s. Counted: 4 questions (1 through `verify_hosted.py --real-questions 1 --skip-quota-burst`, 3 direct) and 1 voice round trip. The engine does not log token counts; at about 3.1K tokens per answer (earlier estimate) the run is about 15K tokens, within the 20K budget (estimate, not measured).

| Question | HTTP | Status | Claims | Dropped | Cited (short SHA) | In demo repo | Latency s |
|---|---|---|---|---|---|---|---|
| basic 1 (SHA-512 fallback signer, via verify_hosted) | 200 | partial | 2 | 0 | 2fed33e | 1/1 | 4.5 |
| multi-commit (fallback signer evolution) | 200 | partial | 4 | 0 | f966a62, 6c58e96, d79c74a, 2fed33e | 4/4 | 28.4 |
| basic 2 (Serializer generic) | 200 | answered | 2 | 0 | 385c0eb | 1/1 | 3.2 |
| evidence-insufficient (cloud host) | 200 | unknown | 0 | 0 | - | 0/0 | 3.1 |

- Voice round trip (edge-tts to ffmpeg WebM, `/audio/transcribe`): HTTP 200, answer status answered, 6 claims, cited 53f34c9, b11475a, 195e5f7, 506ca21 (4/4 in the demo repo), 249120 TTS bytes, first byte 10.5 s, total 19.1 s.
  The automatic transcript string comparison returned false (header text was not kept, so the exact transcript is unverified); the answer cited the jws-deprecation commits the question asked about, which indicates the transcription was usable.
- Providers that answered, in call order: groq_120b answered (2704 ms, reason none); groq_120b skipped_quota (0 ms, reason quota_preflight); cf_120b answered (27812 ms, reason quota_preflight); groq_120b answered (2546 ms, reason none); groq_120b skipped_quota (0 ms, reason quota_preflight); cf_120b answered (2452 ms, reason quota_preflight); groq_120b answered (7437 ms, reason none).
- The preflight skipped `groq_120b` twice (`quota_preflight`) and Cloudflare answered; one Cloudflare call took 27.8 s.

| Real-run phase | Peak RSS MB | End RSS MB |
|---|---|---|
| 1 start to ready | 144.9 | 144.9 |
| 2 verify_hosted (1 real question + probes, no burst) | 307.2 | 206.7 |
| 3 real question multi_commit | 312.8 | 208.2 |
| 3 real question basic_2 | 333.8 | 208.2 |
| 3 real question insufficient | 316.1 | 209.1 |
| 4 voice round trip | 317.9 | 210.9 |
| 5 idle after | 211.1 | 211.1 |

- Real-run log scan (password, session secret, cookie, keys): {"password": false, "session_secret": false, "gitkin_demo=": false, "GROQ_API_KEY": false, "CF_ACCOUNT_ID": true, "CF_API_TOKEN": false}. `CF_ACCOUNT_ID` true is the defect below.
- Port released after stop: True.

## Defect found and fixed
- The Cloudflare account ID appeared in two server log lines (`INFO:httpx2: HTTP Request: POST https://api.cloudflare.com/client/v4/accounts/<id>/...`). openai 3.57 logs through `httpx2`, which `main.py` did not silence. Fix: `main.py` now sets `httpx`, `httpcore`, `httpx2` and `httpcore2` to WARNING; `tests/test_log_disclosure.py` covers all four. The live run was not repeated, to stay inside the inference budget; the unit test checks the logger level.

## Gate D
Pending: the maintainer deploys to Render, then runs `python tools/verify_hosted.py <url> --real-questions 2 --skip-quota-burst` with `GITKIN_DEMO_PASSWORD` set.
