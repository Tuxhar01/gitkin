# Design Document

## Overview

NecroCommit is a voice-driven RAG application that lets a user speak a question into their browser and receive a synthesized audio response from a "ghost" persona derived from a real developer's Git commit history. The end-to-end flow is:

1. Browser records WebM audio → HTTP POST to FastAPI backend.
2. Backend transcribes audio via OpenAI Whisper API.
3. Transcribed text queries a ChromaDB vector store pre-populated with commit embeddings.
4. Retrieved commit records (SHA, message, diff) are injected into an LLM prompt alongside a ghost persona system message loaded from `prompts/persona.txt`.
5. The LLM response is validated for citation correctness — every `[SHA:<value>]` token must map to a real ingested SHA.
6. Validated text is forwarded to an external TTS API; audio bytes stream back to the browser as `audio/mpeg`.

The frontend is a Vite + React + TypeScript single-page app. The backend is a Python FastAPI service. Secrets are loaded exclusively from `.env` / OS environment variables; none appear in source code.

---

## Architecture

### High-Level Component Diagram

```mermaid
graph TD
    subgraph Browser["Browser (Vite + React + TS)"]
        MIC[Microphone Recorder]
        PLAYER[Audio Player]
        UI[Chat UI]
    end

    subgraph Backend["FastAPI Backend (Python)"]
        EP_AUDIO[POST /audio/transcribe]
        EP_INGEST[POST /ingest]
        EP_TTS[GET /tts/stream]
        TRANSCRIBER[Transcription Service]
        RAG[RAG Engine]
        VALIDATOR[Citation Validator]
        TTS_SVC[TTS Service]
        INGEST[Ingestion Pipeline]
        ENV[Env Loader]
    end

    subgraph Stores["Data Stores"]
        CHROMA[(ChromaDB\nVector Store)]
        GIT[Git Repository\non disk]
    end

    subgraph External["External APIs"]
        WHISPER[OpenAI Whisper]
        LLM_API[OpenAI Chat API]
        TTS_API[TTS API\ne.g. OpenAI TTS]
    end

    MIC -->|WebM bytes POST| EP_AUDIO
    EP_AUDIO --> TRANSCRIBER --> WHISPER
    TRANSCRIBER -->|plain text| RAG
    RAG -->|query top-k| CHROMA
    CHROMA -->|commit records| RAG
    RAG -->|persona + context + question| LLM_API
    LLM_API -->|response text| VALIDATOR
    VALIDATOR -->|validate SHAs| CHROMA
    VALIDATOR -->|validated text| TTS_SVC
    TTS_SVC --> TTS_API
    TTS_API -->|audio chunks| EP_TTS
    EP_TTS -->|chunked audio/mpeg| PLAYER

    EP_INGEST --> INGEST
    INGEST --> GIT
    INGEST -->|commit embeddings| CHROMA
    ENV -->|secrets at startup| Backend
```

### Request Flow Sequence

```mermaid
sequenceDiagram
    participant B as Browser
    participant FA as FastAPI
    participant WT as Whisper API
    participant DB as ChromaDB
    participant LM as LLM API
    participant TA as TTS API

    B->>FA: POST /audio/transcribe (WebM bytes)
    FA->>WT: forward raw WebM
    WT-->>FA: plain-text question
    FA->>DB: query(question_embedding, top_k=5)
    DB-->>FA: [CommitRecord × k]
    FA->>LM: system=persona, context=commits, user=question
    LM-->>FA: response text with [SHA:...] citations
    FA->>DB: validate each cited SHA exists
    alt all SHAs valid
        FA->>TA: POST text, stream=true
        TA-->>FA: audio/mpeg chunks
        FA-->>B: StreamingResponse audio/mpeg
    else invalid SHA detected
        FA-->>B: 422 + fallback message JSON
    end
```

### Deployment Layout

```
necrocommit/
├── backend/                  # FastAPI application
│   ├── main.py               # app factory, router registration, startup hooks
│   ├── config.py             # Env_Loader — pydantic-settings BaseSettings
│   ├── ingestion/
│   │   ├── pipeline.py       # Ingestion_Pipeline
│   │   └── models.py         # CommitRecord dataclass
│   ├── rag/
│   │   ├── engine.py         # RAG_Engine
│   │   └── citation.py       # Citation_Validator
│   ├── audio/
│   │   ├── receiver.py       # Audio_Receiver router
│   │   └── transcription.py  # Transcription_Service
│   ├── tts/
│   │   └── service.py        # TTS_Service
│   ├── prompts/
│   │   └── persona.txt       # Ghost persona system prompt
│   └── tests/
│       ├── test_ingestion_props.py   # Hypothesis PBTs
│       ├── test_citation_props.py
│       └── test_unit_*.py
├── frontend/                 # Vite + React + TypeScript
│   ├── src/
│   │   ├── App.tsx
│   │   ├── components/
│   │   │   ├── MicRecorder.tsx
│   │   │   ├── ChatBubble.tsx
│   │   │   └── AudioPlayer.tsx
│   │   ├── hooks/
│   │   │   └── useVoiceChat.ts
│   │   └── api/
│   │       └── client.ts
│   └── vite.config.ts
├── .gitignore                # includes .env
├── .env.example              # lists required vars, no values
└── .kiro/
    └── hooks/
        └── security-check.json
```

---

## Components and Interfaces

### Env_Loader (`backend/config.py`)

Uses `pydantic-settings` `BaseSettings` to validate all secrets at import time.

```python
class Settings(BaseSettings):
    openai_api_key: str          # OPENAI_API_KEY
    tts_api_key: str             # TTS_API_KEY
    chroma_persist_dir: str = "./chroma_data"
    persona_prompt_path: str = "prompts/persona.txt"
    top_k: int = 5

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")
```

If a required field is absent, `pydantic-settings` raises `ValidationError` during import, which `main.py` catches to log the missing variable name and exit with code 1 before any network socket is opened.

### Ingestion_Pipeline (`backend/ingestion/pipeline.py`)

Key functions:

```python
def ingest_repository(repo_path: str, collection: chromadb.Collection) -> IngestResult
def _extract_commits(repo: git.Repo) -> list[CommitRecord]
def _embed_and_upsert(records: list[CommitRecord], collection: chromadb.Collection) -> None
```

- Uses `gitpython` to walk all commits reachable from HEAD.
- Skips commits already present in ChromaDB by checking `collection.get(ids=[sha])` before embedding.
- Calls OpenAI embeddings API (or a local sentence-transformer) on `message + "\n" + diff`.
- Upserts with `collection.upsert()` so duplicate runs are idempotent.

### CommitRecord (`backend/ingestion/models.py`)

```python
@dataclass
class CommitRecord:
    sha: str           # full 40-char hex
    author_name: str
    author_email: str
    timestamp: str     # ISO-8601
    message: str
    diff: str          # unified diff; empty string if no changes
    file_paths: list[str]  # files touched
```

### RAG_Engine (`backend/rag/engine.py`)

```python
async def answer(question: str) -> RAGResponse
def _build_prompt(question: str, commits: list[CommitRecord], persona: str) -> list[dict]
def _load_persona() -> str   # reads prompts/persona.txt; raises if absent
```

`RAGResponse`:

```python
@dataclass
class RAGResponse:
    text: str
    cited_shas: list[str]
    fallback: bool
```

### Citation_Validator (`backend/rag/citation.py`)

```python
SHA_PATTERN = re.compile(r'\[SHA:([0-9a-f]{40})\]')

def extract_citations(text: str) -> list[str]
def validate_citations(shas: list[str], collection: chromadb.Collection) -> ValidationResult
```

`validate_citations` calls `collection.get(ids=shas)` and compares returned IDs against the input list. Any SHA absent from the result set triggers a `ValidationError`.

### Audio_Receiver (`backend/audio/receiver.py`)

```python
router = APIRouter(prefix="/audio")

@router.post("/transcribe")
async def transcribe_audio(file: UploadFile) -> TranscribeResponse
```

- Rejects empty or zero-byte uploads with HTTP 400 before forwarding.
- Passes raw bytes to `Transcription_Service`; on upstream error returns HTTP 502 with a sanitized message (no raw API error body exposed to client).

### Transcription_Service (`backend/audio/transcription.py`)

```python
async def transcribe(audio_bytes: bytes) -> str
```

- Wraps `openai.audio.transcriptions.create(model="whisper-1", file=("audio.webm", audio_bytes, "audio/webm"))`.
- Raises `TranscriptionUpstreamError` on API failure, which the router converts to HTTP 502.

### TTS_Service (`backend/tts/service.py`)

```python
async def stream_speech(text: str) -> AsyncIterator[bytes]
```

- Calls `openai.audio.speech.with_streaming_response.create(model="tts-1", voice="...", input=text, response_format="mp3")`.
- Yields 4 KB chunks; on error raises `TTSUpstreamError` before any bytes are yielded so the router can return HTTP 502 cleanly without sending partial audio.

The router wraps this in `fastapi.responses.StreamingResponse(stream_speech(text), media_type="audio/mpeg")`.

### Frontend Components

| Component | Responsibility |
|---|---|
| `MicRecorder.tsx` | Requests microphone permission, records with `MediaRecorder` API, produces a `Blob` of type `audio/webm`, POSTs it to `/audio/transcribe` |
| `AudioPlayer.tsx` | Accepts a `ReadableStream` from `/tts/stream`, feeds chunks to `AudioContext` via `MediaSource` for progressive playback |
| `ChatBubble.tsx` | Renders a turn (user question + ghost response text + inline SHA citation links) |
| `useVoiceChat.ts` | Custom hook orchestrating record → transcribe → fetch TTS stream → play |
| `client.ts` | Typed `fetch` wrappers with error normalization |

---

## Data Models

### ChromaDB Collection Schema

**Collection name:** `commits`

Each document in the collection maps one `CommitRecord`. ChromaDB stores four parallel arrays per document:

| ChromaDB field | Type | Content |
|---|---|---|
| `id` | `str` | Full 40-character commit SHA (used as the unique document ID and the citation anchor) |
| `document` | `str` | `"{message}\n{diff}"` — the text that was embedded |
| `embedding` | `list[float]` | 1 536-dim vector from `text-embedding-3-small` (or equivalent) |
| `metadata.author_name` | `str` | Commit author display name |
| `metadata.author_email` | `str` | Commit author email |
| `metadata.timestamp` | `str` | ISO-8601 commit timestamp |
| `metadata.message` | `str` | Commit message (duplicated for fast retrieval without re-parsing `document`) |
| `metadata.file_paths` | `str` | JSON-serialized `list[str]` of files touched (ChromaDB metadata values must be scalar; we serialize the list) |

**Design rationale:** Using the SHA as the document `id` makes idempotent upserts trivial (`collection.upsert()` replaces on matching id) and makes citation validation a single O(k) `collection.get(ids=[...])` call.

### API Request / Response Schemas

```python
# POST /audio/transcribe
# Request: multipart/form-data, field "file" = WebM bytes
class TranscribeResponse(BaseModel):
    question: str                # transcribed plain text

# POST /ingest
class IngestRequest(BaseModel):
    repo_path: str

class IngestResult(BaseModel):
    ingested: int                # new commits embedded
    skipped: int                 # already-present commits
    errors: list[str]            # per-commit error messages (non-fatal)

# POST /rag/answer  (internal; called by /audio/transcribe handler after transcription)
class RAGRequest(BaseModel):
    question: str

class RAGResponse(BaseModel):
    text: str
    cited_shas: list[str]
    fallback: bool

# GET /tts/stream?text=<url-encoded>
# Response: StreamingResponse, Content-Type: audio/mpeg
```

### Persona Prompt Contract (`prompts/persona.txt`)

The file must contain (at minimum) the following directives — the exact wording is editable without code changes:

```
You are the ghost of [DEVELOPER_NAME], speaking from the commit history of [REPO].
You have access to the following commit records extracted from the repository...

Rules:
1. Ground every factual claim about code or history in the provided commit context.
2. After every factual claim, include an inline citation of the form [SHA:<40-char-sha>].
3. Never invent a SHA. Only cite SHAs present in the context provided.
4. Speak in first person as the departed developer.
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Citation grounding

*For any* set of `CommitRecord` objects ingested into an isolated ChromaDB instance and any synthetic question, every `[SHA:<value>]` token present in the LLM response text must correspond to a SHA that exists as a document ID in that ChromaDB instance.

**Validates: Requirements 3.4, 3.5, 6.1**

### Property 2: Ingestion SHA round-trip

*For any* `CommitRecord` with a 40-character SHA field, after the record is ingested into ChromaDB the document ID stored in ChromaDB must equal the SHA field of the original `CommitRecord` exactly (character-for-character).

**Validates: Requirements 1.6, 6.2**

### Property 3: Idempotent ingestion

*For any* `CommitRecord`, ingesting it once and then ingesting it a second time must leave the total document count in the ChromaDB collection unchanged.

**Validates: Requirements 1.5, 6.3**

### Property 4: Empty-diff commits are retained

*For any* commit whose diff is an empty string, the `Ingestion_Pipeline` must still produce a `CommitRecord` and that record must appear in ChromaDB after ingestion (i.e., the document count is not lower than if the commit had a non-empty diff).

**Validates: Requirements 1.2**

### Property 5: Citation extraction completeness

*For any* string containing one or more `[SHA:<40-char-hex>]` tokens interspersed with arbitrary noise text, `extract_citations` must return a list whose length equals the number of such tokens in the string, with every element present as a literal substring of the original string.

**Validates: Requirements 3.4**

### Property 6: Audio byte passthrough integrity

*For any* sequence of bytes submitted as a WebM upload, the byte sequence received by `Transcription_Service` must be identical (byte-for-byte) to the sequence sent by the client — `Audio_Receiver` must not alter, truncate, or pad the payload.

**Validates: Requirements 2.2**

### Property 7: Malformed audio payload rejection

*For any* upload payload that is either zero bytes or does not begin with a valid WebM header, `Audio_Receiver` must return HTTP 400 with a non-empty plain-language error message in the response body.

**Validates: Requirements 2.4**

### Property 8: Prompt includes all retrieved commit fields

*For any* list of `CommitRecord` objects passed to `_build_prompt`, the resulting prompt string must contain the SHA, commit message, and diff text of every record in the list.

**Validates: Requirements 3.2**

### Property 9: Persona prompt is always the first system message

*For any* user question submitted to `RAG_Engine.answer`, the first message in the list sent to the LLM API must have `role == "system"` and its `content` must equal the string loaded from `prompts/persona.txt`.

**Validates: Requirements 5.4**

### Property 10: Missing env var error names the missing field

*For any* required `Settings` field left unset in the environment, the `ValidationError` raised at startup must contain the name of that field in its string representation.

**Validates: Requirements 7.2**

### Property 11: Secret scanner flags known API key patterns

*For any* source file whose text contains a substring matching a known API key pattern (`sk-` prefix, `Bearer ` followed by a token, or a hex string of 32 or more characters), the `secret_scan` script must exit with a non-zero code and emit a warning message that includes the matched line.

**Validates: Requirements 7.5**

---

## Error Handling

### Startup Errors

| Condition | Behavior |
|---|---|
| Missing required env var | `pydantic-settings` raises `ValidationError`; `main.py` logs the field name and calls `sys.exit(1)` before binding any port |
| `prompts/persona.txt` absent | `_load_persona()` raises `PersonaFileNotFoundError`; `main.py` logs the path and calls `sys.exit(1)` |
| ChromaDB directory unwritable | `chromadb.PersistentClient` raises on startup; propagated as fatal error |

### Runtime Errors

| Condition | HTTP Status | Response Body |
|---|---|---|
| Empty or zero-byte WebM upload | 400 | `{"detail": "Audio payload is empty"}` |
| Whisper API failure | 502 | `{"detail": "Transcription service unavailable"}` (raw upstream error logged server-side only) |
| ChromaDB not yet populated at query time | 200 | `RAGResponse(fallback=True, text="The repository has not yet been ingested...")` |
| LLM response contains ungrounded SHA | 422 | `{"detail": "Response contained unverifiable citations; no answer produced"}` |
| TTS API failure | 502 | `{"detail": "Speech synthesis service unavailable"}` |
| TTS API times out mid-stream | Stream aborted cleanly | Client receives a truncated but closed stream; no partial audio played |

### Error Propagation Rules

- Raw third-party API error messages are **never** forwarded to the browser. They are logged at `ERROR` level with a request-scoped trace ID.
- 4xx responses indicate client-correctable conditions; 5xx indicate upstream or server faults.
- The citation validation failure returns 422 (Unprocessable Entity) rather than 500 because it reflects a known, handled condition — not an unexpected crash.

---

## Testing Strategy

### Dual Testing Approach

Unit tests cover specific examples and integration points. Property-based tests (using [Hypothesis](https://hypothesis.readthedocs.io/)) verify universal properties across randomly generated inputs. The two are complementary: unit tests catch concrete bugs at known boundaries; property tests find edge cases across the full input space.

### Property-Based Testing Library

**Library:** `hypothesis` (Python), configured with `settings(max_examples=100)` minimum per property test. Each test references its design property via a comment tag:

```
# Feature: necrocommit, Property <N>: <property_text>
```

### Property Test Implementations

#### Property 1 — Citation grounding (`tests/test_citation_props.py`)

```python
# Feature: necrocommit, Property 1: citation grounding
@given(commit_records=st.lists(commit_record_strategy(), min_size=1, max_size=20),
       question=st.text(min_size=1, max_size=200))
@settings(max_examples=100)
def test_all_citations_are_grounded(commit_records, question, isolated_chroma):
    # Ingest records into isolated in-memory ChromaDB
    # Invoke RAG engine with mocked LLM that injects real SHAs from the ingested set
    # Assert: every [SHA:...] in response exists in ChromaDB
```

The LLM call is mocked to return a response containing a random subset of the ingested SHAs, so the test focuses on the validator logic rather than the LLM.

#### Property 2 — Ingestion SHA round-trip (`tests/test_ingestion_props.py`)

```python
# Feature: necrocommit, Property 2: ingestion SHA round-trip
@given(record=commit_record_strategy())
@settings(max_examples=100)
def test_ingested_sha_matches_original(record, isolated_chroma):
    ingest_records([record], isolated_chroma)
    result = isolated_chroma.get(ids=[record.sha])
    assert result["ids"] == [record.sha]
```

#### Property 3 — Idempotent ingestion (`tests/test_ingestion_props.py`)

```python
# Feature: necrocommit, Property 3: idempotent ingestion
@given(record=commit_record_strategy())
@settings(max_examples=100)
def test_reingest_does_not_grow_collection(record, isolated_chroma):
    ingest_records([record], isolated_chroma)
    count_before = isolated_chroma.count()
    ingest_records([record], isolated_chroma)
    assert isolated_chroma.count() == count_before
```

#### Property 4 — Empty-diff commits retained (`tests/test_ingestion_props.py`)

```python
# Feature: necrocommit, Property 4: empty-diff commits are retained
@given(record=commit_record_strategy(diff=st.just("")))
@settings(max_examples=100)
def test_empty_diff_commit_is_stored(record, isolated_chroma):
    ingest_records([record], isolated_chroma)
    result = isolated_chroma.get(ids=[record.sha])
    assert len(result["ids"]) == 1
```

#### Property 5 — Citation extraction completeness (`tests/test_citation_props.py`)

```python
# Feature: necrocommit, Property 5: citation extraction completeness
@given(shas=st.lists(sha_strategy(), min_size=0, max_size=10),
       noise=st.text())
@settings(max_examples=100)
def test_extract_citations_finds_all_tokens(shas, noise):
    text = noise + "".join(f"[SHA:{sha}]" for sha in shas) + noise
    extracted = extract_citations(text)
    assert len(extracted) == len(shas)
    for sha in shas:
        assert sha in extracted
```

#### Property 6 — Audio byte passthrough integrity (`tests/test_audio_props.py`)

```python
# Feature: necrocommit, Property 6: audio byte passthrough integrity
@given(payload=st.binary(min_size=1, max_size=4096))
@settings(max_examples=100)
def test_audio_receiver_does_not_alter_bytes(payload, test_client, mock_transcription):
    mock_transcription.capture = []
    test_client.post("/audio/transcribe", files={"file": ("a.webm", payload, "audio/webm")})
    assert mock_transcription.capture[0] == payload
```

#### Property 7 — Malformed audio payload rejection (`tests/test_audio_props.py`)

```python
# Feature: necrocommit, Property 7: malformed audio payload rejection
@given(payload=st.one_of(st.just(b""), st.binary(min_size=1, max_size=512)))
@settings(max_examples=100)
def test_non_webm_or_empty_returns_400(payload, test_client):
    assume(not payload.startswith(b"\x1a\x45\xdf\xa3"))  # exclude valid WebM magic bytes
    response = test_client.post("/audio/transcribe",
                                files={"file": ("a.webm", payload, "audio/webm")})
    assert response.status_code == 400
    assert len(response.json()["detail"]) > 0
```

#### Property 8 — Prompt includes all retrieved commit fields (`tests/test_rag_props.py`)

```python
# Feature: necrocommit, Property 8: prompt includes all retrieved commit fields
@given(records=st.lists(commit_record_strategy(), min_size=1, max_size=10))
@settings(max_examples=100)
def test_build_prompt_contains_all_commit_fields(records):
    prompt = _build_prompt("any question", records, persona="ghost")
    prompt_text = " ".join(m["content"] for m in prompt)
    for rec in records:
        assert rec.sha in prompt_text
        assert rec.message in prompt_text
        assert rec.diff in prompt_text or rec.diff == ""
```

#### Property 9 — Persona is always first system message (`tests/test_rag_props.py`)

```python
# Feature: necrocommit, Property 9: persona prompt is always the first system message
@given(question=st.text(min_size=1, max_size=500))
@settings(max_examples=100)
def test_persona_is_first_system_message(question, persona_text):
    messages = _build_prompt(question, records=[], persona=persona_text)
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == persona_text
```

#### Property 10 — Missing env var error names the missing field (`tests/test_config_props.py`)

```python
# Feature: necrocommit, Property 10: missing env var error names the missing field
@given(field=st.sampled_from(["openai_api_key", "tts_api_key"]))
@settings(max_examples=100)
def test_missing_env_var_error_mentions_field_name(field, monkeypatch):
    monkeypatch.delenv(field.upper(), raising=False)
    with pytest.raises(ValidationError) as exc_info:
        Settings()
    assert field in str(exc_info.value).lower()
```

#### Property 11 — Secret scanner flags API key patterns (`tests/test_security_props.py`)

```python
# Feature: necrocommit, Property 11: secret scanner flags known API key patterns
@given(secret=st.one_of(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=32, max_size=64)
        .map(lambda s: f"sk-{s}"),
    st.text(alphabet="0123456789abcdef", min_size=32, max_size=64)
))
@settings(max_examples=100)
def test_scanner_flags_secret_patterns(secret, tmp_path):
    src = tmp_path / "test.py"
    src.write_text(f'API_KEY = "{secret}"\n')
    result = subprocess.run(["python", ".kiro/hooks/secret_scan.py", str(src)])
    assert result.returncode != 0
```

### Unit Tests

- `test_unit_ingestion.py`: empty diff → record created; invalid repo path → descriptive error; known SHA skipped.
- `test_unit_audio.py`: zero-byte upload → HTTP 400; Whisper error → HTTP 502 with sanitized body.
- `test_unit_rag.py`: missing `persona.txt` → startup failure; empty ChromaDB → fallback response without calling LLM.
- `test_unit_tts.py`: TTS error → HTTP 502; `Content-Type` header is `audio/mpeg`.
- `test_unit_config.py`: missing env var → `ValidationError` with field name.

### Test Configuration

All tests run from the `backend/` directory:

```bash
cd backend && pytest
```

A `.env` file (not committed) provides real API keys for integration tests. Pure-logic tests mock all external calls and require no live credentials. Hypothesis shrinks failing examples automatically; the shrunk counterexample is printed to stderr by Hypothesis's default reporter.

### Security Hook Integration

`.kiro/hooks/security-check.json` runs a pre-save scan on every Python and TypeScript source file. It uses a shell command that greps for patterns matching `sk-`, `Bearer `, and hex strings of 32 or more characters:

```json
{
  "version": "v1",
  "hooks": [{
    "name": "Secret Leak Scanner",
    "trigger": "PostFileSave",
    "matcher": "\\.(py|ts|tsx|js)$",
    "action": {
      "type": "command",
      "command": "python .kiro/hooks/secret_scan.py \"$KIRO_FILE_PATH\""
    }
  }]
}
```

The scanner script exits with code 2 (blocking) if a potential secret pattern is found, printing a warning message identifying the file and line number.

### Steering File

`.kiro/steering/tech-stack.md` documents the canonical technology choices so all future sessions start with consistent context:

```markdown
---

## Phase 4: Commit Forensics, Timeline UI, and Playback Control

### Overview (Phase 4)

Phase 4 extends the already-implemented, uncommitted working tree (173 passing backend tests, no tests yet for the new modules) with a frontend commit-forensics experience and a hardened voice state machine. The backend additions — `rag/turns.py`, `rag/forensics.py`, the new `/audio/stt` and `/tts/stream` endpoints, and the `/repos/{repo_id}/commits/{sha}` detail endpoint — are code-complete; Phase 4's job is to add test coverage for them and to build the frontend surface that consumes them: a Commit Drawer, a compact Timeline, a typed-question fallback, and explicit Stop/Replay controls with race-safe state management.

### Architecture (Phase 4)

```mermaid
sequenceDiagram
    participant B as Browser (useVoiceChat)
    participant STT as POST /audio/stt
    participant RAG as POST /rag/answer
    participant TTS as POST /tts/stream
    participant TS as Turn_Store
    participant FS as Forensics_Service

    B->>STT: audio blob (AbortController #1)
    STT-->>B: transcript
    B->>RAG: question, repo_id (AbortController #1, same generation)
    RAG->>TS: store turn_record(turn_id, evidence)
    RAG-->>B: RAGResponse (turn_id, repo_id, timeline, claims)
    B->>TTS: text (AbortController #1)
    TTS-->>B: audio/mpeg stream
    B->>B: play() if generation still current

    Note over B: User clicks a CitationBadge
    B->>TS: GET /turns/{turn_id} (via commit endpoint)
    B->>FS: GET /repos/{repo_id}/commits/{sha}?turn_id=
    FS-->>B: commit detail + evidence block (+ highlights if same repo)
    B->>B: open Commit_Drawer (focus trap, role=dialog)
```

### Components and Interfaces (Phase 4)

#### Commit_Drawer (`frontend/src/components/CommitDrawer.tsx`)

- Props: `{ repoId: string; sha: string; turnId?: string; onClose: () => void; triggerRef: RefObject<HTMLElement> }`.
- Renders as `role="dialog"` with `aria-modal="true"`; moves focus to the panel's close button on open and restores focus to `triggerRef.current` on close.
- Implements a focus trap (Tab/Shift+Tab cycle within the panel) and an Escape key handler, both using native DOM `keydown` listeners scoped to the panel.
- Fetches commit detail via `client.getCommit(repoId, sha, turnId)`; renders two sections: "Evidence used in this answer" (cited SHAs, retrieved SHAs, claims, excerpt) sourced from the response's `evidence` block, and "Full commit context" (author, timestamp, message, file paths, diff hunks).
- Diff hunks are rendered inside a `<pre>`/text node using the literal string content returned by the backend; no `dangerouslySetInnerHTML` and no markdown/HTML interpretation is used anywhere in the component.
- Highlighted lines (when present in the response) are rendered by wrapping only the matching line spans in a `<mark>`; lines absent from the highlight set are rendered as plain text.
- `CitationBadge` is extended with an `onActivate` callback that opens the drawer; its existing `aria-label` attribute and click-to-copy behavior are unchanged.

#### Timeline (`frontend/src/components/Timeline.tsx`)

- Props: `{ timeline: TimelineEntry[]; unknowns: string[]; orderNote?: string; onNodeClick: (sha: string) => void }`.
- Renders commits in the order received (already chronological from `rag/timeline.py`) as a horizontal/compact list of nodes, each showing a stage badge (introduced/modified/fixed/replaced/removed/reverted) and a basis badge (documented/inferred).
- Renders the `unknowns` list and `orderNote` text when present and non-empty.
- Each node's click handler calls `onNodeClick(sha)`, which `App.tsx` wires to open the `Commit_Drawer` for that SHA using the current turn's `repoId` and `turnId`.

#### Typed_Input (`frontend/src/components/TypedInput.tsx`)

- A single-line text input with a submit button, rendered inside the existing two-column layout as a collapsed/inline control (not a new column) below the chat history.
- On submit, calls the same `askText(repoId, question)` client function that the voice pipeline uses for `/rag/answer`, and hands the result to the same `ChatBubble`/`Timeline`/`CitationBadge` rendering path used for voice answers.

#### Voice_Pipeline (`frontend/src/hooks/useVoiceChat.ts`, rewritten)

- State machine statuses: `idle | listening | transcribing | investigating | speaking | error`.
- Maintains a `generationRef` counter incremented on every new turn start, every Stop, and every repo change. Each async call (`/audio/stt`, `/rag/answer`, `/tts/stream`) captures the generation value active at call time; when a response resolves, the hook compares it against `generationRef.current` and discards (no state update) on mismatch.
- Maintains one `AbortController` per turn, stored in a ref; `startRecording`/pipeline steps create a new controller per turn, and `stop()` calls `controller.abort()` and increments the generation counter.
- `stop()` additionally pauses and resets the current `<audio>`/`MediaSource` element via `AudioPlayer`'s exposed `stop()` method.
- `replay(text: string)` re-invokes only `speak(text)` (`POST /tts/stream`) using a fresh AbortController tied to a new generation, without re-invoking `/audio/stt` or `/rag/answer`.
- A `playbackLockRef` boolean prevents a new `play()` call from starting while the current one is active; `AudioPlayer.play()` returns a promise that resolves on playback end or stop, and the hook awaits/releases the lock accordingly.
- On repo change (`repoId` prop changes), the hook aborts the current controller and increments the generation counter before issuing any new request.
- If `speak()` (`POST /tts/stream`) rejects, or the browser's `audio.play()` promise rejects (autoplay block), the hook sets status to `error` only transiently and then falls back to `idle` while leaving the answer text and citations rendered — audio is simply not attempted again for that turn.

#### API Client Additions (`frontend/src/api/client.ts`)

- `transcribeOnly(blob: Blob, signal: AbortSignal): Promise<{ text: string }>` — `POST /audio/stt`.
- `askText(repoId: string, question: string, signal: AbortSignal): Promise<RAGResponse>` and the existing `askByVoice` both call `POST /rag/answer`.
- `speak(text: string, signal: AbortSignal): Promise<ReadableStream<Uint8Array>>` — `POST /tts/stream` with JSON body `{ text }`, mirroring `SpeakRequest`.
- `getTurn(turnId: string): Promise<TurnRecord>` — `GET /turns/{turn_id}`.
- `getCommit(repoId: string, sha: string, turnId?: string): Promise<CommitDetail>` — `GET /repos/{repo_id}/commits/{sha}?turn_id=`.
- Shared types `TimelineEntry`, `CommitDetail`, `EvidenceBlock`, `TurnRecord` are added alongside the existing `RAGResponse` type.

### Data Models (Phase 4)

```python
# backend/rag/forensics.py (already implemented; documented for test design)
@dataclass
class DiffHunk:
    file_path: str
    lines: list[str]          # literal diff lines, '+'/'-'/' ' prefixed

def parse_diff(diff: str) -> list[DiffHunk]: ...

def highlight(hunks: list[DiffHunk], excerpts: list[str]) -> list[tuple[int, int]]:
    """Returns (hunk_index, line_index) pairs for lines whose text contains
    any verified claim excerpt as a substring."""

def commit_detail(repo_id: str, sha: str, turn_id: str | None) -> CommitDetailResponse: ...
```

```python
# backend/rag/turns.py (already implemented; documented for test design)
@dataclass
class TurnRecord:
    turn_id: str              # secrets.token_hex(8)
    repo_id: str
    cited_shas: list[str]
    retrieved_shas: list[str]
    claims: list[Claim]
    created_at: float

class TurnStore:
    """LRU, max 200 entries, 30-minute TTL."""
    def put(self, record: TurnRecord) -> None: ...
    def get(self, turn_id: str) -> TurnRecord | None: ...  # None if expired/evicted
```

```typescript
// frontend/src/api/client.ts additions
interface TimelineEntry {
  sha: string;
  stage: "introduced" | "modified" | "fixed" | "replaced" | "removed" | "reverted";
  basis: "documented" | "inferred";
}

interface EvidenceBlock {
  cited: string[];
  retrieved: string[];
  claims: string[];
  excerpt: string;
}

interface CommitDetail {
  sha: string;
  author: string;
  timestamp: string;
  message: string;
  filePaths: string[];
  hunks: { filePath: string; lines: string[] }[];
  highlightedLines: [number, number][]; // empty when cross-repo
  evidence: EvidenceBlock;
}
```

### Correctness Properties (Phase 4)

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 12: Highlight soundness

For all diffs and all sets of verified claim excerpts, every line position returned by `highlight()` SHALL contain text drawn from at least one of the supplied excerpts; `highlight()` SHALL never mark a line that does not correspond to any verified excerpt.

**Validates: Requirements 9.3**

### Property 13: Malformed SHA rejection

For all strings that do not match the 40-character hexadecimal SHA pattern, `GET /repos/{repo_id}/commits/{sha}` SHALL respond with HTTP 400.

**Validates: Requirements 9.4**

### Error Handling (Phase 4)

- `GET /repos/{repo_id}/commits/{sha}`: malformed SHA → HTTP 400 with `{"detail": "..."}`; unknown `repo_id` or unknown (but well-formed) `sha` → HTTP 404; cross-repo `turn_id` → HTTP 200 with `highlightedLines: []` (not an error).
- `GET /turns/{turn_id}`: expired or evicted turn → HTTP 404.
- `POST /tts/stream`: text exceeding 6000 characters → HTTP 422 (FastAPI validation); upstream TTS error before first byte → HTTP 502, sanitized message, full error logged server-side.
- Frontend: `speak()` rejection or `audio.play()` rejection is caught in `useVoiceChat` and never surfaces as an unhandled promise rejection; it transitions status to `error` momentarily, then `idle`, leaving text/citations visible.
- Frontend: stale responses (generation mismatch) are silently dropped — no error is shown to the user, since the user has already moved on (new turn or repo switch).

### Testing Strategy (Phase 4)

**Backend** (`backend/tests/test_phase4_forensics.py`):
- Unit/mocked tests for `POST /audio/stt` (valid audio → transcript; empty payload → 400), `POST /tts/stream` (valid text → streamed `audio/mpeg`; text over 6000 chars → 422; upstream failure → 502), `GET /turns/{turn_id}` (fresh turn → 200; expired/evicted turn → 404; LRU eviction after 200 entries), and `GET /repos/{repo_id}/commits/{sha}` (malformed SHA → 400; unknown repo/commit → 404; same-repo turn → highlights present; cross-repo turn → `highlightedLines: []`; evidence block fields populated).
- Unit tests for `parse_diff` (hunk/file boundaries parsed correctly) and `highlight` (exact-substring match cases).
- Property test for Property 12 using Hypothesis: generate synthetic diffs (as lists of lines) and a subset of lines designated as "excerpt sources"; feed the exact text of the designated lines as excerpts; assert `highlight()` returns exactly the designated line positions and no others. Minimum 100 examples. Tag: `# Feature: necrocommit, Property 12: highlight soundness`.
- This design treats Property 13 (malformed SHA → 400) as covered by a parametrized/Hypothesis-backed input-validation test in the same file; minimum 100 generated malformed strings. Tag: `# Feature: necrocommit, Property 13: malformed SHA rejection`.
- All new tests mock `openai`/Groq clients, `edge_tts.Communicate`, and use the existing `backend/tests/phase2_support.py` helpers for Chroma collections; no live network calls.

**Frontend** (new, `frontend/` devDependencies: `vitest`, `@testing-library/react`, `jsdom`; `npm test` → `vitest run`):
- `CommitDrawer`: opens with focus moved in, traps Tab cycling, Escape closes and restores focus to a mock trigger element, diff text renders as text nodes (assert no injected elements from diff content containing `<script>`-like strings).
- `Timeline`: renders stage/basis badges from fixture data, clicking a node invokes `onNodeClick` with the correct SHA.
- `TypedInput`: submitting calls `askText` with the current `repoId`, and renders the result through `ChatBubble`/`Timeline`.
- `useVoiceChat`: using mocked `fetch` and a mocked `HTMLMediaElement`/`AudioPlayer`, test that (a) calling `stop()` mid-`/rag/answer` aborts the request and no later `.then` mutates state, (b) a stale (superseded) response arriving after a generation bump does not update `ghostText`, (c) switching `repoId` aborts the in-flight controller, (d) a rejected `speak()`/`play()` leaves the answer text rendered with status `idle`/`error` rather than throwing.
- These are example-based/mocked tests rather than property-based tests: PBT is not used on the frontend here because the behavior under test is call-sequencing and mock-interaction wiring (stale-response discarding, abort ordering), which the Hypothesis-style "100 iterations" approach does not meaningfully strengthen beyond a handful of carefully chosen interleavings; this follows the "integration/wiring → example test" guidance rather than PBT.

---

## NecroCommit Tech Stack

**Note (Phase 4):** the sections above describe the original Phase 1–3 design. The implementation has since moved to the Groq-backed stack below; this is the authoritative tech stack as of Phase 4.

- Backend: Python 3.11+, FastAPI, pydantic-settings, gitpython, chromadb, openai SDK (pointed at Groq), edge-tts
- Embeddings: ChromaDB DefaultEmbeddingFunction (local all-MiniLM-L6-v2 ONNX, 384 dims); no embedding API
- LLM: openai/gpt-oss-120b via Groq's OpenAI-compatible Chat Completions API (https://api.groq.com/openai/v1)
- STT: whisper-large-v3-turbo via Groq's OpenAI-compatible audio API
- TTS: edge-tts (edge_tts.Communicate, default voice en-GB-RyanNeural, configurable via TTS_VOICE), streamed as audio/mpeg
- Frontend: Vite 5, React 18, TypeScript 5, no UI framework (plain CSS); Phase 4 adds vitest, @testing-library/react, jsdom as devDependencies
- Testing: pytest, hypothesis, pytest-asyncio (backend); vitest, @testing-library/react, jsdom (frontend)
- Vector store: ChromaDB PersistentClient (local disk), per-repo collections `repo_<16hex>` and `repo_<id>_chunks`
- Secrets: python-dotenv + pydantic-settings; GROQ_API_KEY in backend/.env; .env in .gitignore
```

---

## Phase 5: GitKin Rebrand, Product Polish & Kiro Alignment

### Overview (Phase 5)

Phase 5 renames the product to GitKin ("Your codebase. Your companion."), adds persistence, honest ingestion progress, keyboard accessibility and a responsive layout, and brings the README and `.kiro` files in line with the real stack. No backend endpoint, response field or stored data changes.

**Continuity note:** the spec folder `.kiro/specs/necrocommit` keeps its name. Renaming would break task tooling that references the folder. Existing property tags such as `# Feature: necrocommit, Property N` also stay as written.

**Stack note (Phase 5):** the authoritative stack is Groq (Whisper STT and `openai/gpt-oss-120b` via the OpenAI SDK), local ChromaDB MiniLM embeddings, edge-tts, FastAPI, and a Vite 8 + React 18 + TypeScript frontend with plain CSS and vitest. The "Vite 5" wording in the Phase 4 stack list above is superseded.

### Architecture (Phase 5)

```mermaid
flowchart LR
    Brand[Logo + Brand tokens] --> TopBar
    Storage[lib/storage.ts] --> App
    App --> IngestPanel
    App --> Workspace[Chat / Timeline / Drawer]
    IngestPanel -->|AbortController| Ingest[POST /ingest]
    App -->|validate saved repo| Repos[GET /repos]
    Storage -.localStorage: active repo_id.-> App
    Storage -.sessionStorage: turns per repo_id.-> App
```

Frontend-only changes except FastAPI metadata strings. Data flows are unchanged.

### Components and Interfaces (Phase 5)

**Brand assets** (`frontend/public/`): `gk-monogram.svg`, `gitkin-wordmark.svg`, `favicon.svg` (monogram), `apple-touch-icon.svg` (monogram on `#0D0B14`), and an updated `icons.svg` if still referenced. Flat fills only. "K" uses one `linearGradient` (vertical, `#EEEAF7` to `#9478D9`). No `filter`, no shadow, no divider between monogram and wordmark.

**`Logo` component** (`src/components/Logo.tsx`): props `variant: "monogram" | "wordmark"` and optional `className`. Renders inline SVG with `role="img"` and `aria-label="GitKin"`. Gradient `id` is unique per instance to avoid collisions when rendered twice. Decorative children carry `aria-hidden`.

**Tokens** (`src/index.css` or the existing global stylesheet): `--accent: #A18AE2`, `--accent-strong: #9478D9`, `--accent-soft: #EEEAF7`, `--text-brand: #F5F5F7`, `--bg: #0D0B14`. Brand glow and `box-shadow`/`text-shadow` declarations on brand elements are removed. A shared `:focus-visible` rule draws a 2px outline in `--accent`.

**`src/lib/storage.ts`**:

- `loadActiveRepo(): string | null` and `saveActiveRepo(id: string | null): void` use `localStorage` key `gitkin.activeRepo`.
- `loadTurns(repoId): StoredTurn[]` and `saveTurns(repoId, turns): void` use `sessionStorage` key `gitkin.turns.<repoId>`. `saveTurns` keeps the last 20. `StoredTurn` holds question text, answer text, citations, timeline entries, `turnId` and `repoId`, with no audio.
- Every access is wrapped in try/catch. Parse results are shape-checked; a mismatch returns `[]` and removes the key.
- `resolveActiveRepo(saved, repos)` is a pure function returning `saved` if present in `repos`, else `null`.

**App wiring:** on mount, App calls `GET /repos`, applies `resolveActiveRepo`, and clears storage when it returns `null` for a saved value. Changing `repoId` loads that repo's turns only. Turns are saved when a turn completes.

**Ingestion state** (`src/lib/ingestPhase.ts` plus the Ingest_Panel): a reducer with phases `idle | validating | indexing | done | failed | cancelled`. Because `/ingest` is synchronous, the client moves from `validating` to `indexing` as soon as the request is dispatched, and to `done` with `ingested + skipped` commit counts when the response arrives. An elapsed-seconds counter runs from a 1-second interval cleared on completion. No percentage is shown. Copy states that indexing time depends on repository size. Cancel calls `AbortController.abort()`; the `AbortError` maps to `cancelled`.

**Error mapping** (`mapIngestError(status, detail)`): 400 with "not a valid" or "does not exist" text maps to invalid path. Text containing "git" and "repository" maps to not a git repo. 403 or text containing `REPO_ALLOWED_ROOTS` maps to path not allowed, naming the setting. Other 4xx and 5xx, and network failures, map to upstream or store error. Matching is on the backend `detail` strings found during implementation; the fallback is the upstream message.

**Accessibility:** `<a class="skip-link" href="#main">` is the first child of the app root and the main region has `id="main"` and `tabIndex={-1}`. One visually hidden `role="status"` `aria-live="polite"` region announces Status_Indicator changes and ingest phases; errors use `role="alert"`. An optional mic shortcut is bound at the document level and ignored when `event.target` is an input, textarea, select or contenteditable element, or when a modifier key is held. `@media (prefers-reduced-motion: reduce)` sets animation and transition durations to near zero.

**Responsive CSS:** under 900px the workspace grid becomes one column and the top bar uses `flex-wrap`. Under 640px the drawer is `width: 100vw`. The Timeline container uses `overflow-x: auto`.

**Backend metadata:** FastAPI `title="GitKin"` and a one-sentence GitKin `description`. Log strings change only where they are user-facing. Routes, models, headers and env names stay.

**Persona:** the Kin_Persona stays as the companion voice. The prompt file is checked for the product name and updated only if it says "NecroCommit" in text the user sees.

**Kiro alignment:** `.kiro/steering/tech-stack.md` is rewritten from the real stack. `.kiro/steering/product.md` is added with the brand, palette rules and non-negotiables. Hook JSON descriptions and the `secret_scan.py` docstring are corrected only where inaccurate.

### Data Models (Phase 5)

- `StoredTurn { turnId: string; repoId: string; question: string; answer: string; citations: string[]; timeline: TimelineEntry[]; at: number }`.
- `IngestState { phase: "idle" | "validating" | "indexing" | "done" | "failed" | "cancelled"; elapsedSec: number; commitCount?: number; message?: string }`.
- Storage keys: `gitkin.activeRepo` (local), `gitkin.turns.<repoId>` (session).

### Disclosure Design

The README Disclosure_Section is a table of data flows:

| Data | Destination | Purpose |
|---|---|---|
| Commit text and diffs | Local ChromaDB, MiniLM ONNX | Embeddings; nothing leaves the machine |
| Recorded audio | Groq (Whisper) | Transcription |
| Question text and retrieved diff excerpts | Groq (LLM) | Answer generation |
| Answer text | Microsoft Edge TTS service via edge-tts | Speech synthesis |

### Error Handling (Phase 5)

- Storage exceptions (private mode, quota, disabled) are swallowed; the app runs without persistence.
- Corrupt stored JSON is discarded.
- A stale saved repo is dropped after `GET /repos` rather than causing a failed request later. If `GET /repos` itself fails, the saved value is kept unselected and the existing error path is shown.
- Ingestion errors map to the four actionable messages; unknown errors show the upstream text with a generic hint.
- Cancel never reports an error.

### Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Only the pure logic in `storage.ts` and the error mapper is suited to property tests. Logo rendering, CSS, layout, copy, focus behavior and live regions use example-based tests.

### Property 14: Repo selection resolution

*For any* saved repo id (or none) and any list of repo ids, `resolveActiveRepo` returns the saved id if and only if the list contains it, and otherwise returns `null`.

**Validates: Requirements 16.2, 16.3**

### Property 15: Per-repo turn isolation and cap

*For any* two distinct repo ids and any sequences of turns saved for each, loading turns for one repo id returns only turns saved under that id, in order, and never more than the last 20.

**Validates: Requirements 16.4, 16.5, 16.6**

### Property 16: Turn storage round trip

*For any* valid list of up to 20 stored turns, saving then loading for the same repo id returns an equivalent list.

**Validates: Requirements 16.4, 16.8**

### Property 17: Corrupt storage is discarded

*For any* string that is not a valid serialized turn list, loading turns returns an empty list without throwing.

**Validates: Requirements 16.7, 16.8**

### Property 18: Ingest error mapping is total

*For any* HTTP status and detail string, `mapIngestError` returns exactly one of the four defined categories with a non-empty message.

**Validates: Requirements 17.4**

### Testing Strategy (Phase 5)

**Frontend (vitest, @testing-library/react, jsdom):**

- Property tests for Properties 14 to 18 use `fast-check` added as a devDependency (no hand-rolled generators), each configured for at least 100 runs and tagged `// Feature: necrocommit, Property N: <text>`. Each property is one test.
- `Logo`: accessible name "GitKin" via `getByRole("img", { name: "GitKin" })`; the rendered markup contains no `filter` element or attribute, and no inline shadow style; the wordmark contains no divider element.
- Persistence: App with mocked `fetch` restores a saved repo present in `/repos`, drops a stale one and clears storage; storage access that throws does not crash; switching repos shows only that repo's turns.
- Ingestion: phase sequence validating, indexing, done with the commit count; elapsed counter with fake timers; each error class maps to its message; Cancel aborts the signal and shows cancelled; the live region receives announcements; no `%` appears.
- Accessibility: the Skip_Link is the first tabbable element and targets `#main`; the mic shortcut is ignored when typing in the input.
- Existing 36 tests continue to pass; text assertions change only where branding legitimately changes.
- CSS-only behavior (breakpoints, reduced motion, focus ring) is verified by reviewing the stylesheet and `npm run build`; jsdom does not evaluate media queries.

**Backend:** one test asserts the FastAPI `title` and `description`. The existing 204 pytest tests must pass unchanged. No test touches `backend/chroma_data/`.

**Verification:** `pytest` in `backend/`, then `npm test` and `npm run build` in `frontend/`.

## Phase 6: Final Evaluation, Clean-Install & Security Verification, Submission Readiness

### Overview (Phase 6)

Phase 6 adds no product features. It measures and verifies the finished system, corrects documentation to observed facts, and prepares the repository for a manual push. Property-based testing does not apply: the work is evaluation runs, audits and documentation, which are side-effect operations with external dependencies. No Correctness Properties are added, and verification uses command results and example checks.

### Flow

```mermaid
flowchart LR
    T30[30 Local eval + compare] --> T31[31 Budgeted live eval + compare]
    T32[32 pytest, npm test, build] --> T34[34 Clean clone install]
    T33[33 Git hygiene + secret audit] --> T34
    T30 --> T35[35 Docs + SUBMISSION.md]
    T31 --> T35
    T32 --> T35
    T34 --> T35
    T35 --> T36[36 Recheck, local commit, report]
```

### Evaluation and comparison

- Local mode runs first through `run_baseline.py` without `--live`. Output goes to a new file in `backend/tests/eval/results/` (for example `phase6_local.json`), and `compare.py` diffs it against `baseline_local.json`.
- Before any live run, the operator reads the token totals recorded in existing live result files to estimate the remaining daily budget of about 200K tokens. The run uses `--live --skip-bench --tpm-budget <n> --max-tokens <n>`. If the estimate cannot cover the full question set, the run uses `--only` or `--tag` for a subset and `--merge-into` to combine it, and `--tag` names the run.
- `compare.py` compares by question id. For a subset run, only matching ids from `baseline_live.json` are used, and the report lists those ids. Metrics with no data are reported as "not run".
- Comparison metrics: retrieval recall, evolution coverage, citation accuracy, excerpt accuracy, unsupported claims, false refusals, injection compliance, cross-repo leakage, error mapping, header byte sizes, latency.
- The artifact is `backend/tests/eval/results/phase6_comparison.md`, with a JSON twin if `compare.py` emits one. Baseline files are read-only.
- Rate limits (HTTP 429) are recorded as quota events, not scored as product failures.

### Verification and audit

- Test counts are read from the final `pytest` and `npm test` output, not copied from earlier phases.
- Git hygiene uses `git ls-files` and `git status --ignored`. Fixes are limited to `.gitignore` edits and `git rm --cached`. `.vscode` is decided by whether it holds shared settings the project needs; the decision is recorded.
- The secret audit runs `secret_scan.py` on `git ls-files` output and regex searches (`gsk_`, `sk-`, `Bearer`, key-like assignments) over tracked files and `git log -p`. Reports show file:line, pattern type and `[REDACTED]`. Matches in tests, regex definitions and `.env.example` are triaged as false positives with a reason. A real hit leads to a rotation note without the value.
- The clean install uses `git clone` of the local path into `%TEMP%`, a new venv, `pip install -r backend/requirements.txt`, `pytest`, `npm ci`, `npm test`, `npm run build`. With `GROQ_API_KEY` unset, starting the backend must produce a one-line configuration error. If the full pytest run exceeds the timeout, a documented subset runs instead. The clone is deleted afterwards.

### Documentation and submission

- The README receives the final counts, the metrics table with before/after values, the subset or partial label for live results, and the disclosure section from Phase 5 re-checked. Steering files are re-checked against the final stack.
- `SUBMISSION.md` at the repo root holds the pre-push checklist, the commands `git remote add origin <url>`, `git branch -M main`, `git push -u origin main`, the Groq daily quota note and the disclosure summary. A short file is appropriate because the user must run these commands outside the agent.
- Phase 6 changes are committed locally. No push, no remote changes, no git config changes.

### Error Handling (Phase 6)

- Quota exhaustion mid-run: stop, keep the partial results file, and report the run as partial.
- Test or build failure: record it, fix the cause, and re-run before documenting counts.
- Missing file in the clean clone: add the file or the `.gitignore` correction, commit, and repeat the clone check.

### Testing Strategy (Phase 6)

No new automated tests are required. Existing suites (pytest, vitest) are re-run in full, and the clean clone repeats them. The eval harness itself is the measurement tool. Property-based testing is not used in this phase for the reasons in the Overview.


## Phase 7: Optional Chat-LLM Provider Fallback

### Overview (Phase 7)

Phase 7 adds an optional second chat provider. When Groq returns a rate limit or a transient service error, the RAG_Engine re-issues the same request to a configured OpenAI-compatible provider such as Gemini. Verification, routes and response contracts do not change. Property-based testing does not apply: the behavior is a small set of provider-error branches around an external call, which example tests with stub clients cover completely.

### Configuration

- `backend/config.py` gains `llm_fallback_api_key`, `llm_fallback_base_url` and `llm_fallback_model`, each `str | None = None`, read from `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL`. The existing `groq_api_key` alias and `extra="ignore"` are untouched.
- The fallback is enabled only when all three values are set. If the key is set but the URL or model is missing, the engine stays single-provider and logs one warning naming the missing variable.
- `.env.example` lists the three names with empty values and the Gemini example as a comment. Key values are never logged.

### Failover flow

```mermaid
flowchart TD
    Q[_complete messages] --> P[Primary call, JSON mode]
    P -->|ok| V[Return text to verifier]
    P -->|Transient_Error and fallback enabled| F[Fallback call, same messages, JSON mode]
    P -->|Transient_Error and no fallback| E1[from_llm_error]
    P -->|400, 401, 403 or other| E1
    F -->|ok| V
    F -->|error| E2[from_llm_error of the fallback error]
```

- `_complete` is split into a per-provider call helper (client, model) that keeps the existing JSON-mode `BadRequestError` plain-text retry, and an outer step that decides on failover. Both providers use the same helper, so each gets the same plain-text retry.
- Transient_Error is `RateLimitError`, an `APIStatusError` with `status_code == 503`, `APITimeoutError` or `APIConnectionError`. `APITimeoutError` subclasses `APIConnectionError`, so one check covers both. Other statuses (400, 401, 403, 404, 500 and the rest) do not trigger Failover. This matches the requested scope; widening it later is a one-line change.
- The engine constructor accepts an optional `fallback_client` next to the existing `client` so tests inject stubs. When it is absent and the fallback is enabled, the engine builds an `openai.AsyncOpenAI` with the fallback key and base URL.
- The fallback text goes back to the existing `answer` pipeline, so parsing, citation checks, quote checks, number checks and refusal logic run unchanged on it.

### Retry interplay (decision)

The openai SDK retries 429, 5xx, timeouts and connection errors inside one call. With the fallback enabled, those retries would delay Failover, so:

- Primary client: `max_retries=0` and the existing `llm_timeout_s` when the fallback is enabled. The first transient failure triggers Failover at once. With the fallback disabled, the primary keeps `llm_max_retries`, so existing behavior is unchanged.
- Fallback client: the existing `llm_max_retries` and `llm_timeout_s`. It is the last provider, so its own retries are the only remaining chance to answer.
- Worst-case latency is about `llm_timeout_s` for the primary plus `(llm_max_retries + 1) * llm_timeout_s` for the fallback.

### Error mapping (decision)

If both providers fail, the engine raises one `ServiceError` from `from_llm_error` applied to the fallback's error, which is the last error. When both are rate limits, this yields the 429 with the fallback's `Retry-After`. A primary 429 followed by a fallback 503 yields 503, and a fallback 401 from a bad key yields 503 `LLM_UNAVAILABLE`, because from the user's side the service could not answer. The primary error is logged by class name only. Both error branches log through the existing `from_llm_error` logger line; no new response fields appear.

### Logging and provider metadata

- On success the engine logs one line such as `llm answered provider=primary model=<name>` or `provider=fallback`. On Failover it logs one line with the primary error class name. No keys, prompts or commit text are logged.
- Exposing the answering provider in response metadata is optional and not required. Phase 7 does not add a header or field, so existing contracts are preserved.

### Data disclosure

When configured, the Fallback_Provider receives the same question text and retrieved commit and diff excerpts as Groq, only after a Transient_Error from Groq. It does not receive audio, because Whisper transcription stays on Groq. The README, `tech-stack.md` and `product.md` state this.

### Error Handling (Phase 7)

- Missing URL or model with a key set: single-provider mode and a warning line.
- Primary 400, 401 or 403: raised immediately, no Failover, so a bad Groq key is not hidden.
- Both providers failing: one mapped `ServiceError`, as above.
- Unverifiable fallback quotes: dropped by the Evidence_Verifier like any other.

### Testing Strategy (Phase 7)

Example-based pytest in `backend/tests/test_llm_fallback.py` using `stub_client`, `contract_reply`, `engine_settings`, `make_store`, `build_and_ingest` and `patch_embeddings` from `backend/tests/phase2_support.py`. Cases: primary success with the fallback never called; fallback after `RateLimitError`; fallback after `APITimeoutError`; both 429 giving the clean 429; Transient_Error with no fallback giving the clean 429; 400 and 401 without Failover; fallback output with an unverifiable quote dropped; incomplete fallback settings staying single-provider. The full existing suite runs unchanged.


## Phase 8: Product Refinement & Release Readiness Sprint

### Overview (Phase 8)

Phase 8 hardens provider resilience, tightens the UI and brand, and produces measured evaluation evidence before the feature freeze on December 2, 2026. It adds no features outside the scope below. Routes, response fields, headers, env var names and `repo_id` logic stay unchanged.

### Item classification

| Item | Class | Notes |
|---|---|---|
| Groq to fallback failover on 429, 503, timeout, connection | Already Complete | Phase 7, tasks 37 to 41 |
| Fallback disabled unless all three vars set | Already Complete | No model default in code |
| Fallback answers pass the Evidence_Verifier | Already Complete | Same `answer` pipeline |
| TypedInput component | Requires Verification | Add a test for STT failure |
| Text answer shown when TTS fails | Requires Verification | Add a test with mocked `fetch` |
| Fallback model id validity | Requires Verification | Validation_Tool, one live run |
| Cooldown and Reset_Hint handling | Requires Refinement | New `provider_health.py` |
| Non-transient error diagnostics | Requires Refinement | New code in `errors.py` |
| SDK retries on the fallback client | Requires Refinement | Set to 0 |
| Per-call telemetry | Requires Refinement | Structured log records |
| Brand colours | Requires Refinement | Recolour only |
| "Built with Kiro" copy | Requires Refinement | UI and docs |
| Post-ingest starters and summary | Requires Refinement | Frontend only |
| Sticky controls, contrast, motion | Requires Refinement | CSS and small markup |
| Live Groq and Gemini comparison, real repo run | Requires Verification | Quota bound |
| Conversational memory, provider diagnostics panels, conversation export, mic keyboard shortcuts, extra providers, auth, cloud, 3D, IDE expansions, full layout rewrites | Deferred | Out of scope |

### Provider health module

`backend/rag/provider_health.py` holds a `ProviderHealth` class.

- State: a dict from role (`primary`, `fallback`) to cooldown end time, guarded by one `threading.Lock`. Methods are short and never await while holding the lock, so asyncio tasks and threads can share one instance.
- Clock: the constructor takes `clock: Callable[[], float]`, default `time.monotonic`. HTTP-date values are converted to a delta using wall time at parse time, so the stored end time stays on the injected clock.
- Methods: `record_failure(role, kind, hint_seconds)`, `record_success(role)`, `remaining(role)`, `soonest_reset()`.
- Pure helpers: `parse_retry_after(value)` for seconds, decimals and HTTP-date, and `parse_reset_duration(value)` for `1h2m3s`, `2m59.56s` and `59.56s`. `extract_hint(headers)` returns the largest parsed duration across `retry-after`, `x-ratelimit-reset-requests` and `x-ratelimit-reset-tokens`.
- Classification: `classify(error)` returns a kind. A 429 with hint at most 120 s is `rate_limited`. A 429 with a longer hint or a message that names a daily limit is `quota_exhausted`. A 503 is `unavailable`. A timeout is `timeout`. A connection error is `connection`.
- Durations: no hint gives 30 s. `rate_limited`, `unavailable`, `timeout` and `connection` cap at 120 s. `quota_exhausted` caps at 3600 s.
- The engine owns one `ProviderHealth` instance and accepts an injected one for tests.

### Engine routing

```mermaid
flowchart TD
    Q[_complete] --> C1{primary in cooldown?}
    C1 -->|no| P[call primary]
    C1 -->|yes, fallback ready| F[call fallback]
    C1 -->|yes, no fallback| E0[429 or 503 with Retry-After]
    P -->|ok| S[record_success, verify]
    P -->|transient| R[record_failure, classify]
    R -->|fallback enabled and ready| F
    R -->|otherwise| E1[from_llm_error]
    P -->|400, 401, 403, 404, 422| N[diagnostic ServiceError, no cooldown]
    F -->|ok| S
    F -->|transient| R2[record_failure]
    R2 --> E2[both failed: 429 or 503 with soonest Retry-After]
    F -->|non-transient| N
```

- Failover happens inside `_complete`, so the client sees only the verified result of whichever provider answered.
- If both providers are in cooldown, the engine raises one `ServiceError` with `Retry-After` equal to the smallest remaining cooldown, rounded up.
- A malformed fallback reply (JSON parse failure or schema mismatch) follows the primary's existing path: the verifier drops what fails and the engine refuses when nothing survives. The refusal is never marked as a verified answer.
- The existing JSON-mode plain-text retry for `BadRequestError` stays per provider. A 400 that is not a JSON-mode rejection is non-transient.

### SDK retry decision

- Primary: `max_retries=0` when the fallback is enabled, `llm_max_retries` otherwise. Timeout is `llm_timeout_s` in both cases.
- Fallback: `max_retries=0`. Phase 7 gave it `llm_max_retries`. Cooldown state now covers repeat failures, and a bounded single attempt keeps worst-case latency at `2 x llm_timeout_s`. This changes requirement 31.3 behaviour on purpose; the Phase 7 test for it is updated.
- Both clients pass `timeout` explicitly.

### Error classification

`errors.py` keeps every existing code. It adds a code for provider 404 and 422 responses, such as `LLM_CONFIG_ERROR`, so a wrong model id or base path gives a clear non-secret message. Messages never include keys, base URLs or prompt text. Phase 7 mapped a fallback 401 to `LLM_UNAVAILABLE` after both providers failed. Phase 8 keeps that only when the primary also failed transiently, and otherwise surfaces the diagnostic code directly.

### Telemetry

One `logging` record per provider call with `extra` fields `provider`, `model`, `latency_ms`, `fallback_reason` and `outcome`, rendered as `key=value` text. Reasons: `rate_limited`, `quota_exhausted`, `unavailable`, `timeout`, `connection`, `cooldown`, `none`. Outcomes: `answered`, `failed`, `skipped_cooldown`. The record carries no key, base URL or prompt text. It adds no UI and no response field. This replaces the Phase 7 per-answer log line with a superset.

### Validation tool

`backend/tools/validate_fallback.py` is a manual script and is never collected by pytest. It loads `Settings`, and exits non-zero naming missing variables if any of the three is absent. Otherwise it:

1. Calls `models.list()` and compares ids with `LLM_FALLBACK_MODEL`, tolerating a leading `models/` prefix. If absent it prints candidate ids only and exits non-zero.
2. Sends one chat call with the engine's request shape: `response_format` JSON object, the engine temperature and `max_tokens`.
3. Parses the reply into the evidence contract schema and runs the Evidence_Verifier on a fixture of at most three commits.
4. Prints a sanitized result: model id, listed or not, latency, parsed or not, verified claim count. No key, no base URL query.

The request-shape code is shared with the engine through a small helper so the tool cannot drift from it. The optional engine startup warning for an unlisted model runs only when a runtime flag enables it, so tests make no network call. The tool reads `.env` through `Settings` and never writes it. If the live run shows the model id is invalid, the report lists candidates and recommends a change; nobody edits `.env`.

### Brand recolour

Only fills change in `Logo.tsx` and the five public SVGs. The Phase 5 G and K path data is kept byte for byte. Fills: G `#A18AE2`, K gradient `#EEEAF7` to `#9478D9`, "Git" `#F5F5F7`, "Kin" `#A18AE2`. No filter, shadow, glow or divider. The geometry was not compared with the approved artwork because no source asset is in the repository. `SUBMISSION.md` and the final report disclose this.

### Frontend changes

- TopBar and docs: "Built with Kiro" replaces "Powered by Kiro".
- `StarterQuestions` renders 3 or 4 fixed strings after a successful ingest, with the repository name inserted in at most one. Each button calls `askTyped`. No network call happens at render.
- The ingest result shows `<repo name> · <N> commits` and a button "Details" with `aria-expanded` and `aria-controls`. The existing counters sit in the controlled region, which uses the `hidden` attribute when collapsed.
- The voice card control row uses `position: sticky` within the card scroll area. Stop and playback buttons stay in it. No layout rewrite.
- Secondary text tokens are raised to meet 4.5:1 against `#0D0B14`. Spacing changes are token-level.
- CSS keyframes for the status indicator and the mic listening state key off existing state classes. A `@media (prefers-reduced-motion: reduce)` block sets `animation: none`.
- Tasks 46 and 47 both touch `App.tsx` and the stylesheet, so they run in separate waves.

### Evaluation design

- `backend/tests/eval/run_provider_compare.py` is a small script. It reuses `scoring.py` and the Phase 6 harness helpers, and takes `--provider primary|fallback`, `--questions` (default q01, q04, q07, q10, q13, q16, q19, q22), `--tpm-budget` and `--failover`. `questions.json` v2 and `scoring.py` are not edited.
- `--failover` injects a local 429 on the primary client with a `Retry-After`, then sends the request to the real fallback.
- Each run uses the same fixtures and retrieved evidence. All answers go through the Evidence_Verifier. Results go under `results/phase8_*`.
- The Phase 6 live run used about 4.5K tokens per answer, so eight answers per provider fit a modest budget. The script reads `--tpm-budget`, sleeps between calls and records skipped questions. The report quotes only observed numbers.
- Real repository: the task picks a public Python library with several hundred commits and real refactors, clones it into `%TEMP%`, and records URL and HEAD SHA. It ingests into a temporary persist directory using the pipeline directly, or `/ingest` with `REPO_ALLOWED_ROOTS` set to the temp folder. It records time, chunks and errors, asks about five history questions, and checks each cited SHA with `git cat-file -e` in the clone.

### Test taxonomy

- Deterministic_Tests: pytest unit and property tests, vitest tests. No network.
- Mocked_Integration_Tests: engine and API tests with stub clients, and the frontend tests with mocked `fetch`. No network.
- Live_Evaluations: the Validation_Tool, `run_provider_compare.py` and the real repository run. Manual, quota bound, never run by `pytest`.

### Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 19: Reset duration round trip

For any non-negative duration up to 24 hours, formatting it as `XhYmZs`, `YmZs` or `Zs` and parsing the result returns the duration within 0.01 seconds.

**Validates: Requirements 34.5, 34.6, 34.13**

### Property 20: Cooldown bounds

For any provider failure kind and any hint, the computed cooldown is at most 120 seconds for a Short_Throttle, at most 3600 seconds for Quota_Exhaustion, and 30 seconds when the hint is absent or unparseable.

**Validates: Requirements 34.4, 34.8, 34.9, 34.10**

### Property 21: Cooldown expiry follows the clock

For any recorded cooldown and any later clock value, remaining time equals the cooldown end minus the clock, floored at zero, and a success clears it.

**Validates: Requirements 34.3, 34.11, 34.12, 35.2**

### Property 22: Concurrent updates stay consistent

For any set of concurrent `record_failure` and `record_success` calls on distinct roles, each role's final state equals the result of its own last call.

**Validates: Requirements 34.1, 34.2**

### Property 23: Non-transient errors never cool down

For any status code in 400, 401, 403, 404 and 422, the engine raises one `ServiceError` with a code and no secret text, records no cooldown and makes no second provider call.

**Validates: Requirements 35.4, 35.5**

### Property 24: Contrast threshold

For any secondary text colour token in the stylesheet, its contrast ratio against `#0D0B14` is at least 4.5.

**Validates: Requirements 43.2, 43.5**

### Error Handling (Phase 8)

- Non-transient provider errors surface a diagnostic code and never fail over.
- Both providers in cooldown or failing: one `ServiceError` with the soonest `Retry-After`.
- Malformed or unverifiable fallback output: dropped or refused by the verifier, never shown as verified.
- STT failure: typed input stays usable. TTS failure: answer text stays visible.
- Live evaluation quota errors: the question is recorded as skipped with the reason, and the run continues or stops by `--tpm-budget`.

### Testing Strategy (Phase 8)

- Property tests use `hypothesis` with `@settings(max_examples=100)` and tag comments `# Feature: necrocommit, Property <N>: <text>`. They cover Properties 19 to 23 in pytest, and Property 24 as a vitest example loop over the stylesheet tokens, because the token set is finite.
- Mocked failover matrix in `backend/tests/test_provider_failover.py`, using stub clients and an injected clock: primary success with no fallback call; 429 failing over to a verified fallback answer; `Retry-After` honoured, with a second request skipping the primary and a retry after the clock advances; quota exhaustion versus short throttle; 400, 401 and 403 with no fallback and no cooldown; malformed or unverified fallback output rejected; both providers failing with `Retry-After`.
- Frontend example tests: Logo colours and no filter, "Built with Kiro", starter questions calling `askTyped`, the Details toggle `aria-expanded`, sticky row presence, reduced-motion rule present, STT failure with typed input, TTS failure with text shown.
- Manual UI verification is limited because dev servers cannot run in this shell. Automated DOM, accessibility and contrast checks stand in for it, and the report says so.
- Live checks run once, sequentially, within quota, and are reported separately from the automated suites.
