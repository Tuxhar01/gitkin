# Phase 8 fallback validation (task 44)

Command: `python -m tools.validate_fallback` from `backend/`. Sanitized: no key, no base URL.

| Item | Result |
|---|---|
| Fallback model id | `gemini-3.8-flash` |
| Endpoint | configured (not printed) |
| Models listed | 65 |
| Configured model listed | yes (after stripping the `models/` prefix) |
| Smoke call, run 1 | failed, `APITimeoutError` (60 s client timeout) |
| Smoke call, run 2 | failed, `InternalServerError` (status 503) |
| Latency | not measured (no response arrived) |
| JSON parsed / schema matched | not evaluated |
| Verified / dropped claims | not evaluated |
| Tool exit code | 1 on both runs |

## Interpretation

The model id is valid. Both smoke failures are transient provider errors (timeout, then 503), not an auth or id problem. The request shape was the engine's `RAG_Engine._call_provider`, so a successful call is still unproven for JSON mode on this model. The smoke call and verifier result remain open: re-run the tool when the provider is not overloaded. Task 48 depends on a passing run.

No model change is recommended. `backend/.env` was not edited.

## Notes

- The engine's request shape sets `response_format={"type": "json_object"}` only. It sets no temperature or `max_tokens`, so the tool sends none.
- Engine startup warning for an unlisted model runs only when `FALLBACK_MODEL_CHECK=1` is set. It is off by default and in tests.

## Task 48 re-validation attempts

Same command (`python -m tools.validate_fallback`), run at the start of task 48. Client timeout for the smoke call is 60 s, no SDK retries.

| Attempt | Local time | Models listed | Model listed | Smoke call | Exit code |
|---|---|---|---|---|---|
| 3 | 2026-11-30 (start of task 48) | 65 | yes | failed, `APITimeoutError` | 1 |
| 4 | 2026-11-30 14:03 (after a 120 s wait) | 65 | yes | failed, `APITimeoutError` | 1 |
| 5 | 2026-11-30 14:08 (after a 240 s wait) | 65 | yes | failed, `APITimeoutError` | 1 |

(Attempts 1 and 2 are in the table above: timeout, then 503.) The retry limit of two was used. Gemini still did not return a completion within 60 s, so no latency, JSON parse or verifier result exists from the validation tool. Task 48 runs the fallback through the harness anyway, to record observed behaviour with the engine's 25 s timeout.

## Task 49 diagnosis (3 minimal calls, no Groq tokens)

Model `gemini-3.8-flash` (from `LLM_FALLBACK_MODEL`). openai SDK, `max_retries=0`, 60 s timeout, loaded via `config.Settings()`. Prompt "Reply with OK" (JSON call asked for `{"ok": true}`).

| Call | Request shape | Result | Latency |
|---|---|---|---|
| 1 | plain, no `response_format` | `InternalServerError` HTTP 503 | 4.44 s |
| 2 | `response_format={"type":"json_object"}` | `InternalServerError` HTTP 503 | 2.55 s |
| 3 | plain + `reasoning_effort="low"` | `InternalServerError` HTTP 503 | 7.64 s |

Findings:
- All three calls failed with 503 within 8 s, so none timed out. The failure does not depend on JSON mode, and `reasoning_effort="low"` did not change it.
- A trivial prompt gets a 503 while `models.list()` still succeeds. That points to the model being unavailable or overloaded on the provider side, not to the request shape. It cannot be separated from a model-specific outage with three calls.
- Earlier timeouts (25 s engine, 60 s tool) and these quick 503s are both consistent with an overloaded model endpoint.

Recommendation (engine unchanged):
1. Change `LLM_FALLBACK_MODEL` in `backend/.env` to a different, stable listed Gemini model (for example a `gemini-2.5-flash` family model, if `models.list()` shows one) and re-run `python -m tools.validate_fallback`. This is the cheapest test of "model-specific outage".
2. If that model answers, rerun the JSON-mode call to confirm `response_format` works, then add `reasoning_effort` only if latency is still high.
3. Keep the fallback optional. It has not produced a completion in any task 48 or 49 attempt, so do not claim fallback answers in the README.

## Task 50 model sweep (`--model` override, in memory only)

`python -m tools.validate_fallback --model <id>` was run against candidates from the actual `models.list()` output (65 models). The override is not written to `.env`. Flash-tier ids listed include `gemini-2.5-flash`, `gemini-2.5-flash-lite`, `gemini-flash-latest`, `gemini-3-flash-preview`, `gemini-3.1-flash-lite`, `gemini-3.5-flash`, `gemini-3.6-flash`, `gemini-3.7-flash` and `gemini-3.8-flash`.

| Attempt | Candidate | Listed | Smoke call | Exit code |
|---|---|---|---|---|
| 6 | `gemini-2.5-flash` | yes | failed, `NotFoundError` (HTTP 404) | 1 |
| 7 | `gemini-flash-latest` | yes | failed, `APITimeoutError` | 1 |
| 8 | `gemini-2.5-flash-lite` | yes | failed, `NotFoundError` (HTTP 404) | 1 |

Result: no candidate passed. Three candidates were tried, so the sweep stopped. A model that is listed but returns 404 on chat is not usable for this key through the OpenAI-compatible endpoint (listing does not guarantee chat access). No model change is recommended, and the live provider comparison was not re-run with a different model. `gemini-3.8-flash` stays as configured; its chat calls still returned 503 or timed out. Live fallback answers remain unverified.
