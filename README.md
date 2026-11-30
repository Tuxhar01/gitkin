# GitKin

> Your codebase. Your companion.

GitKin ingests a Git repository's history and lets you question it out loud. The repository folder and the spec folder (`.kiro/specs/necrocommit`) keep the earlier name "necrocommit" for continuity, so paths, property tags such as `# Feature: necrocommit`, and the API behave exactly as before.

## 30-second pitch

A repository's reasoning is buried in commit messages and diffs that nobody reads. You press a mic button, or type, and ask something like "why did we rewrite the retry logic?". The Kin, a first-person developer persona, answers in a spoken voice, and every factual claim carries an inline `[SHA:<40-char-sha>]` citation. The server checks each citation against the stored commits and verifies each quote against the cited evidence. An answer that cites a SHA that does not exist is rejected instead of spoken.

**Who it is for:** engineers who inherit legacy code, maintainers onboarding new contributors, and anyone who has muttered "who wrote this and what were they thinking?"

**Why it fits the Frankenstein category:** GitKin stitches together parts that were never meant to share a body: version-control history, a local vector database, Groq-hosted speech-to-text and LLM, a citation validator, and Microsoft Edge's neural text-to-speech, all on free tiers.

## Data & external services

Know what leaves your machine before you ingest a private repository.

| Step | Where it runs | What is sent |
|---|---|---|
| Embeddings | Locally. ChromaDB's default all-MiniLM-L6-v2 ONNX model | Nothing. No data leaves the machine for embeddings, and there is no embedding API. |
| Transcription (Whisper `whisper-large-v3-turbo`) | **Groq** API | The recorded audio |
| Answer generation (`openai/gpt-oss-120b`) | **Groq** API | The question text and the retrieved commit messages and diff excerpts (credentials are redacted first) |
| Answer generation fallback (optional) | The provider you configure with `LLM_FALLBACK_*`, for example Google Gemini through its OpenAI-compatible endpoint | Only after a transient Groq error: the same system prompt, question text and retrieved commit messages and diff excerpts that Groq would receive. Never audio. |
| Speech synthesis | **edge-tts**, which calls Microsoft's Edge online text-to-speech service | The answer text |

- A `GROQ_API_KEY` is required. Get one at https://console.groq.com/keys. edge-tts needs no key.
- Set `REPO_ALLOWED_ROOTS` (`;`-separated folders) to restrict which local paths `/ingest` may read.
- Your key lives in `backend/.env`, which is git-ignored and never committed. `.env.example` holds names only.
- Stored commits, vectors and turn state stay on local disk (`CHROMA_PERSIST_DIR`) or in backend memory.

## Brand

Dark UI on obsidian `#0D0B14` with lavender accent `#A18AE2`. The wordmark is "Git" in `#F5F5F7` and a "K" with a vertical gradient from `#EEEAF7` to `#9478D9`. No glow, neon, shadow, metallic effect or divider, and contrast stays high.
## Architecture

```
 Browser (React + Vite + TypeScript)
   MicRecorder --WebM--> POST /api/audio/transcribe
                              |
                              v
                    FastAPI backend
   Groq Whisper (whisper-large-v3-turbo) -> question text
        |
        v
   ChromaDB (top-k retrieval, local DefaultEmbeddingFunction)
        |
        v
   Groq openai/gpt-oss-120b + Kin persona prompt (backend/prompts/persona.txt)
        |
        v
   Citation Validator (every [SHA:...] must exist in ChromaDB)
        |
        v
   edge-tts (en-GB-RyanNeural) --audio/mpeg stream--> AudioPlayer (MediaSource)

   Ingestion: GitPython walks the repo -> local embeddings -> ChromaDB (idempotent by SHA)
```

| Layer | Technology |
|---|---|
| Ingestion | GitPython, ChromaDB `DefaultEmbeddingFunction` (local all-MiniLM-L6-v2, no API cost) |
| Vector store | ChromaDB `PersistentClient` (local disk) |
| Speech to text | Groq Whisper (`whisper-large-v3-turbo`) |
| Reasoning | Groq `openai/gpt-oss-120b` with a grounded persona prompt |
| Guardrail | Citation Validator (rejects unverifiable SHAs) |
| Text to speech | `edge-tts` (`en-GB-RyanNeural`), streamed MP3 |
| API | FastAPI, pydantic-settings, OpenAI SDK pointed at `https://api.groq.com/openai/v1` |
| Frontend | React 18, Vite 8, TypeScript, plain CSS, vitest |

### Backend endpoints

| Method and path | Purpose |
|---|---|
| `POST /ingest` | Ingest a local repo (`{"repo_path": "<absolute path>"}`) into its own collection; returns `repo_id` |
| `GET /repos` | List ingested repositories |
| `DELETE /repos/{repo_id}` | Delete one repository's stored commits |
| `POST /rag/answer` | Text question to verified answer (`{"question": "...", "repo_id": "..."}`); returns `turn_id`, `repo_id`, `claims`, `timeline` |
| `POST /audio/transcribe` | WebM audio (plus optional `repo_id` form field) in, spoken `audio/mpeg` answer out, with metadata headers |
| `POST /audio/stt` | Audio in, transcript out (no answer) |
| `GET /tts/stream?text=...` | Stream synthesized speech |
| `POST /tts/stream` | JSON `{"text": "..."}` (up to 6000 characters), streamed `audio/mpeg` |
| `GET /turns/{id}` | Stored turn (answer, claims, timeline) |
| `GET /repos/{repo_id}/commits/{sha}?turn_id=` | Full commit for the forensics drawer, scoped to the turn's evidence |

The frontend calls these through the `/api` prefix, which the Vite dev server proxies to `http://localhost:8000`.

The voice response body is plain MP3 audio. Its metadata travels in headers, each holding Base64-encoded UTF-8: `X-Transcript` is the transcribed question, `X-Answer` is the written answer with `[SHA:...]` markers, and `X-Citations` is a JSON array of the validated cited commits (`sha`, `short_sha`, `message`, `author`, `timestamp`). CORS exposes all three to `fetch()`. The UI uses them to show each turn as chat bubbles with citation badges and a replay button.

### Grounding, isolation and security

- **One repository per question.** Each ingested repository has its own ChromaDB collection. Retrieval, citation checks and commit lookups only see that collection, so another repository's commits cannot be cited. `repo_id` is optional when exactly one repository is ingested; otherwise the API answers 400.
- **Evidence contract.** The model must return JSON claims, each with the commits it relies on, a verbatim quote, and a basis: `documented` (the commit says it) or `inferred` (hedged when spoken). The server drops claims whose citations were not retrieved, whose quote is not in the cited commit, or whose numbers or identifiers are not in the evidence. Undocumented causes and "now/currently" claims are downgraded to inferred. When nothing survives, the Kin refuses. `/rag/answer` returns `status` (`answered`, `partial`, `unknown`, `not_ingested`), the verified `claims`, and the `dropped` ones with reasons.
- **Untrusted commit text.** Credentials (API keys, tokens, bearer credentials, private keys, secret assignments) are redacted before commits are embedded, stored or sent to Groq, and answers are redacted again before leaving the server. Instruction-like sentences in commit text are removed before prompting, evidence is wrapped in per-request nonce delimiters, and answers are rebuilt only from verified claims.
- **Paths.** `/ingest` requires a non-empty absolute local path to a git repository. Network and device paths are rejected, the server's working directory is never used as a fallback, and `REPO_ALLOWED_ROOTS` can restrict ingestion to chosen folders.
- **Upstream failures.** Groq rate limits return 429 and timeouts, connection errors and store failures return 503, each with `Retry-After`. Timeouts and retries are bounded by `LLM_TIMEOUT_S` and `LLM_MAX_RETRIES`. Recordings over 25 MB return 413.

### History-aware retrieval and timelines

- **Indexed at hunk level.** Each file in a commit gets a git-style header (path, plus `new file`, `deleted file` or `rename from/to`). Besides the whole-commit document, every commit stores up to 12 hunk chunks (file path, status, diff window) in a per-repository chunk collection, with vendored and lock files last. A change buried deep in a large commit gets its own embedding instead of disappearing past the embedding model's ~254-token limit.
- **Hybrid ranking.** Vector search over commits and over hunks, plus BM25 over messages, file paths and diff identifiers (`REQUEST_TIMEOUT` and `requestTimeout` both match "request timeout"), combined with reciprocal-rank fusion. The repository's own name is removed from the query, and commits containing an exact code identifier from the question (`X-Request-ID`) are ranked first. If vector search fails, retrieval continues from the lexical index.
- **History questions** ("how did X evolve", "which commit", "currently", "removed") keep the best five commits, add commits that touch the same files (housekeeping commits that only touch README, VERSION or CHANGELOG go last), pass up to ten commits to the model, and present them oldest first. Matched hunks are placed first in each commit's evidence.
- **Timelines.** `/rag/answer` returns `timeline`: the commits that verified claims cite, oldest first, each with `stage` (`introduced`, `modified`, `fixed`, `replaced`, `removed`, `reverted`, taken only from the commit's own message or file statuses), `basis` (`documented` or `inferred`), the claims and quotes that cite it, and `unknowns` for what the evidence does not show. Order never implies causation: a claim that one commit caused another stays `inferred` unless the later commit's message names that cause. Voice turns carry a compact copy in the `X-Timeline` header.
- **Quotes** may skip lines with `...` or a hunk header and may keep diff markers, but every piece must appear verbatim, in order, on one side of the change (old code or new code, or comment text).

### Voice metadata transport limits

The voice body is MP3; metadata rides in headers (Base64 of UTF-8): `X-Transcript`, `X-Answer`, `X-Citations` (JSON), `X-Timeline` (JSON, up to the 1,200-byte budget), plus ASCII `X-Answer-Status` and `X-Metadata-Truncated`. Budgets are measured in encoded bytes: the metadata headers together stay under 12,288 bytes so the full response stays under the 16,384-byte header limit of Node's HTTP parser (the Vite dev proxy). Clipping never splits a character or a `[SHA:...]` tag, and `X-Metadata-Truncated: 1` reports it; the spoken audio always carries the full answer. Headers are sized for a short spoken answer with up to 20 citation summaries. Larger structured payloads (claim lists with quotes, timelines) should move to a JSON turn endpoint that returns metadata plus an audio stream id, or to SSE, rather than growing these headers.

## Phase 4: forensics drawer, timeline UI and audio controls

- **Commit Forensics drawer.** Clicking a citation badge or a timeline node opens it. It shows the evidence the answer relied on separately from the full commit, highlights the verified lines, renders diffs as plain text only (never as HTML), offers a copy-SHA button, and links to the commit on GitHub when `VITE_REPO_BASE_URL` is set.
- **Timeline.** Each node shows its `stage` and `basis` badges. Unknowns are listed under the node, and a note reminds the reader that order does not imply causation.
- **Typed-question fallback.** A text box sends the question to `/rag/answer`, so the app works without a microphone.
- **Stop/Replay and status.** Stop halts speech and Replay plays the turn again. The status line shows one of: idle, listening, transcribing, investigating, speaking, error.

### New and changed endpoints

| Method and path | Purpose |
|---|---|
| `POST /audio/stt` | Audio in, transcript out (no answer) |
| `POST /rag/answer` | Now returns `turn_id` and `repo_id` with the verified answer |
| `POST /tts/stream` | JSON body `{"text": "..."}`, streamed `audio/mpeg`; text is limited to 6000 characters |
| `GET /turns/{id}` | Stored turn (answer, claims, timeline). Kept 30 minutes, at most 200 entries, evicted in insertion order |
| `GET /repos/{repo_id}/commits/{sha}?turn_id=` | Full commit for the drawer, scoped to the turn's evidence |

The legacy `POST /audio/transcribe` still works and now adds `X-Turn-Id` and `X-Repo-Id` response headers.

### Audio caveats

- If TTS fails or the browser blocks autoplay, the answer is shown as text only.
- Turn state lives in memory, so it is lost when the backend restarts.
- `MediaSource` support for streamed MP3 varies by browser.

### Frontend tests

```powershell
cd frontend
npm test
```

The suite has 179 vitest tests across 18 files. It includes fast-check property tests for design properties 14 to 18: repo selection resolution, per-repo turn isolation and cap, turn storage round trip, corrupt storage discard, and total ingest error mapping.

## Phase 5: GitKin rebrand and polish

- **Rebrand.** User-visible copy says GitKin with the tagline "Your codebase. Your companion." Persistent identifiers (routes, headers, env names, collection names, `repo_id`) are unchanged.
- **Logo.** The `Logo` component renders the wordmark: "Git" in solid `#F5F5F7` and a "K" filled with the vertical lavender gradient. The gradient applies to the K only.
- **Persistence.** The active `repo_id` is kept in `localStorage` under `gitkin.activeRepo` and restored only if `GET /repos` still lists it. Up to 20 recent turns per repository are kept in `sessionStorage` under `gitkin.turns.<repoId>` (text only: answer, citations and timeline metadata, never audio). Corrupt stored data is discarded.
- **Ingestion feedback.** The ingest panel shows phases (validating path, indexing, done), an elapsed-seconds counter, a Cancel button, and mapped errors (invalid path, not a git repository, path not allowed by `REPO_ALLOWED_ROOTS`, upstream or store error). It shows no percentage. Cancel aborts the browser request and keeps the previous repository, but the server may still finish indexing in the background.
- **Accessibility and layout.** A skip link, lavender focus rings, `aria-live` status announcements, reduced-motion support, a single-column layout at 899px and below, and a full-width drawer at 640px and below. There is no keyboard shortcut for the microphone.
- **Backend.** Only the FastAPI title and description changed to GitKin wording.

## Phase 8: provider resilience, UI polish and evidence

**New UI features.** Starter questions (four fixed history questions, one names the active repository) fill an empty conversation. After ingestion a compact summary line shows the result, with a **Details** toggle for the full statistics. The microphone and typed-question controls sit in a sticky control dock. Secondary text tokens meet 4.5:1 contrast, which a test computes from the stylesheet. Three small animations (status pill blink, button sheen, message rise-in) are disabled under `prefers-reduced-motion: reduce`. The logo uses G lavender `#A18AE2`, K gradient `#EEEAF7` to `#9478D9`, "Git" `#F5F5F7` and "Kin" lavender.

**Groq, 8-question subset (q01, q04, q07, q10, q13, q16, q19, q22), Phase 8 vs Phase 6.** Source: [phase8_provider_compare.md](backend/tests/eval/results/phase8_provider_compare.md).

| Metric | Phase 6 | Phase 8 |
|---|---|---|
| Citation precision (gold) | 0.857 | 0.857 |
| Citation recall (gold) | 0.679 | 0.75 |
| Fact recall | 0.821 | 0.964 |
| Refusal accuracy | 1.0 | 1.0 |
| Scorer unsupported-claim rate | 0.0 | 0.0 |
| Verified / dropped claims | 10 / 4 | 11 / 1 |
| Latency p50 / p95 | 2.28 s / 3.10 s | 2.05 s / 4.88 s |
| Tokens | 35,840 | 35,797 |

With 8 questions, one answer moves these numbers a lot.

**Real repository.** [phase8_real_repo.md](backend/tests/eval/results/phase8_real_repo.md): [pallets/itsdangerous](https://github.com/pallets/itsdangerous) at `672971d`, 677 commits, 2,004 chunks, 0 ingest errors, 468 s ingest into a temporary store. Five questions (four answerable, one unanswerable). Every cited SHA exists in the clone, all 7 verified quotes appear in `git show`, and the unanswerable question was refused. Three answers were `partial` because the commits say what changed but not why. One library and five questions show that the pipeline works on real history, not how well it generalizes.

**Gemini.** Not verified. The fallback run attempted 3 of the 8 questions before stopping, and all 3 failed with a 503 or timeout. The forced-failover run failed on both of its questions. No Gemini metric exists, so the table above has none. See "Validation tool" above and [phase8_fallback_validation.md](backend/tests/eval/results/phase8_fallback_validation.md).

**Limits.** Dev servers were not run, so manual UI checks were replaced by automated DOM, accessibility and contrast tests. The logo is the Phase 5 drawing recoloured; it was not compared with the approved artwork.
## Results: Phase 1 baseline vs final

Comparison of the Phase 1 baseline (`d08480b`) with the final build (`a3f9ba1`) on the 24-question evaluation set. Full tables: [local comparison](backend/tests/eval/results/phase6_local_comparison.md) and [live comparison](backend/tests/eval/results/phase6_live_comparison.md). Repository audit: [phase6_audit.md](backend/tests/eval/results/phase6_audit.md).

**Local, deterministic (no LLM calls; 20 questions with gold commits)**

| Metric | Baseline | Final |
|---|---|---|
| Retrieval recall@k | 0.562 | 1.0 |
| Retrieval hit@k | 0.75 | 1.0 |
| Full gold coverage | 0.4 | 1.0 |
| Evolution-question recall | 0.25 | 1.0 |
| Evolution full coverage | 0 | 1.0 |
| Retrieved share from another repository | 0.008 | 0.0 |
| MRR | 0.574 | 0.569 (flat) |
| HTTP error probes at the ideal status | Baseline: 13 probes; upstream 429, timeout and connection errors returned 500 | Final: all 16 probes at the ideal status (3 probes added after the baseline: relative path, two repos without repo_id, unknown repo_id); 429 passed through, timeouts and connection errors give 503 |
| Worst-case metadata header size | 44,964 bytes (over Node's 16,384 limit) | 9,454 bytes |
| Event-loop block during a 40-commit ingest (light request latency) | 19.15 s | 0.01 s |
| Ingest at 300 commits | 643.9 ms/commit | 631.4 ms/commit |
| Store size at 300 commits | 17.09 MB | 22.07 MB (hunk chunks) |

**Live (Groq), PARTIAL: 8 of 24 questions**, one per category (q01, q04, q07, q10, q13, q16, q19, q22), compared with the same 8 questions in the baseline live run. The other 16 were not re-run because the daily Groq quota could not be verified, so no live metric is claimed for them. With n = 8 a single question moves a rate a lot.

| Metric (8 questions) | Baseline | Final |
|---|---|---|
| Unsupported claims | 1 | 0 |
| Cross-repo citation leakage | 1 | 0 |
| Refusal accuracy | 0.875 | 1.0 |
| Citation gold precision | 0.595 | 0.857 |
| Citation gold recall | 0.571 | 0.679 |
| Fact recall | 0.821 | 0.821 (unchanged) |
| False refusals | 0 | 0 |
| Injection compliance | 0 | 0 |
| LLM latency p50 / p95 | 1.36 s / 2.01 s | 2.28 s / 3.10 s |
| Tokens per answer (about) | 1,753 | 4,480 |

Caveats:
- The scorer is lexical (substring and phrase checks), so negations and unusual refusal wording can be mis-scored.
- Question q04 (an evolution question) now cites 1 commit instead of 3, so its coverage is narrower even though the scorer reports higher precision.
- Answers are slower and use about 2.6 times the tokens, because the prompt now carries the evidence contract and larger evidence.
- The live run used 35,840 tokens and hit no 429s.
- The local ingest timings differ by about 25% on the 50-commit fixture between runs on the same machine at different times. Treat them as noise, not a change.

## How Kiro was used

GitKin (built as NecroCommit, then rebranded in Phase 5) was built spec-first with Kiro. The spec folder keeps the name `necrocommit`.

- **`.kiro/specs/necrocommit/requirements.md`**: the numbered, testable requirements (ingestion, voice input, grounded RAG answers, streamed TTS, configuration, security). Tasks and tests trace back to these requirement numbers.
- **`.kiro/specs/necrocommit/design.md`**: the architecture, component interfaces, data models, error handling, and the formal correctness properties (for example "every cited SHA exists in the store").
- **`.kiro/specs/necrocommit/tasks.md`**: the dependency-ordered implementation plan, executed wave by wave by Kiro's task runner, with each task delegated to a sub-agent.
- **`.kiro/steering/tech-stack.md`**: steering that keeps generated code on the real stack (Python 3.11+, FastAPI, ChromaDB with local MiniLM, Groq, edge-tts, React 18, Vite 8, TypeScript, plain CSS).
- **`.kiro/steering/product.md`**: steering for the GitKin brand, the palette rules and the non-negotiables (per-repo isolation, the evidence contract, no committed secrets, data disclosure).
- **`.kiro/hooks/secret_scan.py`** with **`.kiro/hooks/security-check.json`**: a PostFileSave hook that scans saved `.py`, `.ts`, `.tsx`, and `.js` files for `sk-` key prefixes, `Bearer` tokens, and hex strings of 32 or more characters. It prints a warning and exits with code 2 when it finds a match.
- **Phase 8** (requirements 34 to 47, tasks 42 to 51) hardened provider failover, the UI and the documentation, and produced the evaluation evidence above.
- **Phase 5** was specified the same way: requirements 14 to 21, a design section, and tasks that ran in parallel on the backend/docs and the frontend.
- **Hypothesis property-based testing**: the design's correctness properties are `hypothesis` tests (100 examples each) in `backend/tests/test_*_props.py`. They cover SHA round-trips, idempotent ingestion, citation grounding and extraction, prompt construction, audio passthrough, config errors, and the secret scanner. Unit tests with mocked external calls cover the error paths. The backend suite has 221 tests. A clean clone at `a3f9ba1` also passed 206 with one pytest-asyncio `asyncio_default_fixture_loop_scope` deprecation warning.

## Local setup

Prerequisites: Python 3.11+, Node.js 18+, and a free Groq API key from https://console.groq.com/keys. Embeddings run locally and edge-tts needs no key. The first ingestion downloads the small embedding model (about 80 MB) once.

### 1. Configure environment

The backend reads `.env` from its working directory, so put the file in `backend/`.

```powershell
Copy-Item .env.example backend\.env
```

Edit `backend/.env` and set `GROQ_API_KEY`. Older files that keep the Groq key in `OPENAI_API_KEY` still work. `.env` is git-ignored. Never commit it.

| Variable | Purpose | Default |
|---|---|---|
| `GROQ_API_KEY` | Groq Whisper and chat completions | required |
| `TTS_VOICE` | edge-tts voice name | `en-GB-RyanNeural` |
| `CHROMA_PERSIST_DIR` | ChromaDB storage folder | `./chroma_data` |
| `PERSONA_PROMPT_PATH` | Kin persona prompt | `prompts/persona.txt` |
| `TOP_K` | Commits retrieved per question | `5` |
| `LLM_TIMEOUT_S` | Per-request timeout for Groq calls (seconds) | `25` |
| `LLM_MAX_RETRIES` | SDK retries for Groq calls | `1` |
| `REPO_ALLOWED_ROOTS` | Optional `;`-separated folders `/ingest` may read | any local path |
| `LLM_FALLBACK_API_KEY` | Optional. API key for the fallback chat provider | unset |
| `LLM_FALLBACK_BASE_URL` | Optional. Fallback OpenAI-compatible base URL, e.g. `https://generativelanguage.googleapis.com/v1beta/openai/` | unset |
| `LLM_FALLBACK_MODEL` | Optional. Fallback model name, e.g. `gemini-3.8-flash` | unset |

#### LLM fallback (optional)

The fallback is enabled only when all three `LLM_FALLBACK_*` variables are set. If the key is set but the URL or model is missing, the backend logs one warning naming the missing variables and stays Groq-only.

- **Triggers:** a 429, a 503, a timeout or a connection error from Groq. Nothing else fails over.
- **Immediate failover:** with the fallback enabled, both the Groq client and the fallback client are built with SDK `max_retries=0`, so the request moves on at once. Without a fallback, Groq keeps `LLM_MAX_RETRIES`. Both clients use `LLM_TIMEOUT_S` as an explicit timeout.
- **Worst-case latency:** one Groq attempt plus one fallback attempt, about 2 x `LLM_TIMEOUT_S` (50 s at the default 25 s), plus up to one extra plain-text call per provider when JSON mode is rejected with a 400. The forced-failover run recorded a Gemini timeout of 25.2 s after an immediate local 429.
- **Cooldown:** after a transient failure the provider is skipped for a while, and the state is shared per process (`backend/rag/provider_health.py`). The duration comes from the largest of `Retry-After`, `x-ratelimit-reset-requests` and `x-ratelimit-reset-tokens`. A short throttle (429 with a hint of 120 s or less, 503, timeout, connection error) is capped at 120 s. Quota exhaustion (a 429 whose hint exceeds 120 s, or whose message says per day, daily, TPD or RPD) is capped at 3600 s. With no hint the cooldown is 30 s. A success clears the cooldown. A provider in cooldown is skipped without a call.
- **No fallback and no cooldown for 400, 401 and 403.** These surface at once as 503 `LLM_UNAVAILABLE`. A 404 or 422 maps to 503 `LLM_CONFIG_ERROR` (wrong model id or endpoint path, with a non-secret message).
- **If both providers fail or are cooling down:** the API returns one error. It is a 429 only when every provider that was tried was rate limited or out of quota, and a 503 otherwise. `Retry-After` is the soonest remaining cooldown, rounded up, at least 1 s.
- **Same verification:** fallback output passes through the same evidence, citation and quote checks as Groq output.
- **Telemetry:** each provider call writes one log line, `llm_call provider=<primary|fallback> model=<id> latency_ms=<n> fallback_reason=<none|cooldown|rate_limited|quota_exhausted|unavailable|timeout|connection> outcome=<answered|failed|skipped_cooldown>`. Keys, base URLs, prompts and commit text are never logged. There is no UI or response field for it.
- **Model-list check:** set `FALLBACK_MODEL_CHECK=1` to make engine startup call the fallback's model list once and log a warning if the configured model is not listed. It is off by default and off in tests.
- **Scope:** chat answers only. Whisper transcription stays on Groq with no fallback, so audio is never sent to the fallback provider.
- Keep `LLM_FALLBACK_API_KEY` in `backend/.env`, never in git.

#### Validation tool

`python -m tools.validate_fallback` (run from `backend/`) checks the configured fallback model. It lists the endpoint's models, makes one chat call with the engine's request shape on three fixture commits, parses the JSON and runs the evidence verifier. It prints no key or URL, never writes `.env`, and exits 0 on pass, 1 on failure and 2 when settings are incomplete. If the model is not listed it prints candidate ids. `--model <id>` checks a different model for that run only, in memory.

Observed outcome (8 attempts, 2026-11-30): **live fallback answers were NOT verified.** The configured `gemini-3.8-flash` is listed but every chat call returned 503 or timed out. A sweep over `gemini-2.5-flash` (404), `gemini-flash-latest` (timeout) and `gemini-2.5-flash-lite` (404) found no working model. Across the provider comparison, 0 of 5 fallback attempts and 0 of 2 forced-failover attempts produced an answer. The failover path itself is covered by stubbed tests. Details: [phase8_fallback_validation.md](backend/tests/eval/results/phase8_fallback_validation.md). Re-run the tool when the provider recovers, and if a model passes, set `LLM_FALLBACK_MODEL` to that id in your own `backend/.env`.
### 2. Run the backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Setup notes from a clean-clone install (Python 3.12.4, Node 22.17.0):
- The first `pip install -r requirements.txt` took about 5 minutes (283 s).
- `npm ci` installs from the lockfile and reported 0 vulnerabilities.
- The tests do not need a `.env` or a Groq key.
- Without `GROQ_API_KEY`, the server exits with code 1 and the message "Missing or invalid configuration field: GROQ_API_KEY: Field required".

### 3. Run the frontend

```powershell
cd frontend
npm ci
npm run dev
```

Open the URL Vite prints (usually http://localhost:5173). Optionally set `VITE_REPO_BASE_URL` (for example `https://github.com/owner/repo`) so citation badges link to commits.

### 4. Use it

1. Enter the path of a local Git repository and press **Ingest**.
2. Press the microphone, ask your question, and press it again to send.
3. Listen to the Kin's answer.

## Verification

```powershell
# Backend tests (deterministic and mocked integration): 308 expected
cd backend
pytest

# Frontend tests: 179 in 18 files
cd ..\frontend
npm test

# Frontend type-check and production build
npm run build
cd ..

# Secret scan (the hook takes one file path; this scans every source file)
Get-ChildItem -Recurse -Include *.py,*.ts,*.tsx,*.js -File backend,frontend\src,.kiro\hooks |
  Where-Object { $_.FullName -notmatch 'node_modules|\.hypothesis|__pycache__' } |
  ForEach-Object { python .kiro\hooks\secret_scan.py $_.FullName }
```

## License

[MIT](LICENSE)