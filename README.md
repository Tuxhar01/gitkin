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
| `POST /ingest` | Ingest a local repo (`{"repo_path": "..."}`) |
| `POST /rag/answer` | Text question to grounded answer |
| `POST /audio/transcribe` | WebM audio in, spoken `audio/mpeg` answer out, with `X-Transcript`, `X-Answer` and `X-Citations` headers |
| `GET /tts/stream?text=...` | Stream synthesized speech |

The frontend calls these through the `/api` prefix, which the Vite dev server proxies to `http://localhost:8000`.

The voice response body is plain MP3 audio. Its metadata travels in headers, each holding Base64-encoded UTF-8: `X-Transcript` is the transcribed question, `X-Answer` is the written answer with `[SHA:...]` markers, and `X-Citations` is a JSON array of the validated cited commits (`sha`, `short_sha`, `message`, `author`, `timestamp`). CORS exposes all three to `fetch()`. The UI uses them to show each turn as chat bubbles with citation badges and a replay button.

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