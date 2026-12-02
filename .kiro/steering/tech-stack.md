## GitKin Tech Stack

The product is GitKin (formerly NecroCommit). The repo and spec folders keep the name `necrocommit` for continuity.

- Backend: Python 3.11+, FastAPI, uvicorn, pydantic and pydantic-settings, python-dotenv, python-multipart, gitpython, chromadb, openai SDK (pointed at Groq), edge-tts
- Embeddings: ChromaDB DefaultEmbeddingFunction (local all-MiniLM-L6-v2 ONNX, 384 dims). No embedding API, and no data leaves the machine for embeddings.
- LLM: `openai/gpt-oss-120b` via Groq's OpenAI-compatible Chat Completions API (`https://api.groq.com/openai/v1`)
- LLM fallback (optional): any OpenAI-compatible chat endpoint (for example Google Gemini's OpenAI-compatible API), enabled only when `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL` are all set. Used only after a transient Groq error (429, 503, timeout, connection error). Chat only; STT stays on Groq.
- STT: `whisper-large-v3-turbo` via Groq's OpenAI-compatible audio API
- TTS: edge-tts (`edge_tts.Communicate`, default voice `en-GB-RyanNeural`, configurable via `TTS_VOICE`), streamed as `audio/mpeg`. edge-tts sends answer text to Microsoft's Edge online TTS service.
- Frontend: Vite 8, React 18, TypeScript, plain CSS (no UI framework)
- Frontend testing: vitest, Testing Library (react, dom, user-event), jsdom
- Backend testing: pytest, hypothesis, pytest-asyncio, httpx
- Vector store: ChromaDB PersistentClient (local disk, `CHROMA_PERSIST_DIR`)
- Secrets: python-dotenv and pydantic-settings; `GROQ_API_KEY` in `backend/.env`; `.env` is in `.gitignore`; `.env.example` holds names only
- Provider health: `backend/rag/provider_health.py` keeps a shared per-process cooldown per provider. Hints come from Retry-After and the Groq reset headers. Short throttles (429 with a hint up to 120 s, 503, timeout, connection) cap at 120 s, quota exhaustion at 3600 s, and the default is 30 s. 400, 401 and 403 never fall back or cool down. 404 and 422 map to `LLM_CONFIG_ERROR`. With a fallback, both clients use SDK `max_retries=0` and the worst case is about 2 x `LLM_TIMEOUT_S`.
- Telemetry: one sanitized `llm_call` log line per provider call (provider, model, latency_ms, fallback_reason, outcome). No keys, URLs, prompts or commit text. No UI or response field.
- Validation tool: `python -m tools.validate_fallback [--model <id>]` from `backend/`. It never writes `.env`. `FALLBACK_MODEL_CHECK=1` logs a startup warning when the fallback model is not listed. Live Gemini answers are unverified because `gemini-3.8-flash` returned 503 or timed out.
- `TTS_API_KEY` is unused by `config.py`. `GROQ_API_KEY` is canonical; `OPENAI_API_KEY` is only a legacy alias.
- Provider resilience (Phase 9): `provider_health.py` tracks Groq token windows from `x-ratelimit-*` headers with a linear refill. The engine runs a call-first preflight with a 15% margin and at most one wait of 20 s (only when the fallback is not ready). The fallback must be ready (no cooldown, no unhinted failure streak). The circuit breaker escalates 503, timeout, connection and unhinted 429 cooldowns to 30, 60, 120, 240 and 600 s. A hinted 429 uses exactly its hint, with a 1 s floor for a hint of 0. 429 hint order: retry-after, the exhausted dimension's reset header, the message duration, the smallest header. `quota_exhausted` only for daily-limit text or a selected hint over 120 s. Telemetry adds one `preflight decision` line.
- Token optimisation (Phase 9): `backend/rag/prompt_budget.py` (evidence dedupe, adaptive budget, `SPREAD_SIMPLE_MIN` 0.01), SHA only in the evidence marker, no author email, one nonce-fenced END marker. Measured prompt tokens -25.9% on 8 questions (30,567 to 22,648). Optional `LLM_MAX_OUTPUT_TOKENS` and `LLM_REASONING_EFFORT` (Groq only), both unset by default and recommended unset. `low` gave -30.9% total tokens but lower citation recall (0.929 to 0.75) in one run.
- Fallback status: no live verified Gemini answer exists (about 30 or more calls got 503 or timed out; two isolated minimal calls returned 200). No native adapter and no `LLM_FALLBACK_API_STYLE`. Release deployments should leave `LLM_FALLBACK_*` unset until `python -m tools.validate_fallback` passes. `python -m tools.diagnose_gemini` is the diagnosis tool.
- Manual live tools (never collected by pytest): `tools.diagnose_gemini`, `tests.eval.profile_tokens`, `tests.eval.run_sustained_session`, `tests.eval.report_phase9_before_after`.
- Test counts (Phase 9 final): backend 453 passed, frontend 179 in 18 files, build OK.
