# NecroCommit

> Summon the ghost of a codebase and ask it why things are the way they are.

## 30-second pitch

Every repository is haunted by the engineer who wrote it. Their reasoning is buried in commit messages and diffs that nobody reads. NecroCommit ingests a Git repository's history and lets you question it out loud. You press a mic button and ask something like "why did we rewrite the retry logic?". A brooding first-person ghost developer answers in a spoken voice, and every factual claim carries an inline `[SHA:<40-char-sha>]` citation. A Citation Validator checks each cited SHA against the database, and an answer that cites a SHA that does not exist is rejected instead of spoken.

**Who it is for:** engineers who inherit legacy code, maintainers onboarding new contributors, and anyone who has muttered "who wrote this and what were they thinking?"

**Why it fits the Frankenstein category:** NecroCommit stitches together parts that were never meant to share a body: a version-control history (the corpse), a local vector database, Groq-hosted speech-to-text and LLM, a citation validator, and Microsoft Edge's neural text-to-speech. The whole stack runs on free tiers. Together they raise a dead developer's reasoning back to life, one commit at a time.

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
   Groq openai/gpt-oss-120b + ghost persona prompt (backend/prompts/persona.txt)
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
| Frontend | React 18, Vite, TypeScript, plain CSS |

### Backend endpoints

| Method and path | Purpose |
|---|---|
| `POST /ingest` | Ingest a local repo (`{"repo_path": "<absolute path>"}`) into its own collection; returns `repo_id` |
| `GET /repos` | List ingested repositories |
| `DELETE /repos/{repo_id}` | Delete one repository's stored commits |
| `POST /rag/answer` | Text question to verified answer (`{"question": "...", "repo_id": "..."}`) |
| `POST /audio/transcribe` | WebM audio (plus optional `repo_id` form field) in, spoken `audio/mpeg` answer out, with metadata headers |
| `GET /tts/stream?text=...` | Stream synthesized speech |

The frontend calls these through the `/api` prefix, which the Vite dev server proxies to `http://localhost:8000`.

The voice response body is plain MP3 audio. Its metadata travels in headers, each holding Base64-encoded UTF-8: `X-Transcript` is the transcribed question, `X-Answer` is the written answer with `[SHA:...]` markers, and `X-Citations` is a JSON array of the validated cited commits (`sha`, `short_sha`, `message`, `author`, `timestamp`). CORS exposes all three to `fetch()`. The UI uses them to show each turn as chat bubbles with citation badges and a replay button.

### Grounding, isolation and security

- **One repository per question.** Each ingested repository has its own ChromaDB collection. Retrieval, citation checks and commit lookups only see that collection, so another repository's commits cannot be cited. `repo_id` is optional when exactly one repository is ingested; otherwise the API answers 400.
- **Evidence contract.** The model must return JSON claims, each with the commits it relies on, a verbatim quote, and a basis: `documented` (the commit says it) or `inferred` (hedged when spoken). The server drops claims whose citations were not retrieved, whose quote is not in the cited commit, or whose numbers or identifiers are not in the evidence. Undocumented causes and "now/currently" claims are downgraded to inferred. When nothing survives, the ghost refuses. `/rag/answer` returns `status` (`answered`, `partial`, `unknown`, `not_ingested`), the verified `claims`, and the `dropped` ones with reasons.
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

## How Kiro was used

NecroCommit was built spec-first with Kiro.

- **`.kiro/specs/necrocommit/requirements.md`**: the numbered, testable requirements (ingestion, voice input, grounded RAG answers, streamed TTS, configuration, security). Tasks and tests trace back to these requirement numbers.
- **`.kiro/specs/necrocommit/design.md`**: the architecture, component interfaces, data models, error handling, and the formal correctness properties (for example "every cited SHA exists in the store").
- **`.kiro/specs/necrocommit/tasks.md`**: the dependency-ordered implementation plan, executed wave by wave by Kiro's task runner, with each task delegated to a sub-agent.
- **`.kiro/steering/tech-stack.md`**: steering that keeps generated code on one stack (Python 3.11+, FastAPI, ChromaDB, Groq, edge-tts, React, Vite, TypeScript, plain CSS).
- **`.kiro/hooks/secret_scan.py`** with **`.kiro/hooks/security-check.json`**: a PostFileSave hook that scans saved `.py`, `.ts`, `.tsx`, and `.js` files for `sk-` keys, `Bearer` tokens, and long hex strings. It exits with code 2 when it finds a match, which blocks the save.
- **Hypothesis property-based testing**: the design's correctness properties are `hypothesis` tests (100 examples each) in `backend/tests/test_*_props.py`. They cover SHA round-trips, idempotent ingestion, citation grounding and extraction, prompt construction, audio passthrough, config errors, and the secret scanner. Unit tests with mocked external calls cover the error paths.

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
| `PERSONA_PROMPT_PATH` | Ghost persona prompt | `prompts/persona.txt` |
| `TOP_K` | Commits retrieved per question | `5` |
| `LLM_TIMEOUT_S` | Per-request timeout for Groq calls (seconds) | `25` |
| `LLM_MAX_RETRIES` | SDK retries for Groq calls | `1` |
| `REPO_ALLOWED_ROOTS` | Optional `;`-separated folders `/ingest` may read | any local path |

### 2. Run the backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### 3. Run the frontend

```powershell
cd frontend
npm install
npm run dev
```

Open the URL Vite prints (usually http://localhost:5173). Optionally set `VITE_REPO_BASE_URL` (for example `https://github.com/owner/repo`) so citation badges link to commits.

### 4. Use it

1. Enter the path of a local Git repository and press **Ingest**.
2. Press the microphone, ask your question, and press it again to send.
3. Listen to the ghost's answer.

## Verification

```powershell
# Backend tests (unit and property-based)
cd backend
pytest

# Frontend type-check and production build
cd frontend
npm run build

# Secret scan (the hook takes one file path; this scans every source file)
Get-ChildItem -Recurse -Include *.py,*.ts,*.tsx,*.js -File backend,frontend\src,.kiro\hooks |
  Where-Object { $_.FullName -notmatch 'node_modules|\.hypothesis|__pycache__' } |
  ForEach-Object { python .kiro\hooks\secret_scan.py $_.FullName }
```

## License

[MIT](LICENSE)