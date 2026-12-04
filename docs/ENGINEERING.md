# GitKin engineering notes

> The detailed engineering record behind the [README](../README.md): configuration reference, API, provider resilience, phase reports and evaluation evidence. It was the project README until the final release and is kept as written, apart from moved links and the corrections listed at the end.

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
| Answer generation chain (optional, `LLM_PROVIDERS`) | **Cloudflare Workers AI** (`@cf/openai/gpt-oss-120b`) and Groq `openai/gpt-oss-20b`, tried in order after the first provider is throttled | The same system prompt, question text and retrieved commit messages and diff excerpts that Groq receives. Never audio. See "Free provider chain (Phase 11)". |
| Answer generation fallback (optional) | The provider you configure with `LLM_FALLBACK_*`, for example Google Gemini through its OpenAI-compatible endpoint | Only after a transient Groq error: the same system prompt, question text and retrieved commit messages and diff excerpts that Groq would receive. Never audio. |
| Speech synthesis | **edge-tts**, which calls Microsoft's Edge online text-to-speech service | The answer text |

- A `GROQ_API_KEY` is required. Get one at https://console.groq.com/keys. edge-tts needs no key.
- Set `REPO_ALLOWED_ROOTS` (`;`-separated folders) to restrict which local paths `/ingest` may read.
- Your key lives in `backend/.env`, which is git-ignored and never committed. `.env.example` holds names only.
- Stored commits, vectors and turn state stay on local disk (`CHROMA_PERSIST_DIR`) or in backend memory.
- Conversation history is stored only in this browser's `localStorage` (`gitkin.history.v1`) and is never sent to a provider. It contains repository-derived text. See "Product experience (Phase 14)".

## Hosted demo (Render)

The local setup below stays the primary way to run GitKin, and it is the only way to question your own repositories. Phase 17 adds an optional, opt-in **demo mode** (`DEMO_MODE=1`) for a single hosted instance. With `DEMO_MODE` off, the app behaves as before.

- **Deployed:** https://gitkin-demo.onrender.com (Render Free, built from commit `002e48c`). It is protected by a password that is shared privately with the judges and is not in this repository. Marketing site: https://tuxhar01.github.io/gitkin/ (launches the hosted demo; deployed with commit `ca8f78c`).
- **Cold start:** the Free instance spins down after 15 minutes without traffic, so the first visit can take about a minute, and the app shows "Waking up the demo…" until it is ready.
- **Repository:** the preloaded pallets/itsdangerous at the pinned commit below. Visitors cannot ingest their own.

- **What it is.** One Render Free Docker service serves the UI and the API from one origin, behind one shared password, over one preloaded repository: [pallets/itsdangerous](https://github.com/pallets/itsdangerous) at the pinned commit `672971d66a2ef9f85151e53283113f33d642dabd` (BSD-3-Clause; the license text ships in the store). Visitors cannot ingest or delete repositories.
- **Security controls.** Signed, expiring session cookie (`HttpOnly`, `Secure`, `SameSite=Strict`); constant-time password check with a login throttle; `Origin` check on state-changing requests; the demo repository is the only `repo_id` that resolves; turns belong to the session that created them; request body and text caps; a fixed CSP; the service fails closed (503) when its configuration is invalid; no secret is baked into the image.
- **Limits.** Per session: questions 5/min and 30/day, speech-to-text 4/min and 20/day, text-to-speech 8/min and 60/day. Global per UTC day: 100 questions, 60 STT, 150 TTS. At most 2 questions and 2 audio jobs run at once. These are configurable, and the daily figures rest on estimates of the free provider allowances.
- **Counters reset.** All counters are in memory. A restart, redeploy or Free-tier spin-down resets them. The first visit after idle can take a minute or more (cold start).
- **Data.** The hosted demo sends the same data to providers as the local edition (see the table above). Conversation history stays in the visitor's browser.
- **Access.** The URL and password are never kept in this repository. See [DEPLOY_RENDER.md](../DEPLOY_RENDER.md) for the steps, environment names, the Gate D checklist and `tools/verify_hosted.py`.
- **What was verified.** All results are single runs on one machine and day, not guarantees.
  - *Automated, native (Gates A to C):* security checks, regression and a memory peak of 337 MB without a CPU cap, in [phase17_gates.md](../backend/tests/eval/results/phase17_gates.md).
  - *Automated, hosted, unauthenticated (Gate D):* 16 of 16 checks against the deployed service (healthz, status, 401 on protected routes, wrong-password 401, mismatched-Origin 403, security headers except HSTS, HTTPS redirect, no key material in the shipped bundle). No password or inference was used. See [phase17_gate_d.md](../backend/tests/eval/results/phase17_gate_d.md).
  - *Manual, hosted (reported by the maintainer, not re-run by a script):* login, auto-selection of the 677-commit repository, typed and voice questions with live inference and speech, a fallback-signer answer citing 4 commits with evidence inspected in Forensics, citations, timelines, Stop and Replay.
  - *Pending:* the authenticated `tools/verify_hosted.py` run, and the Render dashboard checks (memory peak against 512 MB, secret-free logs, restarts, measured cold start). HSTS is not sent by the app (optional hardening).

### Known limitations

- **Semantic grounding.** The evidence contract checks SHAs, verbatim quotes and numbers. It does not check that an answer fits the question's concept. In one hosted test, a question about hosting was answered by naming Azure Pipelines as the CI system, without separating CI from application hosting. The citations were real and the engine was not changed.
- Hosted demo: one fixed repository, in-memory limits that reset on restart, a cold start after idle, and a Free instance whose container memory is not yet measured.
- The Gemini fallback has never produced a live verified answer and stays off. All live results are single samples.

## Brand

Dark UI on obsidian `#0D0B14` with lavender accent `#A18AE2`. The wordmark is "Git" in `#F5F5F7` and a "K" with a vertical gradient from `#EEEAF7` to `#9478D9`. No glow, neon, shadow, metallic effect or divider, and contrast stays high.
## UI polish (Phase 13)

The workspace renders from one repository state (none, ingesting, connected), so the top-bar pill, the repository summary and the empty state always agree, and a reload restores a saved repository without showing onboarding. "Change repository" reveals the path form without deleting anything. The transcript scrolls on its own while the composer and Stop stay in view, the microphone is centered, and a connected repository with no turns shows four categorized starter cards (nothing is sent until you click one). Run `npm run test:ui` in `frontend/` for the Chromium checks (all `/api/*` calls mocked, no backend or LLM): screenshots (`SHOT_SET=after` writes `frontend/e2e/screenshots/after/`, git-ignored), interaction flows, responsive and keyboard checks, reduced motion and an axe scan. Before and after samples are in `docs/screenshots/`.

## Product experience (Phase 14)

Phase 14 changed `frontend/` only. The backend, the provider chain, `AudioPlayer`, the API and credentials are unchanged, and no new LLM, TTS or other inference call was added.

- **Repository-scoped history.** Each answered question is saved in a conversation for the active repository. Conversations live in this browser's `localStorage` under one key, `gitkin.history.v1`, grouped by `repo_id` (repositories that share a display name stay separate). The data contains repository-derived text (questions, answers, commit subjects and excerpts), is not synced across devices, never leaves the browser, and is never sent to inference. No credentials are stored. Limits: 30 conversations per repository and 50 turns per conversation, with the oldest dropped first. A quota or malformed-data failure does not break the app. Turns saved by earlier versions in per-session storage (`gitkin.turns.<repo_id>`) are migrated into one conversation the first time that repository loads.
- **History panel, New chat, rename, delete.** The "History" button opens a panel of saved conversations grouped by day, with a title filter. On desktop it slides over the transcript; below 900 px it is a modal drawer with a focus trap, and Escape closes it and returns focus to the History button. Arrow keys move between conversations. "New chat" starts an empty conversation (empty ones are not listed). Rename edits the title. Delete asks for confirmation and removes only the saved conversation from this browser. It never touches the repository, the ChromaDB index or the backend. Delete is announced to screen readers.
- **Saved answer marker and revision banner.** A turn restored from history is labelled "Saved answer" with its date, and restoring it makes no inference or speech request. If the repository was re-ingested or its commit count changed since the answer was saved, a "Repository has changed" notice says the saved answer may be out of date.
- **Voice replies toggle.** A switch in the voice card turns automatic spoken replies on or off (default on). The choice is stored under `gitkin.prefs.voiceReplies`. Turning it off stops playback and sends no `/tts/stream` request for new answers. Replay still works.
- **Copy answer.** "Copy" puts a plain-text version of the answer (text, cited commits with short SHAs, unknowns) on the clipboard and shows a "Copied" confirmation in a polite live region. It makes no network request.
- **Evidence summary.** Each answer shows a one-line summary such as "5 commits cited", derived from the answer's own cited commits.
- **Motion system.** Shared duration and easing tokens drive a one-time workspace entrance, a reveal for newly arrived turns only (restored turns do not animate), fading scroll edges and voice-state transitions. There are no exit animations. All of it is disabled under `prefers-reduced-motion`.
- **Voice waveform.** The listening and speaking bars are state-driven decoration. They do not read the microphone or the audio signal, so they are not audio-reactive.
- **Tests.** From `frontend/`: `npm test` (vitest, 372 tests in 37 files), `npm run build`, `npm run test:e2e` (6 Chromium audio scenarios) and `npm run test:ui` (110 Chromium checks: screenshots, history flows, motion, responsive sweep over 1920x1080, 1440x900, 1280x720, 768x1024 and 390x844, keyboard and focus, request counts and an axe scan). All `/api/*` calls are mocked, so the UI checks use no backend and no live inference. Screenshot sets are written under `frontend/e2e/screenshots/<SHOT_SET>/` (git-ignored); small before and after pairs are committed in `docs/screenshots/phase14/`.
- **Bundle.** The production JS went from 190.5 kB to 211.48 kB (+11.0%), inside the 15% target. Single measurement on one machine.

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
- The player streams through `MediaSource` with serialized buffer operations and falls back to complete-audio Blob playback when streaming is unsupported or stalls. An audio failure keeps the text answer, citations and Replay.
- Optional browser check: from `frontend/`, run `npm run test:e2e` (Playwright and Chromium, a devDependency, not part of `npm test`).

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

**Groq, 8-question subset (q01, q04, q07, q10, q13, q16, q19, q22), Phase 8 vs Phase 6.** Source: [phase8_provider_compare.md](../backend/tests/eval/results/phase8_provider_compare.md).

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

**Real repository.** [phase8_real_repo.md](../backend/tests/eval/results/phase8_real_repo.md): [pallets/itsdangerous](https://github.com/pallets/itsdangerous) at `672971d`, 677 commits, 2,004 chunks, 0 ingest errors, 468 s ingest into a temporary store. Five questions (four answerable, one unanswerable). Every cited SHA exists in the clone, all 7 verified quotes appear in `git show`, and the unanswerable question was refused. Three answers were `partial` because the commits say what changed but not why. One library and five questions show that the pipeline works on real history, not how well it generalizes.

**Gemini.** Not verified. The fallback run attempted 3 of the 8 questions before stopping, and all 3 failed with a 503 or timeout. The forced-failover run failed on both of its questions. No Gemini metric exists, so the table above has none. See "Validation tool" above and [phase8_fallback_validation.md](../backend/tests/eval/results/phase8_fallback_validation.md).

**Limits.** Dev servers were not run, so manual UI checks were replaced by automated DOM, accessibility and contrast tests. The logo is the Phase 5 drawing recoloured; it was not compared with the approved artwork.
## Phase 9: inference reliability and token efficiency

Evidence files are in `backend/tests/eval/results/` (`phase9_*`). Live runs used one machine, one day and Groq's free tier, so treat every figure as a sample, not a guarantee.

### Provider resilience (Phase 9)

Implemented in `backend/rag/provider_health.py` and `backend/rag/engine.py`:

- **Token window tracking.** The engine reads Groq's `x-ratelimit-*` headers on every response. It estimates the tokens available now with a linear refill: `min(limit, remaining + (limit - remaining) * elapsed / reset_total)`. If the limit is unknown it uses the last snapshot.
- **Call-first preflight.** The primary is called unless it is in a 429 cooldown, or the prompt estimate (characters / 4 x 1.05 plus the expected completion) exceeds the refilled remaining by more than a 15% margin. When the estimate is over the margin: use the fallback if it is healthy; otherwise wait once, at most 20 s, if the window resets that soon; otherwise call anyway. Without a healthy fallback the primary is never rejected on the estimate alone.
- **Fallback health requirement.** The fallback counts as ready only when it is not cooling down and has no unhinted failure streak.
- **Circuit breaker.** Consecutive 503, timeout, connection and unhinted 429 failures of one provider escalate the cooldown to 30, 60, 120, 240, then 600 s. A success resets it. A longer provider hint still wins.
- **Hinted 429s.** A 429 with a usable reset hint uses exactly that hint as the cooldown, whatever the streak. A hint of 0 becomes a 1 s floor, so the failure stays a 429 instead of turning into a 503.
- **Hint selection for a 429.** In order: `retry-after`; the reset header of the exhausted dimension (tokens or requests); a "try again in Xs" duration in the message; the smallest reset header. The maximum across buckets is never used. This fixes a defect where a per-minute token 429 inherited a 1,296 s request-bucket reset.
- **Quota exhaustion.** A 429 is `quota_exhausted` (capped at 3600 s) only when the message names a daily limit (TPD, RPD, "per day", "daily") or the selected hint exceeds 120 s. Short throttles are capped at 120 s, and the default with no hint is 30 s.
- **Final error.** If every provider tried was rate limited, the API returns 429, otherwise 503. `Retry-After` is the soonest remaining cooldown, rounded up, at least 1 s.
- **Telemetry.** Two sanitized log lines, never containing keys, URLs, prompts or commit text: `llm_call provider=... model=... latency_ms=... fallback_reason=... outcome=...` and `preflight decision=<call|wait|fallback|reject> reason=<...> fallback_streak=<n>`.

No route, response field, header or env var name changed.

### Token optimisation

Changes in `backend/rag/prompt_budget.py`, `backend/rag/engine.py` and `backend/rag/contract.py`:

- Deterministic evidence dedupe: a run of at least 2 content lines already shown for the same commit is shown once. Every chunk keeps its SHA and path, and quotes are verified against the full text.
- Compact metadata: the SHA appears only in the evidence marker, and the author email is not sent.
- One closing `END` marker with nonce fencing instead of one per commit.
- Tightened evidence-contract wording. All contract rules remain.
- Adaptive diff budget: a non-history question whose ranking has a clear lead (score spread of at least `SPREAD_SIMPLE_MIN` = 0.01), or that names an identifier, SHA or path, gets a shorter diff tail. History questions keep the full evidence.

Measured on 8 live questions ([phase9_before_after.md](../backend/tests/eval/results/phase9_before_after.md)):

| | Before (Phase 8) | Phase 9, effort unset | Phase 9, `LLM_REASONING_EFFORT=low` |
|---|---|---|---|
| Prompt tokens, 8 questions | 30,567 | 22,648 (-25.9%) | 22,648 (same prompt) |
| Total tokens, 8 questions | 35,797 | not metered | 24,733 (-30.9%) |
| Citation precision | 0.857 | 0.929 | 0.857 |
| Citation recall | 0.75 | 0.929 | 0.75 |
| Fact recall | 0.964 | 1.0 | 1.0 |

Per-question prompt reduction ran from -18.8% (q10) to -30.6% (q01). The prompt figures are deterministic. Completion tokens and quality vary between runs, and each config has one run on 8 questions (config "unset" was repeated on q04 and q10 only), so the quality differences are consistent with the change but do not prove it.

- **Recommendation:** leave `LLM_REASONING_EFFORT` unset for quality. Set `low` only when quota is tight, and accept a measured citation-recall risk: in its one run it lost the a09 claim on q04 and missed the gold commit on q19.
- **Leave `LLM_MAX_OUTPUT_TOKENS` unset.** The largest completion observed in Phase 9 was 2,087 tokens (reasoning included). A cap below that risks cutting off the JSON answer. The preflight uses the setting as the expected completion when it is set, and 1,200 when it is not ([phase9_quota_accounting.md](../backend/tests/eval/results/phase9_quota_accounting.md)).
- **Target not fully met.** The goal was a 35 to 50% cut on simple questions. Prompt tokens alone fell 18.8% to 30.6% on the questions measured. Only the combination with `low` reasoning reached -30.9% in total tokens, and that is still under 35%.

### Sustained sessions

Three 21-question plans (seed 20240601: typed, voice, multi-commit, insufficient-evidence, a burst of 5, and two forced primary 429s), with one persistent health tracker and no resets. Source: [phase9_sustained_compare.md](../backend/tests/eval/results/phase9_sustained_compare.md).

| | Before fixes | After task 60 (Groq + Gemini) | After task 62 (Groq only) |
|---|---|---|---|
| Questions run | 21 | 18 (stopped on 5 consecutive errors) | 18 (runner stop, see below) |
| HTTP 200 / errors | 13 / 8 | 12 / 6 | 15 / 3 |
| Success + correct refusal | 12/21 (0.571) | 10/18 (0.556) | 14/18 (0.778) |
| Gemini answers | 0 | 0 | none configured |

Defects found and fixed:
- **Task 60.** Healthy-Groq questions were routed to a failing Gemini (3 errors), and 3 burst questions were rejected on a stale token window. Fixed with the linear refill, the call-first 15% margin, the fallback health requirement and the circuit breaker.
- **Task 62.** An injected 429 with `Retry-After: 1` was escalated by the breaker into a 60 s cooldown. With Gemini in a 240 s cooldown, 4 answerable questions were refused locally in about 0.55 s while Groq was healthy. A hinted 429 now uses its hint.
- **Task 64.** A per-minute token 429 (limit 8000, used 3481, requested 6144, retry in 12.2 s) became a 1,296 s `quota_exhausted` cooldown, and the runner treated it as a daily limit and stopped. Hint selection and classification were fixed as described above. It was verified by offline tests, and later live by the injected 429 in "Release check".

Groq-only result (14 of 18): the 3 errors were the two forced-failover questions (q08, q18), each a clean 429 with `Retry-After: 1`, after which the next question succeeded (0.66 s to refuse, recovery 24.7 to 32.8 s after the first error, including the planned gap), and one real per-minute 429 on q20 that the SDK retry did not outlast (HTTP 429, `Retry-After: 13`). One answerable question (q22) was refused by the verifier in this run and in the first run. The fallback was never exercised successfully, so this is not a test of failover.

### Release check

One final Groq-only session (fallback disabled) on two fixture repos, run through the real app with a temporary store. Source: [release_check.md](../backend/tests/eval/results/release_check.md). It is one sample on one machine and day, not a guarantee.

- **Answers:** 9 of 9 genuine questions returned HTTP 200, including one voice question and one isolation check against a second repository. Two were correct refusals, the verifier dropped 1 claim, and there were 0 fabricated or cross-repo citations.
- **Injected 429 (task 64 fix, now verified live):** a tokens-per-minute 429 was classified `rate_limited` with a 12 s cooldown. An immediate follow-up got a local 429 with `Retry-After: 12` and made no provider call. The next question was answered 19.25 s after the injected response.
- **Tokens:** 32,690 Groq tokens in total (Whisper audio is billed separately).
- **SDK retries:** the Groq SDK silently retried real tokens-per-minute 429s on some questions. Each retry succeeded, so none reached the user. The retries were not counted for every question.
- **Limitation:** no frontend test asserts that earlier turns persist after a failed `/rag/answer`. Tests cover keeping the current answer and input after speech or audio failures.

### Test taxonomy and counts

| Suite | Count |
|---|---|
| Backend (`pytest` in `backend/`) | 455 passed at the Phase 9 checkpoint; 565 passed at Phase 11 (see "Free provider chain (Phase 11)"); 699 passed at Phase 17 release (698 before the `--unauthenticated-only` test) |
| Marketing site (`site/`) | 59 unit tests and 111 Playwright tests, build OK |
| Browser audio e2e (`frontend/`) | 6 passed |
| Frontend (`npm test`) | 372 passed in 37 files (Phase 17; 362 in 36 files at Phase 14; 179 in 18 files at Phase 11) |
| `npm run build` | passes (JS 211.48 kB, 66.88 kB gzip at Phase 14; 186.26 kB at Phase 11) |

Backend tests are deterministic and use stubbed provider clients (no network): property tests with Hypothesis (design properties 1 to 44), unit and integration tests, and the offline tests of the manual tools below. The frontend was not changed in Phase 9.

Manual tools and harnesses, never collected by pytest. These use the network or API quota:

| Command (from `backend/`) | Needs network | Purpose |
|---|---|---|
| `python -m tools.diagnose_gemini` | Yes, Gemini (15-call cap) | Ordered checks of the Gemini compat and native endpoints, with sanitized error classification |
| `python -m tools.validate_fallback` | Yes, fallback provider | One engine-shaped call through the evidence verifier |
| `python -m tests.eval.profile_tokens` | Offline by default; `--live-sample` calls Groq | Token breakdown of the real prompts |
| `python -m tests.eval.run_sustained_session` | Yes, Groq (and Gemini unless `--no-fallback`) | Sustained 21-question session with fault injection |
| `python -m tests.eval.report_phase9_before_after` | No | Merges saved live runs into `phase9_before_after.md` |

## Free provider chain (Phase 11)

Groq's free tier allows 8,000 tokens per minute for `openai/gpt-oss-120b`, so a second question inside a minute can be rate limited. Phase 11 puts independent free providers behind the same engine. When one is throttled, the next one answers. Retrieval, prompt, evidence contract and verifier are unchanged, and every provider's output goes through the same verifier. No billing and no paid credits are needed.

### Providers investigated

Source: [phase11_provider_validation.md](../backend/tests/eval/results/phase11_provider_validation.md). One live run on one machine and day.

| Provider id | Model | Verdict |
|---|---|---|
| `groq_120b` | `openai/gpt-oss-120b` (Groq) | Verified |
| `cf_120b` | `@cf/openai/gpt-oss-120b` (Cloudflare Workers AI) | Verified |
| `groq_20b` | `openai/gpt-oss-20b` (Groq, same key, separate per-model limits) | Verified in acceptance (it produced live verified answers), but invalid structured output was observed (judge session B2, question q06) and it returned a genuine 429 in acceptance scenario 4a. Last in the chain. |
| `samba_120b` | `gpt-oss-120b` (SambaNova) | Rejected: the endpoint lists the model but generation returns 402 (a payment method is required) |
| `openrouter_free` | none | Rejected: no free gpt-oss model is offered. The first validation run picked a zero-price-listed non-text model (a text+audio model), and the key's usage counter then showed 0.04. The picker now requires an id ending in `:free` and a text-only model, and `OPENROUTER_MODEL` must end in `:free` or the config refuses to load. |
| `gemini` | `LLM_FALLBACK_*` | Disabled. It has never produced a live verified answer (see "LLM fallback"). |

Sambanova and OpenRouter are never called by the chain. Their variable names exist only for the validation tool (`python -m tools.validate_providers`).

### Setup (free credentials only)

1. **Groq.** Create a free key at https://console.groq.com/keys and put it in `backend/.env` as `GROQ_API_KEY`. The same key serves `groq_120b`, `groq_20b` and Whisper.
2. **Cloudflare Workers AI.** In the Cloudflare dashboard (dash.cloudflare.com) open Workers AI, then **Use REST API**. Copy the Account ID into `CF_ACCOUNT_ID`, and create an API token with the Workers AI permission into `CF_API_TOKEN`. The free allocation is 10,000 neurons per day.
3. Enable the chain in `backend/.env` and restart uvicorn:

```
LLM_PROVIDERS=groq_120b,cf_120b,groq_20b
```

Unknown ids and providers without credentials are skipped with a warning. With `LLM_PROVIDERS` unset the app runs in legacy mode (Groq primary plus the optional `LLM_FALLBACK_*`), which has no per-minute failover.

| Variable | Purpose | Default |
|---|---|---|
| `LLM_PROVIDERS` | Ordered, comma-separated provider ids. Recommended: `groq_120b,cf_120b,groq_20b` | unset (legacy mode) |
| `CF_ACCOUNT_ID`, `CF_API_TOKEN` | Cloudflare Workers AI credentials | unset |
| `SAMBANOVA_API_KEY`, `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | Used only by the validation tool. Both providers were rejected | unset |
| `LLM_REQUEST_DEADLINE_S` | Total time one question may spend across all providers | `45` |
| `LLM_MAX_PROVIDER_ATTEMPTS` | Maximum provider calls per question | number of providers in the chain |
| `LLM_ANSWER_CACHE` | Set to `1` to turn the verified-answer cache on | off |
| `LLM_ANSWER_CACHE_MAX`, `LLM_ANSWER_CACHE_TTL_S` | Cache size and lifetime | `200` entries, `1800` s |

### Routing

- **Ordered and sequential.** Providers are tried one at a time in `LLM_PROVIDERS` order, inside the request deadline and the attempt cap. A provider is not started with less than 3 s of the deadline left.
- **Health per provider.** Cooldowns and failure streaks are kept per provider id. Groq token windows (from `x-ratelimit-*` headers) are scoped per model, so `groq_120b` and `groq_20b` do not share one window. Cloudflare is scoped to its account.
- **Cooldown skips.** A provider in cooldown, or whose token window cannot fit the request when a later provider is ready, is skipped without a call.
- **Invalid output fails over; a verifier refusal is final.** If a provider returns output that is not valid structured JSON, the engine records a short escalating cooldown (5, 15, then 45 s) and tries the next provider. If every provider answered but none produced valid output, the Kin refuses. Once a provider returns valid output, the verifier's result is final: if it drops every claim, the answer is a refusal and no other provider is asked.
- **Non-transient errors disable the provider.** In chain mode any status error other than 429 and 503 (for example 400, 401, 402, 403, 404 or 422) disables that provider for 600 s (3600 s for 401, 402 and 403) and the engine moves on. If every attempted provider failed that way, the API returns the legacy error mapping.
- **Cloudflare gets `max_tokens=4096`.** Without it, Workers AI cut completions at 256 tokens and the JSON contract was unparseable (both validation questions failed before the fix).
- **Final error.** If no provider can answer, the API returns one 429 or 503 with the soonest `Retry-After`. It never fabricates an answer.
- **Telemetry.** All lines are sanitized: no keys, base URLs, account ID, prompts or commit text. `llm_call` (one per provider call or skip), `llm_chain` (one per question: outcome, attempts, elapsed, provider trail), `llm_provider_disabled` (provider, status, code, cooldown) and `llm_cache` (hit or miss, repo id). httpx and httpcore request logging is set to WARNING at startup, because their INFO lines print the full request URL.

### Answer cache (optional, off by default)

`LLM_ANSWER_CACHE=1` turns on an in-memory, bounded LRU cache with a TTL. It is optional, and useful for repeated demo questions. The key is a hash of: `repo_id`, a revision (an ingest counter plus the collection's commit count), the normalized question, a hash of the retrieved SHAs, and a hash of the evidence contract and verifier version. It stores only `answered` or `partial` responses whose claims are all verified, never refusals, errors, fallback responses or unverified answers. Entries hold no audio, turn id or user identifier. Re-ingesting or deleting a repository drops its entries, and a restart clears everything. Evaluations run with the cache off.

### Data disclosure for the chain

When the chain is configured, Cloudflare Workers AI receives the same system prompt, question text and retrieved commit or diff excerpts that Groq receives (credentials redacted first). SambaNova and OpenRouter, if you ever configure them for the validation tool, would receive the same content. No provider other than Groq ever receives audio: Whisper transcription stays on Groq with no failover. Free limits differ per provider and can change.

### Phase 11 results

Evidence: [phase11_provider_validation.md](../backend/tests/eval/results/phase11_provider_validation.md), [phase11_chain_acceptance.md](../backend/tests/eval/results/phase11_chain_acceptance.md), [rerun of 4a](../backend/tests/eval/results/phase11_chain_acceptance_rerun_4a.md), [phase11_sustained_chain.md](../backend/tests/eval/results/phase11_sustained_chain.md), [phase11_judge_sessions.md](../backend/tests/eval/results/phase11_judge_sessions.md) and [phase11_judge_sessions_b2b3.md](../backend/tests/eval/results/phase11_judge_sessions_b2b3.md). These are single samples from one machine and one day. The harnesses drive `main.app` through `TestClient` on fixture repositories with a temporary Chroma store and the cache off.

- **Acceptance (forced failover, cooldown, recovery, invalid output, all-unavailable, isolation, voice):** 10 of 10 scenarios passed after one re-run of 4a. Scenario 4a first failed on a genuine `groq_20b` 429, not an injected one. Every provider produced live verified answers.
- **Sustained session:** 22 of 22 questions succeeded (18 verified answers and 4 correct refusals) with no pacing. `groq_120b` answered 9 and `cf_120b` 13, with 13 token-window skips of `groq_120b`. Latency p50 4.88 s, p95 23.4 s.
- **Judge-like sessions (fresh app each, B1, B2, B3):** 16 of 18 = 0.889. The 2 failures were both in B2: question q06 was a wrong refusal (`cf_120b` timed out after 35 s, then `groq_20b` returned invalid output), and question q02 returned HTTP 429 (`groq_120b` skipped on its token window, `cf_120b` in timeout cooldown, `groq_20b` rate limited). When `groq_120b` hit its daily limit in B3, the first request got one fast 429 (265 ms), failed over to `cf_120b` in the same request, and the following five questions skipped it at zero latency.
- **Cloudflare latency:** p50 about 9 s, p95 about 28 s (sustained session). `groq_120b` answers took 1.3 to 3.6 s.
- **Cloudflare neurons:** about 130 per answer (77 to 152 per question in the judge sessions), against an allowance of 10,000 per day. That is roughly 75 answers a day.

Limitations:
- Fresh-app sessions have no learned cooldowns, so they approximate a judge's first minutes, not a long-running server.
- Groq's free daily limit was reached during the live runs, so results depend on that day's quota and traffic.
- `groq_20b` was never the sole verified answerer in the sustained or B3 runs, and the all-three-exhausted case was only tested with injected failures.
- Cloudflare is slow (9 s typical, 35 s timeout). With 18 questions, one failure moves a rate by about 5.6 points.
- The Gemini fallback is off and has still never produced a live verified answer.

## Results: Phase 1 baseline vs final

Comparison of the Phase 1 baseline (`d08480b`) with the final build (`a3f9ba1`) on the 24-question evaluation set. Full tables: [local comparison](../backend/tests/eval/results/phase6_local_comparison.md) and [live comparison](../backend/tests/eval/results/phase6_live_comparison.md). Repository audit: [phase6_audit.md](../backend/tests/eval/results/phase6_audit.md).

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

Prerequisites: Python 3.11+, Node.js 20.19+ or 22.12+ (required by Vite 8), and a free Groq API key from https://console.groq.com/keys. Embeddings run locally and edge-tts needs no key. The first ingestion downloads the small embedding model (about 80 MB) once.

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
| `LLM_FALLBACK_MODEL` | Optional. Fallback model name, e.g. `gemini-3.8-flash`. Leave all three `LLM_FALLBACK_*` unset for release (see "LLM fallback") | unset |
| `LLM_MAX_OUTPUT_TOKENS` | Optional positive integer, sent on every provider call. Reasoning tokens count toward it. Also the completion size the preflight expects. Leave unset | unset |
| `LLM_REASONING_EFFORT` | Optional `low`, `medium` or `high`, sent to Groq only. Leave unset for quality; `low` trades citation recall for tokens (see "Token optimisation") | unset |
| `FALLBACK_MODEL_CHECK` | Optional. `1` logs a startup warning if the fallback model is not listed | unset |
| `LLM_PROVIDERS`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `LLM_REQUEST_DEADLINE_S`, `LLM_MAX_PROVIDER_ATTEMPTS`, `LLM_ANSWER_CACHE*` | Optional free provider chain and answer cache. See "Free provider chain (Phase 11)" | unset |

#### LLM fallback (optional)

**The Gemini fallback has never produced a live verified answer.** Across the Phase 8 and Phase 9 attempts, roughly 30 or more Gemini calls returned 503 UNAVAILABLE or timed out, and the provider's message said the model was under "high demand". Only two isolated minimal calls returned 200 (one OpenAI-compatible chat call and one native `generateContent` call, in `phase9_gemini_diagnosis.md`). The engine handles the failures safely: the circuit breaker stops repeated calls, no answer is fabricated, and the client gets a clean 429 or 503 with `Retry-After`. The failover path is covered by stubbed tests only.

**Release recommendation:** leave `LLM_FALLBACK_*` unset until `python -m tools.validate_fallback` passes. To investigate the provider, run `python -m tools.diagnose_gemini` from `backend/` (see "Phase 9" below).

The fallback is enabled only when all three `LLM_FALLBACK_*` variables are set. If the key is set but the URL or model is missing, the backend logs one warning naming the missing variables and stays Groq-only. No native Gemini adapter and no `LLM_FALLBACK_API_STYLE` setting exist: the diagnosis found the OpenAI-compatible path is the one that worked, so none was built ([phase9_fallback_validation.md](../backend/tests/eval/results/phase9_fallback_validation.md)).

- **Triggers:** a 429, a 503, a timeout or a connection error from Groq. Nothing else fails over.
- **Immediate failover:** with the fallback enabled, both the Groq client and the fallback client are built with SDK `max_retries=0`, so the request moves on at once. Without a fallback, Groq keeps `LLM_MAX_RETRIES`. Both clients use `LLM_TIMEOUT_S` as an explicit timeout.
- **Worst-case latency:** one Groq attempt plus one fallback attempt, about 2 x `LLM_TIMEOUT_S` (50 s at the default 25 s), plus up to one extra plain-text call per provider when JSON mode is rejected with a 400. The forced-failover run recorded a Gemini timeout of 25.2 s after an immediate local 429.
- **Cooldown:** after a transient failure the provider is skipped for a while, and the state is shared per process (`backend/rag/provider_health.py`). The exact rules are under "Provider resilience (Phase 9)" below. A success clears the cooldown and the failure streak. A provider in cooldown is skipped without a call.
- **No fallback and no cooldown for 400, 401 and 403.** These surface at once as 503 `LLM_UNAVAILABLE`. A 404 or 422 maps to 503 `LLM_CONFIG_ERROR` (wrong model id or endpoint path, with a non-secret message).
- **If both providers fail or are cooling down:** the API returns one error. It is a 429 only when every provider that was tried was rate limited or out of quota, and a 503 otherwise. `Retry-After` is the soonest remaining cooldown, rounded up, at least 1 s.
- **Same verification:** fallback output passes through the same evidence, citation and quote checks as Groq output.
- **Telemetry:** each provider call writes one log line, `llm_call provider=<primary|fallback> model=<id> latency_ms=<n> fallback_reason=<none|cooldown|rate_limited|quota_exhausted|unavailable|timeout|connection> outcome=<answered|failed|skipped_cooldown>`. Keys, base URLs, prompts and commit text are never logged. There is no UI or response field for it.
- **Model-list check:** set `FALLBACK_MODEL_CHECK=1` to make engine startup call the fallback's model list once and log a warning if the configured model is not listed. It is off by default and off in tests.
- **Scope:** chat answers only. Whisper transcription stays on Groq with no fallback, so audio is never sent to the fallback provider.
- Keep `LLM_FALLBACK_API_KEY` in `backend/.env`, never in git.

#### Validation tool

`python -m tools.validate_fallback` (run from `backend/`) checks the configured fallback model. It lists the endpoint's models, makes one chat call with the engine's request shape on three fixture commits, parses the JSON and runs the evidence verifier. It prints no key or URL, never writes `.env`, and exits 0 on pass, 1 on failure and 2 when settings are incomplete. If the model is not listed it prints candidate ids. `--model <id>` checks a different model for that run only, in memory.

Observed outcome in Phase 8 (8 attempts, 2026-11-30; Phase 9 attempts are summarised above): **live fallback answers were NOT verified.** The configured `gemini-3.8-flash` is listed but every chat call returned 503 or timed out. A sweep over `gemini-2.5-flash` (404), `gemini-flash-latest` (timeout) and `gemini-2.5-flash-lite` (404) found no working model. Across the provider comparison, 0 of 5 fallback attempts and 0 of 2 forced-failover attempts produced an answer. The failover path itself is covered by stubbed tests. Details: [phase8_fallback_validation.md](../backend/tests/eval/results/phase8_fallback_validation.md). Re-run the tool when the provider recovers, and if a model passes, set `LLM_FALLBACK_MODEL` to that id in your own `backend/.env`.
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
# Backend tests (deterministic and mocked integration): 699 passed at the Phase 17 release
cd backend
pytest

# Frontend tests: 372 in 37 files (Phase 17 release)
cd ..\frontend
npm test

# Frontend type-check and production build
npm run build
npm run test:e2e   # 6 Chromium audio scenarios
npm run test:ui    # 110 Chromium UI checks, mocked API
cd ..

# Secret scan (the hook takes one file path; this scans every source file)
Get-ChildItem -Recurse -Include *.py,*.ts,*.tsx,*.js -File backend,frontend\src,.kiro\hooks |
  Where-Object { $_.FullName -notmatch 'node_modules|\.hypothesis|__pycache__' } |
  ForEach-Object { python .kiro\hooks\secret_scan.py $_.FullName }
```

## Marketing site

`site/` is a separate static package: the GitKin marketing page, "The Living Memory of Code". It uses vanilla TypeScript, Vite, GSAP and three.js, shares no code with `frontend/` or `backend/`, and makes no backend or inference call.

```powershell
cd site
npm ci
npm run dev       # opens on http://localhost:4300
npm run build     # static dist/
npm test          # Vitest
```

"Launch GitKin" links go to `VITE_APP_URL` (default `http://localhost:5173`). Unless `VITE_APP_HOSTED=true`, the page says Launch opens a locally running GitKin that needs your own free provider keys. Phase 16 corrected the particle-stage lifecycle, Meet Kin readability, the evidence connector, anchor landing, the CTA and footer hierarchy (with a Data & Privacy section) and claim wording. Deploy `site/dist/` to GitHub Pages, Netlify or Vercel; see `site/README.md`. GSAP and three.js licence notes are in `site/LICENSES.md`.

Phase 16 before and after pairs are in `docs/screenshots/site/p16/`. Screenshots: [hero](screenshots/site/hero.jpg), [memory chapter](screenshots/site/ch02-memory.jpg), [evidence chapter](screenshots/site/ch04-evidence.jpg), [product showcase](screenshots/site/ch05-showcase.jpg), [features](screenshots/site/features.jpg), [mobile hero](screenshots/site/mobile-hero.jpg). Recordings stay local and git-ignored.

## License

[MIT](../LICENSE)

## Corrections made when this file moved (release README rewrite)

- Relative links were adjusted for the `docs/` location.
- The marketing-site deployment note was updated: the hosted-demo launch is deployed.
- The Node.js prerequisite was corrected from 18+ to 20.19+ or 22.12+ (Vite 8's `engines` field).
- The verification block's counts were updated to the Phase 17 release run (backend 699, frontend 372). Earlier phase counts elsewhere in this file are historical and labelled with their phase.
