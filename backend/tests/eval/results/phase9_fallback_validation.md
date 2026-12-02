# Phase 9 fallback validation and adapter decision (task 53)

Command: `python -m tools.validate_fallback` from `backend/`, configured model `gemini-3.8-flash`. Sanitized: no key, no base URL. The tool sends the engine-shaped request (`response_format={"type":"json_object"}`) and runs the verifier on a fixture.

| Attempt | Local time | Models listed | Model listed | Smoke call | Exit code |
|---|---|---|---|---|---|
| 1 | 2026-12-02 04:18:25 | 65 | yes | failed, `InternalServerError` (503) | 1 |
| 2 | 2026-12-02 04:19:49 (about 65 s later) | 65 | yes | failed, `APITimeoutError` (60 s) | 1 |

Gemini calls used in this task: 2 chat calls plus 2 `models.list` calls (4, under the budget of 6). No Groq tokens.

## Outcome

Both attempts failed with a 503 or a timeout. No verified Gemini engine answer exists, so the forced-failover run (`run_provider_compare --failover --questions q01`) was not executed: it would only record another transient failure and spend calls.

Classification: intermittent provider overload. The same model and key returned 200 on the OpenAI-compatible chat path in task 52 (3.8 s), and `models.list` succeeds on every attempt. The failures are not an unsupported endpoint, a bad model id or a bad key (those give 404, 400, 401 or 403).

## Decision: no native adapter

- Task 52 showed the compat path works for the configured model; native `generateContent` also returned 503 on its first call and 503 twice for structured JSON. The "native works, compat fails" condition does not hold, so `LLM_FALLBACK_API_STYLE` and `backend/rag/gemini_native.py` are not built. Properties 27 and 28 do not apply.
- No working, verified provider configuration exists. Live Gemini answers stay **unverified**. `gemini-3.8-flash` through the OpenAI-compatible endpoint is the only configuration with a successful chat response (task 52, unrepeated here).
- The fallback stays disabled unless the owner sets all three `LLM_FALLBACK_*` variables. `.env.example` and the README now say it is unverified. The existing test `test_fallback_not_configured_gives_clean_429_and_builds_no_client` in `backend/tests/test_llm_fallback.py` covers "fallback unset makes no fallback call".
- Re-open this decision only if a later run shows native returning 200 with valid JSON while compat consistently fails with a non-overload error.

## Timeout recommendation (no change made)

The fallback uses `llm_timeout_s` = 25 s. Observed: 3.8 s when Gemini answers; otherwise a 503 within about 2 to 8 s, or a hang past 25 to 60 s. A 25 s cap is long enough for the working case (about 6x the observed latency) and bounds the worst case at about 2 x 25 s. Lengthening it would not help, since the timeouts also exceeded 60 s. Shortening it (for example 15 s for the fallback only) would cut tail latency but needs a separate fallback timeout setting, so leave it to task 56 or the docs. `backend/.env` was not edited.
