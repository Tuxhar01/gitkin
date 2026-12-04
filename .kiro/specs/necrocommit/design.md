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

## Phase 9: Critical Inference Reliability & Token Efficiency

### Overview (Phase 9)

Phase 9 answers three measured problems from Phase 8: Gemini chat calls failed with 503, timeouts or 404 while model discovery succeeded; Groq calls cost about 4,475 tokens per fixture question and about 5,680 per real-repo question, which hit the 8000 TPM limit once; and a 429 with a reset hint of 0 was reported as 503. It adds no feature, UI change or route change. Retrieval, the Evidence_Contract, the verifier, per-repo isolation, redaction, `questions.json` and `scoring.py` stay as they are.

Order of work: diagnose Gemini and profile tokens first (both read-only against the product code, different providers), then the adapter or blocker record, then token optimisation, then quota handling, then live measurement, then the sustained session. Tasks 55 and 56 both edit `engine.py` and `provider_health.py`, so they run in separate waves.

### Gemini diagnosis

`backend/tools/diagnose_gemini.py` is a manual script, never imported or collected by pytest, in the style of `validate_fallback.py`.

- Settings: it reads `Settings` for the key, base URL and model. It never writes `.env`.
- Checks, in order, with one shared call counter capped at 15: (1) compat `models.list()`; (2) one minimal compat chat call; (3) native `GET /v1beta/models`; (4) one minimal native `POST /v1beta/models/{model}:generateContent`; (5) one native call with `generationConfig.responseMimeType=application/json` and, if the model accepts it, a small `responseSchema`.
- Model choice: native discovery returns `supportedGenerationMethods`. Only ids with `generateContent` are candidates, with the `models/` prefix stripped. The configured model is tried first when listed, then at most one alternative from discovery.
- Key handling: native requests use `httpx` with the `x-goog-api-key` header. The compat check uses the SDK `Authorization` header. A `sanitize` function removes the key value and any `key=` query text from every string before it is stored or printed. URLs are never printed with a query.
- Backoff: a transient result (429, 503, timeout) is retried at most twice with delays of 2 s and 6 s, inside the call cap. Non-transient results are not retried.
- Classification table, from HTTP status and `error.status`:

| Observation | Category |
|---|---|
| 404 or `NOT_FOUND` on a listed model | model unavailable |
| 404 on the path | unsupported endpoint |
| 400 or `INVALID_ARGUMENT` on schema or config fields | parameter incompatibility |
| 400 on the model or base URL | invalid config |
| 429 or `RESOURCE_EXHAUSTED` | quota exhausted |
| 403 or `PERMISSION_DENIED`, 400 `FAILED_PRECONDITION` | account or billing restriction |
| 503 or `UNAVAILABLE` | provider overload |
| Timeout or connection error | network timeout |

- Output: `results/phase9_gemini_diagnosis.md` with one row per call: check, model id, HTTP status, sanitized error status, category, latency. A closing section states one of two outcomes: native works and compat does not; or no working path.
- No paid calls: only the key already configured is used, and no billing endpoint is touched.

### Native Gemini adapter

Built only if the diagnosis shows the native generate call returns text and the compat call does not. If not, the task records the blocker instead and the adapter is not written.

- Setting: `LLM_FALLBACK_API_STYLE` (`openai` default, `gemini_native`). It is read by `config.py` as an optional field with a validator that rejects other values. With the style unset or `openai`, no code path changes.
- Module: `backend/rag/gemini_native.py` with a `NativeGeminiClient` exposing the same call surface the engine uses (`_call_provider(client, model, messages)` receives it as `client`). The engine chooses the client class when it builds the fallback.
- Conversion: system-role messages join into `systemInstruction.parts[].text`; user and assistant messages map to `contents` with roles `user` and `model`. JSON mode maps to `generationConfig.responseMimeType=application/json`. `LLM_MAX_OUTPUT_TOKENS`, when set, maps to `maxOutputTokens`. The reply text comes from `candidates[0].content.parts[].text` and is returned as the same string the engine's parser reads.
- Auth: header `x-goog-api-key` only. No query key.
- Errors: HTTP statuses and `error.status` map to the kinds `ProviderHealth.classify` uses. The adapter raises a small exception carrying `status_code`, `headers` and a sanitized message, so `classify` and `extract_hint` work without a second code path. A `Retry-After` header and `RetryInfo.retryDelay` in error details feed the hint.
- Verification: the output goes through the same `_complete` return path and `contract.verify`. A blocked or empty candidate (`finishReason` other than `STOP`, or no text) is a malformed reply, handled as in Phase 8.
- Telemetry: the same `llm_call` line, with the provider role `fallback`. No new fields.

If the diagnosis shows no working path, the fallback stays disabled unless the owner configures it, and the README and `SUBMISSION.md` say the fallback is unverified.

### Token profiling

`backend/tests/eval/profile_tokens.py` is a manual script. It has an offline mode and a live-usage mode.

- Offline: for each of the eight questions it builds the exact messages through `engine._build_prompt` with the fixture retrieval result, with no network call. It splits the text into system instruction (persona plus `EVIDENCE_CONTRACT`), commit metadata (SHA, author, date, subject fields), diff and evidence text (bodies and chunks), and duplicate text. Duplicate text is the part of a chunk already present in another chunk (shared lines found by exact line match) or in a commit's own text.
- Counting: `Token_Approximation` uses `tiktoken` `o200k_base` if importable, otherwise characters divided by 4. The report names the method and says the counts are approximate.
- Live totals: first it reads `phase8_provider_primary.json` and reuses any recorded `usage`, and notes that it did. For missing fields it makes at most one live call per question and reads `usage.prompt_tokens`, `usage.completion_tokens` and `usage.completion_tokens_details.reasoning_tokens` when present. A call that the engine retried in plain text counts as a retry in the report.
- JSON overhead: the measured completion tokens minus the tokens of the answer text and quote text, reported as a rough share.
- Output: `results/phase9_token_profile.md` and `.json`, with a ranked contributor table.

### Token optimisation

Each change below is a candidate. The task implements only those the profile supports and records the ones it skips.

- Dedupe: a pure function in `backend/rag/prompt_budget.py` removes chunk text that overlaps another chunk or repeats text of a retrieved commit. It keeps the first occurrence in retrieval order and keeps the chunk's SHA and path so citations still resolve.
- Metadata: commit metadata is written once per commit, not repeated in each chunk header, when the profile shows repetition.
- Instruction wording: `EVIDENCE_CONTRACT` and the persona text are shortened by wording only. A test lists the eleven rules and asserts that a key phrase for each remains, so the rules stay semantically present.
- Question_Class: `classify_question(question, retrieval)` returns `simple` or `multi_commit` from three deterministic signals: existing history-question detection, identifier hits (a SHA or file path in the question), and the retrieval score spread (top score minus the tenth score). No LLM call.
- Evidence_Budget: `simple` questions get fewer commits and chunks than `multi_commit` ones. The budget limits count, never truncates a quote's source text, and keeps at least the top-ranked commit and its supporting diff excerpt. The numbers are set from the profile and live in constants with names, so tests can assert them.
- `LLM_MAX_OUTPUT_TOKENS`: optional positive integer, default unset. Decision: unset keeps today's behaviour, because a limit that cuts a JSON reply would fail parsing in existing tests and in live answers. The task may recommend a value from the measured completion maximum plus a margin, and changes the default only if the live comparison shows no quality loss.
- `LLM_REASONING_EFFORT`: optional `low`, `medium` or `high`, default unset. It is sent as `reasoning_effort` only to the Groq client, because gpt-oss models on Groq accept it and the fallback may not. It is changed from unset only if measurement shows lower reasoning tokens with equal quality. The call is gated by provider role, so the Native_Adapter and a compat fallback never see it.
- Redundant calls: the plain-text retry after a JSON-mode 400 stays, but a provider that returned a 400 for JSON mode is remembered in a process-level flag, so later calls skip the JSON attempt. This is applied only if the profile shows retry calls.
- Target: 35 to 50 percent fewer prompt tokens on `simple` questions. The result is reported as measured even if it is lower, and quality takes priority.

### Quota-aware handling

```mermaid
flowchart TD
    A[_complete] --> B[estimate prompt + expected completion]
    B --> C{Quota_Tracker window known and estimate > remaining?}
    C -->|no| D[call provider via raw response]
    C -->|yes, reset <= 10 s| W[wait up to 10 s, then call]
    C -->|yes, reset > 10 s, fallback ready| F[route to fallback]
    C -->|yes, reset > 10 s, no fallback| E[429 with Retry-After]
    D -->|ok| H[update Quota_Tracker from headers]
    D -->|429| R[record_failure, failover]
```

- Raw headers: the Groq client call uses `client.chat.completions.with_raw_response.create(...)`, then `.parse()` for the completion and `.headers` for the tracker. The same code path serves the stub clients in tests through a small wrapper that falls back to a plain call when the stub has no `with_raw_response`.
- Quota_Tracker: `ProviderHealth.update_quota(role, limit, remaining, reset_seconds)` stores the values and an absolute reset time on the injected clock under the existing lock. `quota_remaining(role)` returns the remaining tokens, or `None` when the window has passed or was never seen. Header parsing reuses `parse_reset_duration`. A missing or unparseable header leaves the state unchanged.
- Preflight_Check: `estimate = approx_tokens(prompt) + expected_completion`, where `expected_completion` is `LLM_MAX_OUTPUT_TOKENS` when set and otherwise a named constant derived from the Phase 9 profile. The check blocks only when the tracker holds a live window and the estimate exceeds the remaining tokens. With no window, the call goes ahead.
- Wait: at most one wait per request, at most 10 s, taken with an injectable sleep so tests do not wait. After the wait the tracker window is cleared and the call proceeds.
- Zero-hint fix: `record_failure` treats a `rate_limited` failure with a hint of 0 as a 1 s cooldown, so `remaining` is positive and the kind is recorded. The class also keeps `last_failure_kind(role)`. When both providers fail, `_raise_final` returns 429 if either last kind is `rate_limited` or `quota_exhausted`, and 503 otherwise, with the soonest Retry-After. Property 20 gains no new case because the 1 s floor applies only to a hint of exactly 0.
- Bounds: no SDK retries are added. The worst case stays about 2 x `LLM_TIMEOUT_S` plus one bounded 10 s wait.
- Both providers unavailable: the engine returns the recoverable error and never builds an answer. The frontend already keeps the conversation, so no frontend change is made; existing frontend tests cover it.
- Latency measurement: the live task times a request where the primary fails by local injection and the fallback answers, and reports total latency.

### Evaluation and live-run design

- Before and after: `run_provider_compare.py` is reused with the Phase 9 engine on the eight questions, and its output is compared with `phase8_provider_primary.json`. Prompt tokens come from `usage.prompt_tokens` and are compared separately from completion tokens. An optional second run reports the spread. Three itsdangerous questions reuse a store built once in a temporary directory outside `backend/chroma_data/` and kept between tasks, so the 8 minute ingest is paid once.
- Sustained session: `backend/tests/eval/run_sustained_session.py` uses the FastAPI `TestClient` against the real app, creating one `shared_health()` and never resetting it. A plan lists question order, class, gap in seconds and expected tokens, and the script stops when the planned token budget is spent. The mix has typed simple, multi-commit and insufficient-evidence questions, a burst of 5, and voice questions.
- Voice: the script synthesises audio with `edge_tts.Communicate`, then converts with `ffmpeg` to webm if `ffmpeg` is on the path. `/audio/stt` checks the EBML magic bytes in `_read_webm`, so unconverted mp3 is rejected. If no converter exists, the script records voice as limited and does not claim coverage.
- Forced failover: a local fault injector wraps the primary client to raise a 429 with `Retry-After`, then the real configured fallback answers and the verifier runs. If the diagnosis found no working fallback, this step is recorded as blocked.
- Output: `results/phase9_sustained_session.md` and `.json`, with success rate, tokens, routing per provider, latency, recovery and every error.

### Correctness Properties (Phase 9)

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Property-based testing applies to the pure logic: the status classifier, key sanitizer, message conversion, evidence dedupe, question classification, header parsing and the preflight decision. It does not apply to the live runs, the diagnosis calls or the documentation work, which use example tests, mocked tests and recorded measurements.

### Property 25: Gemini failure classification is total

For any HTTP status and any `error.status` string, the classifier returns exactly one of the eight defined categories.

**Validates: Requirements 48.4**

### Property 26: Secrets never appear in diagnosis output

For any key string of at least 8 characters and any error text that contains it, the sanitized text does not contain the key and contains no `key=` query value.

**Validates: Requirements 48.2, 48.7**

### Property 27: Native message conversion preserves content

For any list of system, user and assistant messages, conversion to `systemInstruction` and `contents` keeps every message text in order, places system text only in `systemInstruction`, and maps assistant to the role `model`.

**Validates: Requirements 49.1**

### Property 28: Native error mapping agrees with provider classification

For any native HTTP status and `error.status` pair, the adapter's exception is classified by `ProviderHealth.classify` as the same kind as the equivalent OpenAI SDK error, and non-transient statuses are never classified as transient.

**Validates: Requirements 49.5**

### Property 29: Evidence dedupe preserves every distinct line and every citation key

For any list of chunks, the deduped output contains every distinct non-empty line of the input at least once, contains no line more often than it appears in the input, never exceeds the input length in characters, and keeps every chunk SHA and path that had any text before dedupe.

**Validates: Requirements 51.2, 51.4**

### Property 30: Dedupe is idempotent

For any list of chunks, applying the dedupe twice gives the same result as applying it once.

**Validates: Requirements 51.2**

### Property 31: Question classification and budget are deterministic and bounded

For any question and retrieval result, `classify_question` returns the same class on repeated calls, makes no network call, and the Evidence_Budget for `simple` is no larger than for `multi_commit` and at least one commit.

**Validates: Requirements 51.5**

### Property 32: Prompt builder keeps the contract rules

For any retrieval result and question, the system messages of the built prompt contain a key phrase for each of the eleven EVIDENCE_CONTRACT rules.

**Validates: Requirements 51.3**

### Property 33: Output limit and reasoning settings are applied only when set

For any combination of `LLM_MAX_OUTPUT_TOKENS` (unset or a positive integer) and `LLM_REASONING_EFFORT` (unset or one of the three values), the Groq request carries a completion limit and `reasoning_effort` exactly when each is set, and the fallback request never carries `reasoning_effort`.

**Validates: Requirements 51.6, 51.7, 51.8**

### Property 34: Invalid reasoning effort is rejected

For any string that is not `low`, `medium` or `high`, setting `LLM_REASONING_EFFORT` to it makes Settings validation fail with a message that names the variable and contains no secret.

**Validates: Requirements 51.9**

### Property 35: Quota header parsing round trip

For any limit, remaining count not above the limit, and reset duration up to 24 hours, formatting the three headers and parsing them returns the same limit and remaining count and a reset within 0.01 seconds, and any missing or malformed header leaves the tracker state unchanged.

**Validates: Requirements 52.1, 52.2, 52.10**

### Property 36: Preflight decision is consistent with the tracker

For any remaining token count, reset time, estimate, fallback readiness and clock value, the decision is `call` when no live window exists or the estimate fits, `wait` when it does not fit and the reset is at most 10 seconds away, `fallback` when it does not fit, the reset is later and the fallback is ready, and `reject` with `Retry-After` equal to the rounded-up reset otherwise.

**Validates: Requirements 52.3, 52.4, 52.5, 52.10**

### Property 37: Zero-hint rate limit is recorded and reported as 429

For any role and any 429 failure with a hint of exactly 0, the recorded cooldown is 1 second, and when both providers then fail the final error has status 429 with a positive `Retry-After`.

**Validates: Requirements 52.6, 52.7**

### Property 38: Final error status follows the failure kinds

For any pair of last failure kinds of the two providers, the final status is 429 when either is `rate_limited` or `quota_exhausted` and 503 otherwise, with `Retry-After` equal to the soonest remaining cooldown, and no answer text is produced.

**Validates: Requirements 52.7, 52.8, 52.9**

### Property 39: Concurrent quota updates stay consistent

For any set of concurrent `update_quota` and `record_failure` calls on distinct roles, each role's final quota and cooldown equal the result of its own last call.

**Validates: Requirements 52.2, 52.11**

### Error Handling (Phase 9)

- Diagnosis: a failed check is recorded with its category and the run continues to the next check. The call cap ends the run. No error text with a key is stored.
- Adapter: any non-2xx native response becomes an exception with `status_code`, sanitized message and headers. A blocked or empty candidate is a malformed reply handled by the verifier and refusal path.
- Preflight: a missing window never blocks. A wait is bounded at 10 s, and one wait per request.
- Both providers failing: 429 or 503 per the last failure kinds, with the soonest `Retry-After`, and no answer.
- Invalid `LLM_FALLBACK_API_STYLE` or `LLM_REASONING_EFFORT`: Settings validation names the variable. A non-positive `LLM_MAX_OUTPUT_TOKENS` fails validation the same way.
- Live tasks: quota or provider errors are recorded as skipped or blocked with the reason, and the run stops when its token plan is spent.

### Testing Strategy (Phase 9)

- Property tests use `hypothesis` with `@settings(max_examples=100)`, one test per property, tagged `# Feature: necrocommit, Property <N>: <text>`. They cover Properties 25 to 39 with no network.
- Example tests: Gemini diagnosis call cap and backoff with a mocked transport; native adapter request shape and a fixture reply; settings defaults (`LLM_FALLBACK_API_STYLE=openai`, no output limit, no reasoning effort); engine request shape unchanged when the new settings are unset; raw-response header reading with a stub; wait with an injected sleep; zero-hint cooldown; a test that `diagnose_gemini.py`, `profile_tokens.py` and `run_sustained_session.py` are not collected.
- The existing 308 backend and 179 frontend tests must pass unchanged, and the one Phase 8 engine test that asserts a request shape is updated only if the shape intentionally changes.
- Live checks are manual, sequential, within quota and reported apart from the automated suites. The release recommendation rests on the live results, with the mocked results listed separately.
- Manual UI verification is limited because dev servers cannot run in this shell, and Phase 9 makes no UI change.

### Addendum (Phase 9): Preflight Refill, Call-First Margin and Fallback Circuit Breaker

The task 58 session (`phase9_sustained_session.md`) found three defects in the task 56 preflight. This addendum changes `backend/rag/provider_health.py` and `backend/rag/engine.py` only. No route, response field, header or env var name changes.

- **Linear refill.** `provider_health` keeps the limit, remaining, reset duration and update time of each provider. A new read returns `min(limit, remaining + (limit - remaining) * elapsed / reset_total)` from the injectable clock. With no known limit it returns the snapshot. The value is monotone non-decreasing in time and bounded by the limit.
- **Call-first margin.** The preflight skips or rejects the primary only when the primary is in a real 429 cooldown, or when the estimated request tokens exceed the refilled remaining by more than 15 percent. In every other case it decides `call`, and the provider's own 429 (fast, no tokens charged, authoritative reset) sets the cooldown.
- **Fallback health.** The fallback is ready only if configured, not in cooldown and with a Failure_Streak of zero.
- **Circuit breaker.** Each provider has a Failure_Streak under the existing lock. A transient failure sets the cooldown to 30, 60, 120, 240 then 600 seconds (cap), or to a longer provider Retry-After. A success resets the streak. Quota exhaustion keeps its existing cooldown rules.
- **Bounded wait.** If the primary is only low on quota, the fallback is not ready and the refilled reset is 20 s or less, the engine waits once with `asyncio.sleep` and then calls the primary. If the reset is longer, it calls the primary at once.
- **Telemetry.** The existing `llm_call` logging adds one `preflight` line with decision, reason and streak count. It contains no secrets.

```mermaid
flowchart TD
    A[Request] --> B{Primary in 429 cooldown?}
    B -- yes --> C{Fallback ready?}
    C -- yes --> F[fallback]
    C -- no --> R[reject with Retry-After]
    B -- no --> D{Estimate over refilled remaining by more than 15 percent?}
    D -- no --> K[call primary]
    D -- yes --> E{Fallback ready?}
    E -- yes --> F
    E -- no --> G{Refilled reset 20 s or less?}
    G -- yes --> W[wait once, then call primary]
    G -- no --> K
```

#### Correctness Properties (Addendum)

##### Property 40: Refilled remaining is monotone and bounded

For any limit, remaining no greater than the limit, positive reset duration and times t1 less than or equal to t2, the refilled remaining at t2 is greater than or equal to the value at t1 and no greater than the limit.

**Validates: Requirements 56.1, 56.17**

##### Property 41: Breaker cooldown escalates, is capped and resets

For any sequence of transient failures, successes and Retry-After hints on one provider, the cooldown after each failure equals the larger of the Retry-After hint and the escalation step for the current streak (30, 60, 120, 240, then 600 s cap), and a success resets the streak to zero.

**Validates: Requirements 56.8, 56.9, 56.10**

##### Property 42: Call-first margin rule

For any estimate, limit, remaining and elapsed time with the primary not in a 429 cooldown, the preflight decides `call` whenever the estimate exceeds the refilled remaining by no more than 15 percent.

**Validates: Requirements 56.3, 56.5**

#### Error Handling (Addendum)

- A provider 429 on a `call` decision sets the cooldown from its headers, and the engine then uses the fallback if ready, otherwise returns 429 with the soonest Retry-After.
- A missing limit or reset never blocks. The preflight decides `call`.
- The wait happens at most once per request and never exceeds 20 s.

#### Testing Strategy (Addendum)

- Property tests in `backend/tests/test_preflight_fix.py` with `hypothesis` and `@settings(max_examples=100)` for Properties 40 to 42, tagged `# Feature: necrocommit, Property <N>: <text>`.
- Example tests: unhealthy-fallback exclusion, the bounded wait with an injected sleep, a threaded streak test and a mocked replay of the task 58 sequence (q03, q07, q10, q20, x03, q15) showing the primary is called and answers.
- Task 56 tests change only where the old behaviour was the defect, each change documented in the test file.
- The live re-run (task 61) is manual and reported apart from automated results.

### Addendum (Phase 9, second): Rate-Limit Hints Override Breaker Escalation

The task 61 re-run (`phase9_sustained_session_after.md`, `phase9_sustained_compare.md`) showed that the circuit breaker's `max(hint-based cooldown, step)` rule lengthens a cooldown past an explicit provider hint. A 429 with Retry-After 1 s on the second consecutive primary failure became a 60 s cooldown, and with the fallback in a 240 s cooldown, 4 answerable questions were refused locally while Groq was healthy. This addendum changes `backend/rag/provider_health.py` only. No route, response field, header or env var name changes.

- **Hint is authoritative.** For a 429 `rate_limited` failure with a Reset_Hint (`Retry-After` or `x-ratelimit-reset-*`), the cooldown is the hint clamped to the existing short-throttle cap (120 s) or quota cap (3600 s). The escalation step is not applied. The Failure_Streak is still incremented for telemetry.
- **Escalation scope.** Escalation (30, 60, 120, 240, 600 s cap) applies to `unavailable`, `timeout` and `connection` failures and to 429s with no usable hint.
- **Unchanged.** Quota-exhausted classification and caps, the success reset, the fallback-ready check and the preflight in `engine.py`.

#### Correctness Properties (Addendum 2)

##### Property 43: Rate-limit hint sets the cooldown regardless of streak

For any rate-limited failure with Reset_Hint h and any prior Failure_Streak, the resulting cooldown equals clamp(h) under the existing short-throttle and quota caps, and does not depend on the streak.

**Validates: Requirements 57.1, 57.6**

#### Error Handling (Addendum 2)

- A 429 without a usable hint falls back to the escalation rule, so a provider that gives no guidance still backs off.
- With no fallback configured, a 429 returns a clean 429 with Retry-After, and the next request after the hint expires calls Groq.

#### Testing Strategy (Addendum 2)

- Property 43 uses `hypothesis` with `@settings(max_examples=100)`, tagged `# Feature: necrocommit, Property 43: <text>`, in `backend/tests/test_preflight_fix.py` or `backend/tests/test_breaker_hint.py`.
- Example tests: 429 with Retry-After 1 on streak 2 or more gives 1 s; a 503 streak still escalates; a mocked replay of the task 61 sequence calls Groq and answers while the fallback is in a long cooldown.
- A task 60 test changes only where it encoded escalation over an explicit 429 hint, with the reason documented in the test file.
- The Groq-only live run (task 63) is manual, runs alone, and is reported apart from automated results.

### Addendum (Phase 9, third): Rate-Limit Hint Selection and Quota Classification

The task 63 live run (`phase9_sustained_session_nofallback.md`) received a tokens-per-minute 429 ("Limit 8000, Used 3481, Requested 6144, retry in 12.2s") and set a 1,296 s cooldown. `extract_hint()` returned the largest of `retry-after`, `x-ratelimit-reset-requests` and `x-ratelimit-reset-tokens`. The request-bucket reset covers a different and much longer window. `classify()` then labelled the 429 `quota_exhausted` because the hint exceeded 120 s. This addendum changes `backend/rag/provider_health.py` and the stop rule in `backend/tests/eval/run_sustained_session.py`. No route, response field, header or env var name changes.

- **Hint order for a 429.** (1) `retry-after` when parseable. (2) The reset header of the exhausted dimension: tokens when `x-ratelimit-remaining-tokens` is 0, is below the request's need, or the message names tokens; requests when `x-ratelimit-remaining-requests` is 0 or the message names requests. (3) A "try again in Xs" duration parsed from the message, covering forms such as `12.2s` and `1m30.5s`. (4) The smallest available reset header. The maximum across buckets is never used.
- **Classification.** `quota_exhausted` only when the message names a daily limit (TPD, RPD, "per day", daily) or the selected hint exceeds the 120 s short-throttle cap. Otherwise `rate_limited`, and the task 62 rule applies (the hint sets the cooldown within the caps).
- **Compatibility.** The Retry-After behaviour of `extract_hint` for non-429 failures stays the same. A test changes only where it encoded max-across-buckets, with the reason documented in the test file.
- **Runner stop rule.** `run_sustained_session.py` stops only on a daily-limit message. A TPM 429 is a recoverable throttle.
- **Offline investigation of "Requested 6144".** The engine estimates about 3.4K prompt tokens plus 1,200 expected completion. Groq reported 6144, which is higher. A candidate cause is that Groq reserves the model's default maximum completion when `max_completion_tokens` is unset. The check uses only recorded data (the results files and the sanitized `llm_call` lines). If the data supports it, the recommendation is to set `LLM_MAX_OUTPUT_TOKENS` so the TPM reservation matches real usage. If it does not, the finding is recorded as unexplained. No default changes without evidence.

#### Correctness Properties (Addendum 3)

##### Property 44: Selected hint never exceeds Retry-After

For any 429 response with a parseable `retry-after` r and any `x-ratelimit-reset-*` values, remaining counts and message text, the selected hint is no larger than r.

**Validates: Requirements 58.1, 58.2, 58.6**

#### Error Handling (Addendum 3)

- A 429 with no `retry-after`, no usable exhausted-dimension header and no message duration falls back to the smallest available reset header. With no hint at all, the existing 30 s default and the task 62 escalation rule apply.
- A daily-limit message always yields `quota_exhausted`, whatever the hint.

#### Testing Strategy (Addendum 3)

- Property 44 uses `hypothesis` with `@settings(max_examples=100)`, tagged `# Feature: necrocommit, Property 44: <text>`, in `backend/tests/test_hint_selection.py`.
- Example tests: the q20 replay gives `rate_limited` with a cooldown of about 12 to 13 s; a TPD message gives `quota_exhausted`; only a long reset-requests with remaining-requests 0 gives quota or the long hint as designed; message parsing of "try again in 12.2s" and "try again in 1m30.5s"; and an offline runner test that a TPM 429 does not stop the session while a daily-limit message does.
- No live call is made. The "Requested 6144" investigation reads recorded files only.

## Phase 10: Final Release Checkpoint (feature freeze)

### Design Note (Phase 10)

This phase adds no feature, no UI change and no new dependency. It changes configuration, runs checks and updates documentation. Property-based testing does not apply, so this phase adds no Correctness Properties.

- **Release configuration:** a one-off script edits `backend/.env` line by line (rename `OPENAI_API_KEY` to `GROQ_API_KEY`, drop `TTS_API_KEY`, comment out `LLM_FALLBACK_*`) and prints nothing from the file. `config.Settings()` confirms the result with a boolean for the key. Running dev servers need a manual restart, which the agent does not perform.
- **Live check:** a throwaway script in `backend/tests/eval/` drives `main.app` through `TestClient` with a temporary Chroma store, one persistent `shared_health()` and Groq only. One Injected_Failure TPM-style 429 checks that the cooldown equals the `retry-after`. Results go to `backend/tests/eval/results/release_check.md` and `.json`, with injected and genuine failures in separate sections. The run stops on a daily-limit 429.
- **Verification:** full pytest, `npm test` and `npm run build`, then git and documentation checks, a documentation touch-up limited to the check results and configuration notes, one local commit, and printed push commands.
- **Code changes:** only for a reproducible release-blocking defect, recorded in the results file.


## Phase 11: Multi-Provider Free Inference Reliability

### Design Note (Phase 11)

Groq's free tier allows 8,000 tokens per minute for `openai/gpt-oss-120b`. One question costs about 2.8K prompt tokens plus 0.2 to 2K completion tokens, so a second question inside a minute can be rate-limited. This phase adds independent free providers behind the existing Engine so that a throttled provider hands the question to the next one. Retrieval, prompt, contract and verifier are unchanged. Property-based testing does not apply to this phase: the logic is routing and state over external calls, and mocked example tests with stub clients cover the matrix. This phase adds no Correctness Properties.

### Architecture

```mermaid
flowchart TD
    Q[Question] --> C{Answer_Cache enabled and hit?}
    C -- hit --> R[Verified response]
    C -- miss --> P[Retrieve and build prompt]
    P --> S[Select next eligible provider]
    S --> A[Attempt with timeout = min of provider timeout and remaining deadline]
    A -- transport error or 429 --> H[Record health, cooldown or breaker]
    H --> S
    A -- invalid structured output --> I[Record invalid_output, short cooldown]
    I --> S
    A -- valid structured output --> V[Verifier]
    V --> R
    S -- none eligible or deadline spent --> E[429 or 503 with soonest Retry-After]
```

The loop is sequential. It stops on a verified response, on the attempt cap, on the Request_Deadline, or when no provider is eligible.

### Components and Interfaces

- **Provider registry** (new `backend/rag/providers.py`): a frozen `ProviderDefinition` (id, model, base URL template, credential env name, timeout, `supports_json_mode`, `supports_reasoning_effort`, `send_max_tokens`, `rate_limit_scope`, `validated`) and a `BUILTIN_PROVIDERS` map for `groq_120b`, `groq_20b`, `cloudflare_120b`, `sambanova_120b` and `openrouter_free`. Final membership comes from task 68 results. The Cloudflare base URL is built from `CF_ACCOUNT_ID` at runtime and is never logged.
- **Config** (`backend/config.py`): new optional settings `llm_providers` (comma list), `llm_request_deadline_s` (default 45), `llm_max_provider_attempts`, `cf_account_id`, `cf_api_token`, `sambanova_api_key`, `openrouter_api_key`, `answer_cache_enabled` and its size and TTL settings. A loader resolves the list to configured providers, skips unknown or credential-less ids with a warning naming only the id, and applies the zero-price guard. `CHAT_MODEL` stays as the Legacy_Mode default.
- **Zero-price guard:** an OpenRouter provider passes only if the model ends in `:free`, or the Validation_Tool recorded `prompt` and `completion` pricing of "0" for that exact model. Otherwise config load rejects it.
- **ProviderHealth** (`backend/rag/provider_health.py`): state is keyed by Provider_Id. `primary` and `fallback` resolve to the Legacy_Mode ids through an alias map. Groq token windows use the key `groq:<model>` so 120b and 20b are separate. New `invalid_output` outcome with a short escalating cooldown (5, 15, 45 s). A `soonest_retry_after(ids)` helper serves the all-unavailable response.
- **Engine** (`backend/rag/engine.py`): `_complete` becomes a loop over `eligible_providers()`. `_call_provider` gains a per-provider parameter profile (JSON mode, reasoning effort, max tokens) from the definition and a per-attempt timeout. In Chain_Mode each client is built with `max_retries=0`. Legacy_Mode keeps its current code path and settings. Telemetry keeps the `llm_call` and `preflight decision` lines and adds the Provider_Id.
- **Validation_Tool** (`backend/tools/validate_providers.py`): follows `validate_fallback.py`. It runs per candidate: eligibility and quota check, minimal call, JSON call, then 2 to 3 GitKin questions through the contract and verifier on a temporary Chroma store. It enforces per-candidate and per-run call budgets, rejects a failing candidate without re-testing, never writes `.env`, and writes sanitized `phase11_provider_validation.md` and `.json`.
- **Answer_Cache** (new `backend/rag/answer_cache.py`, lower priority): an in-process `OrderedDict` with LRU eviction and TTL, behind a setting that defaults to off.

### Data Models

- `ProviderDefinition` as above, plus a runtime `ProviderStatus` (eligible, cooldown_until, reason).
- `AttemptRecord`: provider id, model, latency_ms, reason, outcome. Used for telemetry and for the evaluation harness only, never in the API response.
- Cache key: `sha256(repo_id | revision | normalized_question | sorted selected SHAs | contract_version)`. The cache value holds the verified response body only.
- Validation results JSON: per provider, eligibility flags, call counts, latency, token counts, schema validity, citation quality and a decision (accepted or rejected, with a reason code).

### Design Decisions

- **Invalid structured output triggers failover.** A malformed or schema-invalid output after the existing plain-text retry is that provider's failure, so the next provider is tried inside the Request_Deadline. This is safe because nothing is shown before the verifier runs. If the verifier drops all claims from a valid answer, the refusal is final: a second provider would only be sampling until a claim passes, which weakens the contract in spirit.
- **Chain order** follows validation results and prefers GPT-OSS-120B on independent providers. `groq_20b` sits last because it shares the Groq account.
- **Answer_Cache scoping:** keyed by repository and revision, not by session, because answers hold repository content only and no user data. Only answered and partial responses are stored. Refusals are not cached, so a later, better retrieval is not blocked. The revision comes from collection metadata. Task 71 checks what exists (HEAD SHA, ingest count or time) and stores a revision marker at ingest if none exists, without touching `backend/chroma_data/` collections or names in existing data. If that cannot be done safely, the cache is deferred and documented.
- **Answer_Cache decision (task 71): implemented, off by default.** Collection metadata holds no HEAD SHA, ingest count or ingest time, and nothing is written to the Chroma store. The revision is an in-memory per-repo counter bumped by `/ingest` and `DELETE /repos/{id}`, plus the collection `count()` in the key. A restart clears cache and counters together. The lookup runs after retrieval, so the key holds the hash of the retrieved SHAs. Only answered or partial responses with at least one claim and no unverified claim are stored. A hit returns a copy with a new turn id, logs `llm_cache hit`, and adds no response field. Settings: `LLM_ANSWER_CACHE` (default off), `LLM_ANSWER_CACHE_MAX` (200), `LLM_ANSWER_CACHE_TTL_S` (1800). The evaluation harnesses force it off. README note for task 74: describe it as optional, in memory and repository scoped, and say it is recommended on for demos only.
- **Backward compatibility:** unset `LLM_PROVIDERS` keeps the Phase 9 code path and settings.
- **No new response field:** the provider used is visible in logs only.

### Error Handling

- 429 and 503: the existing hint rules apply per provider id. A hinted 429 uses exactly its hint. A daily-limit message marks that provider quota-exhausted.
- 400, 401 and 403: no cooldown and no failover, as in Phase 9. 404 and 422 map to `LLM_CONFIG_ERROR`.
- Deadline spent or attempt cap reached: 429 or 503 with the soonest Retry-After across providers.
- Invalid structured output on every provider: refusal, never an unverified claim.
- Logs and the validation report contain no key, account identifier, full URL, prompt or commit text.

### Testing Strategy

Property-based testing does not apply, because the phase is routing over external services. Tests are example-based with stub clients and run offline:

- Registry and config: Legacy_Mode when unset, ordering, unknown or credential-less ids skipped, zero-price guard accepts `:free` and a recorded zero-price model and rejects others.
- Engine matrix: primary success, 429 then second success, two failures then third, `invalid_output` failover, all unavailable with the soonest Retry-After, deadline cap and per-attempt timeout, attempt cap, no retry of an exhausted provider, `max_retries=0`.
- Health: per-id keying, aliases, separate Groq model scopes, cooldown and recovery.
- Telemetry contains no secret.
- Cache (if implemented): hit, miss, LRU and TTL eviction, repo isolation, re-ingest invalidation, refusals and failures not stored.
- Existing 455 backend and 179 frontend tests keep passing.

Live work (never collected by pytest): task 68 validation, task 72 forced-failover, voice and isolation acceptance, and task 73 sessions. Results are single samples from one machine and day and are not guarantees.


## Phase 12: P0 Browser Audio Playback Fix (SourceBuffer race)

### Design Note (Phase 12)

Scope is `frontend/src/components/AudioPlayer.tsx` and the audio-failure handling in `useVoiceChat.ts`. No backend, provider, verifier or `chroma_data` change. `POST /tts/stream` is used read-only. Property-based testing does not apply, because the behaviour is event timing against browser APIs. Tests are example-based with an asynchronous mock.

Facts from the current code: `play()` calls `stop()` and starts a new Session on the same `<audio>` element. `pump()` loops `reader.read()`, `waitForUpdateEnd()`, `appendBuffer()`. `waitForUpdateEnd` adds a once `updateend` and a once `error` listener on each call, never removes the unused one, ignores `abort`, does not re-check `updating` after the await and does not check that the buffer is still attached. `teardown` calls `endOfStream()` while the buffer may be updating and swallows the exception, and an old pump can resume after its awaits and append to a stale buffer.

Root-cause status (task 75): Chrome's exact error was NOT reproduced. The current AudioPlayer was run against an asynchronous MediaSource mock (`frontend/src/test/mediaSourceMock.ts`, tests in `frontend/src/components/__tests__/AudioPlayer.race.test.tsx`). Do not treat the browser error as explained by these results.

What the mock ruled out (these tests pass against the current code):
- (a) Many chunks queued before `updateend`: appends are strictly serial (`appendBuffer`, `updateend`, `appendBuffer`, ...). `AudioPlayer.tsx:201-210` waits on `waitForUpdateEnd` (line 184) before each append.
- (b) Two quick `play()` calls (Replay or a new question during an append): `play()` calls `stop()` (line 115), which aborts the session and detaches the old MediaSource. Nothing is appended to the old buffer afterwards, because `signal.aborted` is checked at lines 203 and 205 right before `appendBuffer` (line 206).
- (c) `stop()` then `play()` during an update: no `InvalidStateError`. `teardown` guards `endOfStream()` (line 78) with `readyState === "open"`, and `audio.load()` has already closed the MediaSource by then, so `endOfStream()` is not called during an update.
- (d) Stream end while the last append is updating: `endOfStream()` (line 213) runs only after `waitForUpdateEnd`.
- (e) The `ended` path and `startPlayback()` (lines 161-166, 209, 214): neither appends.
- (f) `React.StrictMode` is on in `main.tsx` but only double-runs effects. `useEffect(() => stop, [stop])` and the hook's unmount effect run with no session. Only one `<AudioPlayer>` exists (`App.tsx:778`), so there is one `<audio>` element and one session at a time.
- (g) Each `Session` creates its own MediaSource and SourceBuffer, so an `updateend` from one session cannot resolve another session's wait. `useVoiceChat.ts:238-244` takes a fresh `response.body` per `speak()` call, and `replay` (line 326) goes through `beginTurn` and `speak()` again, so no stream is read by two pumps. `playbackLockRef` (lines 240-246) is a generation guard, not a mutex. It does not stop two `play()` calls, but `AudioPlayer.play()` serializes them through `stop()`.

What the mock did confirm (real defects in the current code, reproduced by `it.fails` tests that task 76 flips to `it`):
1. Stale pump parked forever (tests c3, c4). If `stop()` or a new `play()` detaches the MediaSource while an append is in flight, the old buffer never fires `updateend`. A pump that is already inside `waitForUpdateEnd` (`AudioPlayer.tsx:184-195`) never resumes, its `updateend` and `error` listeners stay registered, and its `ReadableStream` reader stays locked, so `finally` (line 217-221) never runs. The wait ignores `abort`.
2. Listener leak (test c5). When a wait starts while `updating` is true, it adds both a `once` `updateend` and a `once` `error` listener (lines 187-192). Only the one that fires is removed, so every such wait leaves an `error` listener on the buffer for the life of the session.
3. (From code reading, no test) Teardown (`AudioPlayer.tsx:63-96`) depends on `audio.load()` having closed the MediaSource to avoid `endOfStream()` during an update. If the browser detaches asynchronously, or `fail()` runs for a session that is no longer `sessionRef.current`, `endOfStream()` is attempted during an update and its exception is swallowed (lines 76-82).

Remaining plausible browser-specific cause (not verified): the mock completes an append and fires `update` and `updateend` in one task. In real Chrome, `updating` can become false before those events are dispatched, and the `audio.load()` detach and `sourceopen` are scheduled by the media pipeline. An ordering difference there is the most likely place for a window the mock does not model, but no evidence in task 75 shows it. Task 76 therefore does not rely on the mock's timing. It serializes every `appendBuffer`, `remove` and `endOfStream` through one per-session queue, checks the session token and `updating` before each operation, and treats any remaining `InvalidStateError` as a SourceBuffer error that triggers Blob_Fallback (see Error Handling). Task 77's real Chromium check, if feasible, is the only way to verify the browser behaviour.

### Architecture

```mermaid
flowchart LR
  H[useVoiceChat] -->|play stream| P[AudioPlayer]
  P --> S[Session token]
  S --> Q[Operation_Queue]
  Q -->|one at a time| SB[SourceBuffer]
  P -->|unsupported or error| B[Blob_Fallback]
  B --> A[audio element blob URL]
  SB --> A
  P -->|failure| H
  H --> N[notice and audioState]
```

### Components and Interfaces

- **Public interface unchanged:** `play(stream)` returns a Promise and `stop()` ends playback. `play` rejects or resolves with a failure state that the hook maps to the audio notice.
- **Session:** holds a unique token, AbortController, MediaSource, object URL, reader and Operation_Queue. Every queued operation and every event handler checks that its token is the current one before touching a buffer, MediaSource or the audio element.
- **Operation_Queue:** a promise chain of operations. Each operation checks `updating` is false, runs, and resolves on `updateend`, rejects on `error`, and stops on `abort`. It removes its listeners when it settles. `endOfStream()` is queued last and runs only when the stream ended, the queue is empty, `updating` is false and `readyState` is `open`. No timers or polling.
- **Teardown:** idempotent. It marks the Session stale, cancels the reader, removes listeners, aborts a pending update only when the buffer is still attached and open, revokes the object URL once, and resets the audio element inside a guard that never throws.
- **Blob_Fallback:** chosen when MediaSource or `audio/mpeg` is unsupported, `addSourceBuffer` throws, or a SourceBuffer error occurs. The decision between buffering the remaining stream and one re-fetch of `POST /tts/stream` is made in task 76. The simplest reliable option wins: a mid-stream error cannot recover chunks already consumed, so a single re-fetch with the same text through the existing client call is expected, and buffering is used when the stream is still intact. The `blob:` URL goes into the same `<audio>` element and is revoked after playback. `/rag/answer` is never called again.
- **Hook error handling:** an audio failure sets the existing `audioState` to an error value and shows one concise notice such as "Kin's voice couldn't play. The answer is shown as text." Raw browser exception text goes to the console only. Text, citations, earlier turns, typed input, microphone and Replay stay usable. The playback lock and generation counter are released so a later play is not blocked. Task 76 reads the current `notice` and `audioState` code and keeps it consistent.

### Data Models

No new persistent data. The Session record is in memory only and has no response field, header or route change.

### Error Handling

- `InvalidStateError` from `appendBuffer` or `endOfStream`: prevented by the queue and guards. If one still occurs, it becomes a SourceBuffer error and triggers Blob_Fallback.
- `abort` event: the queue stops and the Session ends without a notice when the Session is stale, and with Blob_Fallback otherwise.
- Network failure on the TTS stream: one audio notice, text kept.
- Blob_Fallback failure: one audio notice, no further retry.

### Testing Strategy

- A MockMediaSource and MockSourceBuffer helper (task 75) with asynchronous `appendBuffer`, an overlapping-append `InvalidStateError`, `error` and `abort` events, `readyState` transitions and `endOfStream` validation.
- Task 75 adds a reproduction that fails against the current AudioPlayer. Task 76 makes it pass and adds the cases from Requirement 67.2: chunks before `updateend`, ordering, stream end while updating, Stop during an update, Replay after interruption, consecutive answers, stale events ignored, unsupported MediaSource, mid-stream error, and text preserved with the notice.
- Existing hook and degradation tests keep mocking the player and keep passing.
- Task 77 runs a real Chromium check only if Playwright or Chromium is usable without heavy setup, with a static MP3 fixture or `/tts/stream`, and no live LLM call. If it is not feasible, the report says so and claims no browser verification.
- Baselines: frontend 179 tests in 18 files, backend 565 tests, build passing. Results are single runs on one machine.


## Phase 13: Final UI/UX Product Polish (surgical, frontend only)

### Overview

Phase 13 changes `frontend/` only, starting from commit `c86cc41`. It makes no change to the backend, providers, RAG, the verifier, `AudioPlayer.tsx` internals, API contracts, `chroma_data` or credentials. It adds no dependency beyond the existing Playwright dev tooling. Property-based testing does not apply (UI layout and styling), so this section has no Correctness Properties. Tests are example-based vitest and Testing Library tests with mocked fetch, plus Mocked_Chromium checks.

### Architecture

- **Single repository state:** `App.tsx` derives one `repoView` value (`none`, `ingesting`, `connected`) from the existing ingest state and the restored repository from `src/lib/storage.ts`. The status pill, Repo_Summary, Ingest_Panel and empty state read this value. Task 78 reproduces the restored-state mismatch first, and task 79 fixes its confirmed cause.
- **Change repository:** a local UI flag that reveals the path input. It touches no storage key, no turns and no endpoint.
- **Composer:** TypedInput moves beneath the Conversation_Panel and keeps the `askTyped` handler and aria-labels. If that disturbs state management, it stays in `voice-panel__dock` (Requirement 69.5).
- **Layout:** the Conversation_Panel is a flex child with `overflow-y: auto` and `min-height: 0`. The Composer and the voice and Stop controls sit outside the scroll region. Below 899px the existing fixed dock remains.
- **Voice states:** CSS selectors on `data-status` and existing classes, with `transform` and `opacity` keyframes inside `@media (prefers-reduced-motion: no-preference)`.
- **Starter_Cards:** a small presentational component with a static list of three categories and four prompts. It is a `role="group"` with an accessible name and `<button>` cards that call `askTyped(prompt)`.
- **Visual tokens:** colour, spacing and type tokens in `src/style.css`. `--text-muted` moves from `#8a8699` to a lighter value that keeps at least 4.5:1 on `#0D0B14` and on card surfaces. The contrast test keeps passing.
- **Timeline and citations:** `scroll-snap-type: x proximity`, `tabindex="0"` on the scroller for keyboard scroll, an edge fade through a `mask-image` or gradient overlay (no glow, no `filter`), and wrapping flex for the CitationBadge list.
- **Logo:** header wordmark, empty-state mark and favicon all use the Logo component assets with the Soft Blend palette.

### Components and Interfaces

No API, hook or response change. `useVoiceChat` is untouched. New or changed UI: `StarterQuestions` (categorized cards), a repository summary with Change_Action inside the Ingest_Panel, the Composer wrapper in `App.tsx`, and CSS.

### Data Models

No new persistent data. `gitkin.activeRepo` and the per-repo sessionStorage turns keep their keys and shape.

### Screenshot harness

A Playwright script under `frontend/e2e/` starts Vite on a free port (not 5173 or 8000), mocks every `/api/*` route with `page.route`, serves fixture audio, and captures the eight states in Requirement 74.3 at 1440×900, and the narrow state at 390×844. The same script runs for BEFORE (task 78, before any UI change) and AFTER (task 81). Output goes to `frontend/e2e/screenshots/before|after/`. Small files are committed, otherwise they are git-ignored and their paths are reported.

#### Harness files (task 78)

`frontend/playwright.ui.config.ts` (testMatch `*.capture.ts`, so `npm run test:e2e` does not pick it up), `frontend/vite.ui.config.ts` (port 4180, no proxy), `frontend/e2e/ui/mocks.ts` (all `/api/*` mocks, storage seeding, motion freeze) and `frontend/e2e/ui/before.capture.ts`. Run with `npm run test:ui`. `SHOT_SET=after` writes to `screenshots/after/`. The BEFORE set is about 5.5 MB, over the 3 MB threshold, so `frontend/e2e/screenshots/` is git-ignored.

#### Restored-state findings

Reproduced by `frontend/src/__tests__/restoredState.test.tsx` (`it.fails`, task 79 flips them) and by `screenshots/before/03-restored-no-turns.png`. Line numbers refer to `App.tsx` at `c86cc41`.

1. **Onboarding heading after restore.** `IngestPanel` renders the static heading "Step 1: Give Kin a repository" (line 390) and uses its `repo` prop only for refs (cancel and rollback), never for content. A restored repository still shows "Step 1".
2. **No Repo_Summary or Details after restore.** The summary line and Details toggle render from `IngestPanel`'s local `feedback` state, which only `handleSubmit` sets (line 360). The restore effect (lines 524-545) sets only the parent `repo` state, so the summary is missing.
3. **No Change_Action, empty path input.** The path form is always rendered and `repoPath` starts as "" (line 298).
4. **Pill and panel disagree.** The pill reads `repo` (shows "alpha", "12 commits"), while the panel and its heading do not. This is the combined result of findings 1 to 3.
5. **Empty-state copy tells a connected user to ingest.** Line 755 is static: "Ingest a repository in step 1, then press the microphone...". The intro subtitle (line 660) is static too.
6. **Flash of the no-repository view.** The initial state is `{ kind: "unknown" }` (line 514). The pill shows "Awaiting repository" and the panel shows "Step 1" until `GET /api/repos` resolves and line 536 replaces `unknown`. Task 79 chooses the neutral wording.

Not a bug: starter questions do show for a restored repository with no turns (line 757 checks `repo.kind === "ingested" && activeRepoId !== null`), and no `DELETE` is sent. Root cause: the repository state is split between the parent `repo` state (pill, starters, scoping) and `IngestPanel`'s local `feedback` and static copy, so only the ingest path updates the panel. The fix is the single `repoView` value described under Architecture.

### Error Handling

- Restore finds a repository missing from `GET /repos`: the Workspace falls back to `none` as today and shows the connect instructions.
- Audio error notice: unchanged behaviour from Phase 12; only its styling may change.

### Testing Strategy

- Task 78 adds the harness and a failing reproduction test or screenshot of the restored-state bug.
- Tasks 79 and 80 add vitest tests for repository state consistency, the Change_Action (no `DELETE`), empty-state variants, the Composer and `askTyped`, voice `data-status` classes, Starter_Cards (labels, group name, click calls `askTyped`, no fetch before a click), and the contrast test.
- Task 81 runs `npm test`, `npm run build`, `npm run test:e2e`, the Mocked_Chromium interaction checks and the backend `pytest` once, against baselines of 220 frontend tests in 22 files and 565 backend tests. Results are single runs on one machine.


## Phase 14: Premium Product Experience, Repository-Scoped History and Release Polish (final before feature freeze)

### Overview

Phase 14 changes `frontend/` only, starting from commit `fe85dd1` (565 backend tests, 244 frontend tests in 25 files, passing build, 6 passing Chromium audio e2e scenarios, 30 passing Chromium UI checks at port 4180 with every `/api/*` route mocked through `e2e/ui/mocks.ts`). It makes no change to the backend, the provider chain (`groq_120b` to `cf_120b` to `groq_20b`), routing, RAG, the verifier, repository isolation, `AudioPlayer.tsx` internals, API contracts, `backend/chroma_data/` or credentials. It adds no new LLM, TTS or inference call for history, titles or UI, no paid dependency and no architecture rewrite.

Property-based testing applies to the pure logic layer introduced in this phase: the History_Store's bounds, eviction, migration, validation and title generation (Requirement 78), because that logic is a set of pure functions over structured data with a large input space. It does not apply to the Motion_System, Voice_Card presentation or layout cleanup (Requirements 75-77, 81-82), because those are CSS- and DOM-driven and are covered by example-based vitest, Testing Library and Chromium checks instead.

### Architecture

```mermaid
flowchart TD
  App[App.tsx] --> VC[useVoiceChat autoSpeak]
  App --> HP[History_Panel]
  App --> HS[useConversationHistory hook]
  HS --> HSTORE[history.ts: History_Store]
  HSTORE --> LS[(localStorage gitkin.history.v1)]
  HS --> MIG[migrateLegacyTurns]
  MIG --> OLD[(sessionStorage gitkin.turns.repoId)]
  VC --> HS
  HP --> HS
  App --> COPY[copyAnswer]
  App --> EVID[evidenceSummary]
  App --> MOTION[motion.css tokens + data-animate hooks]
```

- **History_Store (`src/lib/history.ts`, new)**: owns the versioned localStorage model, reusing the existing `StoredTurn` type and validation helpers from `src/lib/storage.ts` by importing them rather than duplicating their shape checks. `src/lib/storage.ts` keeps its current export surface (`resolveActiveRepo`, the sessionStorage turn cap) unchanged, so Properties 14-17 and `gitkin.activeRepo` keep working exactly as before.
- **useConversationHistory (`src/hooks/useConversationHistory.ts`, new)**: a hook that wraps the History_Store for the active `repo_id`, exposing the active Conversation, the Conversation list, `createConversation`, `selectConversation`, `renameConversation`, `deleteConversation`, and `appendTurn(conversationId, turn)`. `App.tsx` and `useVoiceChat` consume this hook instead of talking to `history.ts` directly, so the storage shape can change without touching `App.tsx` call sites.
- **useVoiceChat extension**: gains an `autoSpeak: boolean` option (Requirement 79.6) and, instead of writing into its own in-memory turn list only, calls an injected `onTurnComplete(turn)` callback that `App.tsx` wires to `appendTurn`. The hook captures the active conversation id at turn start (a ref read once per `askTyped`/mic submission) and uses that captured id for the eventual `appendTurn` call, not whatever conversation is active when the response arrives (Requirement 78.24).
- **History_Panel (`src/components/HistoryPanel.tsx`, new)**: a slide-over panel rendered inside the transcript area on desktop and a full drawer below 899px, reusing the Phase 12/13 drawer focus-trap pattern already used by `CommitDrawer.tsx`.
- **Motion_System**: a `motion.css` partial (or a `motion` section inside `style.css`) defining the Design_Tokens from Requirement 76.1, plus a small `useEntranceOnce` hook that reads/writes an in-memory (not persisted) "has this mount already animated" flag so a rerender of the same mount never re-triggers the workspace entrance, and a `data-turn-origin="new" | "restored"` attribute set by `App.tsx` when rendering a turn, which CSS keys the new-message reveal off of.
- **Copy Answer / Evidence_Summary**: pure functions in `src/lib/answerFormat.ts` (new) that take a turn's answer, citations, claim bases and unknowns and produce the clipboard text and the Evidence_Summary count; `App.tsx` wires them to the Copy Answer button and an `aria-live` region.

### Components and Interfaces

- `src/lib/history.ts`
  - `HistoryStore` is not a class; it is a module of pure functions plus a small localStorage read/write wrapper, matching the existing style of `storage.ts`.
  - `loadIndex(): HistoryIndex` reads and validates `gitkin.history.v1`; discards and logs (not throws) on shape failure per record, matching Requirement 78.6.
  - `saveIndex(index: HistoryIndex): void` writes with the quota-retry behavior in Requirement 78.5.
  - `migrateLegacyTurns(repoId: string): Conversation | null` reads `gitkin.turns.<repoId>` sessionStorage (via the existing `storage.ts` reader, not a duplicate), and if present and not already migrated, builds one Conversation and records a `migrated` flag in the index so it runs at most once per `repo_id`. It does not delete the legacy sessionStorage key, so the existing sessionStorage-based tests and behavior are unaffected; the legacy key simply becomes unused going forward for repos that have migrated.
  - `createConversation`, `renameConversation`, `deleteConversation`, `appendTurn`, `setActiveConversationId`, `getActiveConversationId`, `listConversations(repoId)`, `evictIfNeeded(repoId)`, `generateTitle(firstUserQuestion: string | undefined): string`.
  - `evictIfNeeded` enforces the 30-Conversation and 50-turn bounds by least-recently-updated (`updatedAt`) eviction, run after every `appendTurn` and `createConversation`.
- **Data key choice**: one key `gitkin.history.v1` holding `{ version: 1, repos: { [repoId]: { conversations: Conversation[], activeConversationId: string | null, migrated: boolean } } }`. A single key (rather than per-repo keys) keeps quota accounting and the retry-once-on-`QuotaExceededError` rule in Requirement 78.5 simple: eviction only has to look at one parsed object. IndexedDB is not used; the data is small, synchronous access simplifies the hook, and the existing codebase has no IndexedDB dependency to justify adding one.
- `src/hooks/useConversationHistory.ts`: thin reactive wrapper around `history.ts`, re-reading the index on its own mutations (no cross-tab sync is required by the requirements).
- `src/components/HistoryPanel.tsx`: props `{ repoId, onSelect, onClose, isOpen }`; renders grouped sections (Today/Yesterday/Earlier) computed from `updatedAt` against the client clock, a filter input, and per-item rename (inline `<input>`) and delete (confirm-then-remove) controls.
- `src/App.tsx` changes: renders `HistoryPanel`, derives `repoRevision` for the active repo from the existing ingest/status response's commit count, passes `data-turn-origin` on each rendered turn, renders the Voice_Replies_Toggle near the existing Replay control, renders Copy Answer and the Evidence_Summary, and renders the "Saved answer · <date>" marker and the "Repository has changed since this answer" notice for restored turns per Requirement 78.20-21.
- `src/components/Timeline.tsx`: the commit subject becomes reachable to assistive technology via `aria-describedby` pointing at a visually-hidden (not `aria-hidden`) element holding the subject, or by folding the subject into the item's `aria-label`; whichever is chosen keeps every currently-asserted aria-label text, or the test asserting it is updated in the same task alongside a documented reason.

### Data Models

```ts
// src/lib/history.ts
interface Conversation {
  id: string;            // random, e.g. crypto.randomUUID()
  repoId: string;
  title: string;
  createdAt: number;     // epoch ms
  updatedAt: number;     // epoch ms, bumped on every appendTurn/rename
  turns: StoredTurn[];   // reuses the existing shape from storage.ts, no audio
  repoRevision?: number; // commit_count at last save, if known
}

interface RepoHistory {
  conversations: Conversation[];
  activeConversationId: string | null;
  migrated: boolean;
}

interface HistoryIndex {
  version: 1;
  repos: Record<string /* repoId */, RepoHistory>;
}
```

No backend data model changes. No new route, response field or header. `gitkin.activeRepo` and `gitkin.prefs.voiceReplies` (new, boolean, Requirement 79.1) are the only other localStorage keys this phase adds or touches besides `gitkin.history.v1`.

### Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

#### Prework summary

Acceptance criteria in Requirements 78 (History_Store logic), 79 (Voice_Replies_Toggle persistence), and 80 (Copy Answer / Evidence_Summary formatting) describe pure functions over structured data with a wide input space, so they are property-testable. Acceptance criteria in Requirements 75-77 and 81-82 describe CSS, DOM rendering and browser focus/animation behavior with no meaningful universal-quantification statement, so they are classified not-testable-as-property and are covered by example-based and Chromium checks instead. The full criterion-by-criterion classification was recorded via the prework tool before writing the properties below; the properties were then reviewed for redundancy (for example, the per-`repo_id` isolation criterion and the same-display-name isolation criterion are combined into one property, and the 30-Conversation and 50-turn bounds are expressed as two properties because they bound different dimensions and use different test data shapes).

### Property 40: Conversation bound enforcement

*For any* sequence of `createConversation` calls for one `repo_id` that exceeds 30 Conversations, the History_Store SHALL retain at most 30 Conversations for that `repo_id`, and the retained set SHALL exclude the least-recently-updated Conversations evicted to make room.

**Validates: Requirements 78.3**

### Property 41: Turn bound enforcement

*For any* sequence of `appendTurn` calls to one Conversation that exceeds 50 turns, the History_Store SHALL retain at most 50 turns on that Conversation, with the oldest turns evicted first.

**Validates: Requirements 78.4**

### Property 42: Per-repository isolation

*For all* pairs of `repo_id` values, including two distinct `repo_id` values that share the same display name, a Conversation created for one `repo_id` SHALL never appear in `listConversations` for the other `repo_id`.

**Validates: Requirements 78.1, 78.25**

### Property 43: Malformed data is discarded without data loss to valid records

*For any* `HistoryIndex` composed of a mix of shape-valid and shape-invalid Conversation records, loading the index SHALL retain every shape-valid record and SHALL discard every shape-invalid record, with no shape-valid record altered.

**Validates: Requirements 78.6**

### Property 44: Quota failure degrades without throwing

*For any* sequence of writes where the underlying storage write throws `QuotaExceededError` on the first attempt and succeeds on the second, the History_Store SHALL evict the least-recently-updated Conversation across all repositories, retry exactly once, and SHALL complete without throwing; *for any* sequence where both attempts throw, the History_Store SHALL discard the write and SHALL complete without throwing.

**Validates: Requirements 78.5**

### Property 45: Title generation is deterministic and bounded

*For any* string used as the first user question, `generateTitle` SHALL return "New conversation" when no question is given, and otherwise SHALL return a trimmed string with internal whitespace collapsed, at most 60 characters followed by an ellipsis when the collapsed input exceeds that length, and the same input SHALL always produce the same output.

**Validates: Requirements 78.9**

### Property 46: Legacy turn migration is a lossless, idempotent round trip

*For any* valid legacy `gitkin.turns.<repoId>` sessionStorage record for a `repo_id` with no prior migration, migrating it SHALL produce one Conversation whose `turns` are equal to the legacy record's turns, and running migration again for the same `repo_id` SHALL NOT create a second migrated Conversation.

**Validates: Requirements 78.7**

### Property 47: Active-turn capture survives a conversation switch

*For any* sequence where a turn is started against Conversation A and the active Conversation is changed to B before the turn resolves, the completed turn SHALL be appended to Conversation A, and Conversation B's turn list SHALL be unchanged by that completion.

**Validates: Requirements 78.23, 78.24**

### Property 48: Voice Replies preference round-trips

*For any* boolean value written to the Voice_Replies_Toggle preference, reading the preference back (including after a simulated reload that re-parses localStorage) SHALL return the same boolean, and an absent or malformed stored value SHALL read back as the default `true`.

**Validates: Requirements 79.1**

### Property 49: Copy Answer text contains every evidence element

*For any* turn with an answer, zero or more citations with short SHAs and optional subjects, claim bases and unknowns, the text produced for Copy Answer SHALL contain the answer text, every cited short SHA, every available subject, every claim's documented-or-inferred basis, and every listed unknown.

**Validates: Requirements 80.2**

### Property 50: Evidence summary count matches unique verified citations

*For any* list of citations attached to an answer, including lists with duplicate commit SHAs, the Evidence_Summary count SHALL equal the number of distinct SHAs in that list.

**Validates: Requirements 80.4**

### Error Handling

- `localStorage.setItem` throwing `QuotaExceededError` on `gitkin.history.v1`: handled by Property 44's evict-and-retry-once rule; final failure shows one notice ("Couldn't save this conversation locally.") through the existing `notice` mechanism in `useVoiceChat`, and the in-memory Conversation state is kept so the current session is not disrupted.
- Malformed or pre-Phase-14 `gitkin.history.v1` content (wrong version, wrong shape): treated as absent; the History_Store starts empty for the affected repo and does not throw.
- `GET /repos` unreachable while computing `repoRevision` for the "Repository has changed since this answer" check: the check is skipped for that render and no error is surfaced, since this is a passive comparison, not a user-initiated action.
- `getCommit` 404 for a citation inside a restored Conversation: the Commit Drawer shows "Evidence unavailable for this commit" instead of throwing or showing a blank drawer (Requirement 78.19).
- A rename or delete racing a concurrent `appendTurn` for the same Conversation (rapid interaction): `appendTurn` always re-reads the current index before writing, so a delete that completes first results in `appendTurn` recreating the Conversation as new rather than throwing or silently dropping the turn.

### Testing Strategy

- **Property-based tests** (fast-check, matching the existing frontend convention in `storage.test.ts`'s Properties 14-17): Properties 40-50 above, each tagged `// Feature: necrocommit, Property <N>: <text>`, each run with the project's existing fast-check iteration count (minimum 100 runs), added to `src/lib/history.test.ts` and `src/lib/answerFormat.test.ts`.
- **Unit and Testing Library tests**: HistoryPanel grouping/empty-state/rename/delete/keyboard navigation and focus trap; `useConversationHistory` wiring; the Voice_Replies_Toggle's switch semantics, default-on behavior, and stopping playback on toggle-off; the "Saved answer" marker and "Repository has changed" notice rendering; Timeline accessible-name/`aria-describedby` assertions; `useEntranceOnce` firing once per mount and not on rerender; `data-turn-origin` gating the new-message reveal; `prefers-reduced-motion` disabling the Motion_System via a matchMedia mock; StatusIndicator no longer rendering an idle mic icon; the "02" badge removal; the contrast test continuing to pass.
- **Chromium UI checks** (`npm run test:ui`, extending `frontend/e2e/ui/`): open/close the History_Panel, create/rename/delete a Conversation, restore a Conversation and confirm zero network calls beyond `getCommit` for a citation click, toggle Voice Replies and confirm no `/tts/stream` call while off, Copy Answer and confirm the `aria-live` confirmation, and a sweep of the five viewports in Requirement 82.1 plus an automated accessibility scan (axe), all against the existing fully-mocked `/api/*` harness.
- **Baselines**: 565 backend tests (unchanged, no backend code in this phase), 244 frontend tests in 25 files, 6 Chromium audio e2e scenarios, 30 Chromium UI checks, build passing. The release-tooling task reports observed counts against these baselines and reports the before/after production bundle size. Results are single runs on one machine and day.

### Phase 14 as implemented: deviations from this design (task 87)

- **One storage key.** The History_Store uses the single key `gitkin.history.v1`, holding all repositories grouped by `repo_id`, instead of one key per repository.
- **Empty conversations are hidden.** A conversation with no turns (for example right after New chat) is not listed in the History_Panel. It is saved once its first turn completes.
- **Stale responses are dropped.** An answer that arrives after the user switched conversation, started a new chat or changed repository is discarded and is not appended to any conversation.
- **No exit animations.** The Motion_System animates entrances and new-turn reveals only. Closing the History_Panel, a drawer or a message has no exit animation.
- **Button name.** The history trigger is named "History" (not "Conversation history"). The panel is a region named "Saved conversations" on desktop and a modal dialog with the same name below 900 px.
- **Delete announcement.** The panel carries a persistent polite live region. The delete prompt is `role="alert"` and a confirmed delete announces "Deleted conversation: <title>".
- **Copy confirmation placement.** The "Copied" text is positioned out of flow beside the action buttons so it causes no layout shift.
- **Measured results (single run, one machine and day):** backend 565 passed, frontend 362 in 36 files, 6 Chromium audio e2e scenarios, 110 Chromium UI checks, JS bundle 211.48 kB against 190.5 kB (+11.0%).

## Phase 15: GitKin marketing site, The Living Memory of Code

### Overview

Phase 15 adds `site/`, a standalone static marketing site for GitKin. It is one long scroll-driven page in five Chapters. A single fixed canvas draws thousands of particles that morph between Formations as the visitor scrolls, and GSAP ScrollTrigger drives word-level text reveals, SVG path drawing and the product Showcase. The Site shares no code, build or runtime with `frontend/` and `backend/`, which stay frozen at commit `1b17245`. It makes no backend call and no inference call, and it deploys from a static `dist/` on GitHub Pages, Netlify or Vercel.

Design decisions:

- **Vanilla TypeScript, no framework.** The page is one document with scroll scenes, not an application with state. Vanilla TypeScript plus Vite is the lightest option and keeps the JavaScript budget for three.js. Semantic HTML is authored statically in `index.html`, so it is complete without JavaScript.
- **three.js points with custom shaders, loaded by dynamic import.** One `THREE.Points` draw call renders thousands of particles. Morphing happens in the vertex shader from two position attributes and a `uMorph` uniform, so the CPU does not rewrite buffers on each frame. A Canvas2D renderer implements the same interface as the fallback.
- **GSAP 3.13+ with ScrollTrigger.** GSAP became free for all uses, including former Club plugins such as SplitText, from 3.13 under its standard "no charge" license. Task 88 verified this: `gsap@3.15.1` ships under the GSAP Standard "no charge" license (effective 30 April 2025), which allows commercial use of all plugins, and `three@0.187.0` is MIT. Sources are recorded in `site/LICENSES.md`. The Site uses ScrollTrigger and, where it helps, SplitText; a hand-written word splitter is the fallback and is the version unit-tested.
- **Native scroll only.** No Lenis and no wheel interception. Pinning uses ScrollTrigger `pin` or CSS `position: sticky`.
- **Progressive enhancement.** All copy is in the HTML. A `js` class on `<html>`, set by an inline script, enables the dim initial state. Without JavaScript the text keeps its pearl colour.

#### Phase 15 fact sheet (the only capabilities the Site may state)

- Voice or typed questions about a git repository's history.
- Answers cite commits; the server verifies SHAs, quotes and numbers, drops unverified claims and refuses when nothing survives.
- Documented, inferred and unknown distinctions; chronological timelines with stage badges; the Commit Forensics drawer with highlighted diff lines.
- Per-repository isolation with a separate ChromaDB collection per repository; local MiniLM embeddings.
- Free provider chain: Groq gpt-oss-120b, then Cloudflare Workers AI gpt-oss-120b, then Groq gpt-oss-20b; quota-aware cooldowns; a clean 429 or 503 instead of a fabricated answer.
- Whisper speech-to-text via Groq; edge-tts voice.
- Repository-scoped conversation history in browser localStorage; the Voice replies toggle; Copy answer; the evidence summary.
- Measured figures from the README: 565 backend tests, 362 frontend tests, 6 Chromium audio tests, 110 Chromium UI checks, a sustained run of 22/22 and judge sessions of 16/18, all single samples on one machine and day.
- Built with Kiro: spec-driven development, steering files and hooks.
- Data disclosure: Groq and Cloudflare receive the question plus retrieved excerpts, edge-tts receives answer text, embeddings run locally.

### Architecture

```mermaid
flowchart TD
    HTML[index.html: semantic chapters, nav, footer] --> Boot[main.ts bootstrap]
    Boot --> Motion{Reduced_Motion_Mode?}
    Motion -- yes --> Static[Static composition, all text visible]
    Motion -- no --> Tier[tier.ts selects Device_Tier]
    Tier --> Engine[engine/index.ts dynamic import of three]
    Engine -- WebGL fails --> C2D[Canvas2D renderer]
    C2D -- fails --> SVG[Static SVG composition]
    Boot --> Scenes[scenes/*.ts: GSAP ScrollTrigger]
    Scenes -- Morph_Progress --> Engine
    Scenes --> Words[words.ts: word Reveal]
    Scenes --> Draw[SVG path drawing]
    Scenes --> Show[Showcase frame and captions]
```

Directory layout (all under `site/`):

- `package.json`, `vite.config.ts`, `tsconfig.json`, `vitest.config.ts`, `playwright.config.ts`, `.env.example`, `DEPLOY.md`, `LICENSES.md`
- `index.html`: semantic landmarks, skip link, five Chapters, How It Works, features, credibility, Kiro, footer
- `public/`: logo SVGs copied from `frontend/public/`, `favicon`, `og.png`, `shots/` optimized screenshots
- `src/styles/`: `tokens.css`, `base.css`, `chapters.css`, `showcase.css`
- `src/lib/`: `tier.ts`, `motion.ts`, `words.ts`, `appUrl.ts`, `progress.ts`
- `src/engine/`: `formations.ts`, `morph.ts`, `renderer-three.ts`, `renderer-canvas2d.ts`, `renderer-static.ts`, `index.ts`
- `src/scenes/`: `hero.ts`, `memory.ts`, `forgotten.ts`, `conversation.ts`, `evidence.ts`, `kin.ts`, `showcase.ts`, `voiceVisual.ts`
- `tests/unit/` (Vitest) and `tests/e2e/` (Playwright)

Chapter-to-Formation map:

| Chapter | Formation | Scroll behaviour |
|---|---|---|
| Hero and 01 The Memory | `constellation` | orbital drift, parallax, cursor field |
| 02 The Forgotten Context | `constellation` dimmed | pinned editorial type, word Reveal |
| 03 The Conversation | `waveform` | morph from constellation by Morph_Progress |
| 04 The Evidence | `branches` | morph to branches and nodes, SVG drawing, evidence chain |
| 05 Meet Kin | `frame` | morph to the product frame, then Showcase |

### Components and Interfaces

```ts
// engine/formations.ts
export type FormationName = "constellation" | "waveform" | "branches" | "frame";
export interface Formation { name: FormationName; positions: Float32Array; } // length = 3 * count
export function generateFormation(name: FormationName, count: number, seed: number): Formation;

// engine/morph.ts
export function morph(a: Float32Array, b: Float32Array, t: number): Float32Array; // t clamped to [0, 1]
export function morphProgress(scrollY: number, start: number, end: number): number;

// lib/tier.ts
export type DeviceTier = "high" | "medium" | "low" | "minimal";
export interface DeviceSignals { cores?: number; memoryGb?: number; width: number; height: number; dpr: number; }
export interface TierConfig { tier: DeviceTier; particles: number; dprCap: number; }
export function selectTier(s: DeviceSignals): TierConfig;

// lib/motion.ts
export interface MotionPlan { scrub: boolean; drift: boolean; pointerField: boolean; words: "animated" | "static"; }
export function planMotion(reduced: boolean): MotionPlan;

// lib/words.ts
export function splitWords(text: string): string[];
export function wordOpacity(progress: number, index: number, total: number): number; // monotonic, clamped to [0, 1]

// lib/appUrl.ts
export function resolveAppUrl(env: string | undefined): string; // blank or invalid gives http://localhost:5173

// engine/index.ts
export interface ParticleRenderer {
  setFormations(from: FormationName, to: FormationName): void;
  setMorph(t: number): void;
  setPointer(x: number, y: number): void;
  start(): void; pause(): void; resize(w: number, h: number, dpr: number): void; dispose(): void;
}
export async function createRenderer(canvas: HTMLCanvasElement, cfg: TierConfig): Promise<ParticleRenderer>;
```

Behavioural notes:

- `createRenderer` tries three.js (dynamic import), then Canvas2D, then returns a static renderer that draws a precomputed SVG composition. An `IntersectionObserver` and `visibilitychange` call `pause()` and `start()`.
- Formations are deterministic for a given `(name, count, seed)`, generated with a seeded PRNG, so tests and screenshots are repeatable. The `constellation` and `branches` generators place clustered nodes joined by sampled edge points to form branch and merge shapes.
- `selectTier` gives desktop tiers between 1,500 and 6,000 particles, about 800 on `minimal`, and caps DPR at 2 (`high`, `medium`) or 1.5 (`low`, `minimal`).
- Scenes create ScrollTriggers with `scrub`, and each trigger calls `renderer.setMorph`. When `planMotion(true)` is in effect no ScrollTrigger is created, the renderer draws one frame of the constellation and the page shows all text.
- Navigation links use anchors. The click handler calls `scrollIntoView` for native smooth behaviour only when motion is allowed, then focuses the target section with `tabindex="-1"`.
- Voice_Companion_Visual is a small canvas or SVG with `aria-hidden="true"`, animated by CSS and a timer loop across the four states, with no audio and no `getUserMedia` call.
- Brand: tokens `--obsidian: #0D0B14`, `--lavender: #A18AE2`, `--pearl: #F5F5F7`. The logo SVGs are used unchanged and no `filter`, glow or shadow is applied to them. Atmospheric lighting exists only inside the particle shader and background gradients.

### Data Models

- `DeviceSignals` and `TierConfig` as above.
- `Formation`: `positions` is a `Float32Array` of `3 * count` values in a normalised scene space of roughly -1 to 1 per axis. A second per-particle attribute holds node weight, used by the shader for size.
- `MotionPlan` as above.
- Chapter content is static HTML. Showcase captions are a typed array `{ id, title, body, shot, alt }` in `src/scenes/showcase.ts`.
- Environment: `VITE_APP_URL` (string, optional) and `VITE_BASE` (string, optional, default `./`).

### Implementation notes and deviations

- No blur on the Ch02 words: they use opacity and transform only.
- Ch02 words rest at opacity 0.55 and brighten as the scroll reaches them.
- GSAP and ScrollTrigger are not loaded under reduced motion; the page shows static content and one static particle frame.
- The fixed particle stage fades out after Ch05 so the later sections read on a plain background.
- System fonts only; no web font is downloaded.

### Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Property-based testing applies to the pure logic only: formation generation, morphing, tier selection, motion planning, word splitting and URL resolution. It does not apply to rendering, layout, GSAP scenes or the Playwright checks, which use example-based and browser tests.

### Property 51: Formations are deterministic, fixed-length and finite

*For any* formation name, particle count from 1 to 6,000 and integer seed, `generateFormation` SHALL return a `positions` array of exactly `3 * count` finite numbers within the scene bounds, and calling it twice with the same arguments SHALL return equal arrays.

**Validates: Requirements 86.5, 88.10**

### Property 52: Morph interpolation is bounded and keeps length

*For any* two formation arrays of equal length and any `t`, including values outside 0 to 1, `morph(a, b, t)` SHALL return an array of the same length with finite values, SHALL equal `a` at `t <= 0` and `b` at `t >= 1`, and SHALL place each coordinate between the corresponding coordinates of `a` and `b`.

**Validates: Requirements 88.9, 88.10**

### Property 53: Scroll progress is clamped and monotonic

*For any* `scrollY`, `start` and `end` with `start < end`, `morphProgress` SHALL return a value in 0 to 1, and for any `y1 <= y2` SHALL return a value for `y1` less than or equal to the value for `y2`.

**Validates: Requirements 88.4, 88.5, 89.1**

### Property 54: Device tier respects particle and DPR bounds

*For any* combination of `hardwareConcurrency`, `deviceMemory` (including absent values), viewport size and device pixel ratio, `selectTier` SHALL return a tier whose particle count is within that tier's range (1,500 to 6,000 for desktop tiers, about 800 for `minimal`), whose `dprCap` is at most 2 (at most 1.5 for `low` and `minimal`), and a viewport narrower than 768 px SHALL never select a desktop tier. Reducing cores or memory while holding other signals fixed SHALL never raise the particle count.

**Validates: Requirements 92.1, 92.2**

### Property 55: Reduced motion disables all scrubbed motion

*For any* reduced-motion flag, `planMotion(true)` SHALL return `scrub`, `drift` and `pointerField` all false and `words` equal to `"static"`, and `planMotion(false)` SHALL enable all of them.

**Validates: Requirements 87.4, 92.5**

### Property 56: Word splitting preserves the text

*For any* string, joining the output of `splitWords` with single spaces SHALL equal the input after whitespace normalisation, and `wordOpacity` SHALL return a value in 0 to 1 that does not decrease as progress increases and does not increase as word index increases.

**Validates: Requirements 87.1, 87.6**

### Property 57: App URL resolution

*For any* string or undefined value of `VITE_APP_URL`, `resolveAppUrl` SHALL return the trimmed value WHEN it is a non-empty valid http or https URL, and SHALL return `http://localhost:5173` otherwise.

**Validates: Requirements 85.7**

### Error Handling

- WebGL context creation or shader compile failure: caught in `createRenderer`, logged at debug level only, then Canvas2D is used; a Canvas2D failure leaves the static SVG composition. No visible error is shown and no console error is emitted.
- WebGL context loss: the renderer pauses and switches to Canvas2D.
- Dynamic import of three.js fails (offline or blocked): the static composition is shown and all text remains visible.
- GSAP or ScrollTrigger throws during setup: the bootstrap catches it, removes the `js` class so text returns to full visibility, and the page stays readable.
- `VITE_APP_URL` blank or invalid: `resolveAppUrl` returns the default.
- A missing screenshot file fails the build check in the Playwright suite, since each `<img>` has fixed dimensions and a text alternative.

### Testing Strategy

- **Property-based tests** (Vitest with fast-check, matching the frontend convention; at least 100 runs each): Properties 51 to 57, each tagged `// Feature: necrocommit, Property <N>: <text>`, each implemented as one test, in `site/tests/unit/`.
- **Unit tests**: tier selection examples (a 16-core desktop, an 8 GB tablet, a 4-core phone), `planMotion`, `splitWords` on punctuation and Unicode, and renderer fallback order using mocked WebGL and Canvas2D failure.
- **Playwright** (`site/tests/e2e/`, Chromium, projects at 1440x900, 1920x1080 and 390x844): no console error, canvas non-blank pixels, text visible with JavaScript disabled and with `reducedMotion: reduce`, the Launch link equals `VITE_APP_URL`, no horizontal overflow, an axe scan with 0 serious or critical issues, full-page and per-Chapter screenshots, and a scripted scroll video on desktop.
- **Isolation check**: `git diff --stat` against `1b17245` for `frontend/` and `backend/` shows no change, then the frontend `npm test` and `npm run build` run once against the baselines of 362 tests in 36 files and a passing build.
- **Bundle budget**: initial JavaScript at or below about 250 kB gzip including three.js, measured from `dist/` and reported; lazy chunks are reported separately.
- All results are single runs on one machine and day, and are not guarantees. No live inference is performed in this phase.

## Phase 16: Marketing site defect correction (targeted, site/ only)

### Overview

Phase 16 fixes defects in `site/` found in a real Chrome browser. The app (`frontend/`, `backend/`) stays frozen at `1b17245`; the site baseline is `19403e7`. No redesign and no new library unless strictly needed.

### Root cause and design decisions

- **Stage lifecycle.** `fadeAfterScenes()` in `site/src/scenes/driver.ts` sets `#stage` opacity only inside the progress ScrollTrigger's `onUpdate` and `onToggle`. That trigger ends at Chapter 05 "bottom bottom", so after a fast scroll, scrollbar drag, anchor jump, fragment reload or resize past the end, no callback fires and the opacity stays stale. The fix replaces that callback-held state with a pure function, `stageVisibility(scrollY, viewport, boxes)`, in a new `site/src/scenes/stageVisibility.ts`. It returns `{ opacity, active }`. A single `syncStage()` in the driver calls it on scroll, `ScrollTrigger.refresh`, resize, load, hashchange and `pageshow`, writes opacity and `visibility`, and calls `field.setActive(active)` so the render loop pauses while hidden and resumes on return. Both renderers go through `field.setActive`, so WebGL and Canvas2D behave the same. Formation progress is derived from the scroll position, so reverse scroll restores the right Formation. Reduced-motion, static and no-JS paths do not call `syncStage` and stay unchanged.
- **Showcase.** Each step gets a rest state with no mask. Masks apply only during the transition. Step scroll distance grows enough to reach rest. The frame is positioned from the screenshot's measured box, and screenshots grow with the aspect ratio kept and lighter overlays.
- **Connector.** The path is computed from measured boxes: start at the quote-highlight boundary or card edge, route through the gap between text rectangles, end on the target node. It recomputes on resize and refresh. The mobile card gap shrinks.
- **Anchors.** `scroll-margin-top` equals Header_Height (a CSS variable set from the measured header). For pinned sections, a small click and load handler computes the landing `scrollY` from the ScrollTrigger pin start, and then uses native `window.scrollTo`. A fragment reload runs the same handler after the first refresh. The mobile menu is checked and fixed where broken.
- **CTA, footer and claims.** The header, hero, closing and footer follow Requirement 97. The footer gets a compact layout and the Data & Privacy `<details>` with all disclosures. A copy audit replaces the claims in Requirement 97.7 to 97.11, and the evidence source files are `backend/tests/eval/results/phase11_judge_sessions*.md` and `phase11_sustained_chain.md`. Publicly hosted visitors are told that GitKin needs a local install with their own free API keys.
- **Finishing.** Lower particle colour or alpha where clusters sit under text, shorter pin distances and tighter spacing. No new effects.

### Error Handling

- If a section box is missing at sync time, `stageVisibility` treats the Stage as hidden and inactive, so no stale particles show.
- If the pin start is unavailable, the anchor handler falls back to the native target position with `scroll-margin-top`.

### Testing Strategy

PBT applies only to the pure `stageVisibility` function.

- **Property-based tests** (Vitest with fast-check, at least 100 runs, tagged `// Feature: necrocommit, Property <N>: <text>`), in `site/tests/unit/`.
- **Playwright** (Chromium): the lifecycle, showcase, connector and anchor assertions of Requirement 99, a copy check for the claims, screenshots at six viewports, an axe scan and one desktop recording. Software rendering in the capture environment is reported as a limitation.
- **Isolation check**: `git diff --stat` against `1b17245` for `frontend/` and `backend/` shows no change.
- Results are single runs on one machine and day, and are not guarantees.

### Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 58: Stage visibility is bounded and deterministic

*For any* scroll position, viewport and section boxes, `stageVisibility` SHALL return an opacity between 0 and 1, and SHALL return an identical result when called twice with the same inputs.

**Validates: Requirements 94.1, 94.9**

### Property 59: Post-narrative scroll hides the Stage

*For any* scroll position at or beyond the point where How It Works becomes readable, and *for any* viewport and section boxes, `stageVisibility` SHALL return opacity 0 and an inactive flag.

**Validates: Requirements 94.3, 94.4, 94.5**

### Phase 16 implementation notes

- **Confirmed root causes.** (1) The Stage fade ran only inside the progress ScrollTrigger's `onUpdate`, so a fast scroll or a jump past the end skipped the final callback and left particles visible. (2) With reduced motion the fade was never registered, so the static frame stayed behind the later sections. (3) The render loop kept running while the Stage was invisible; `field.setActive(false)` now pauses it and `running` is exposed for tests. (4) Anchor targets were measured before ScrollTrigger inserted the pin spacers, so `#how`, `#features` and `#engineering` landed at the wrong offset. (5) Smooth CSS `scroll-behavior` carried the page past the target after an anchor jump; anchors now use native instant scrolling plus a pin-start-aware correction.
- **Stage visibility.** Visibility is derived from scroll position by the pure `stageVisibility` and applied by `syncStage()` on scroll, refresh, resize, load, hashchange and `pageshow`, so no callback has to fire for the state to be right.
- **Showcase rest ratio.** Each Meet Kin step enters for 1.5 and rests for 1.2 timeline units, so a step is at rest for 1.2 / 2.7 = 44% of its scroll distance. Masks apply only during the enter.
- **Connector routing.** The Chapter 04 connector leaves the card's right edge at the quote highlight's height and ends at the target node. It is a cubic that leaves horizontally, so it stays right of the card text. If the node is not clearly right of the card, it exits right, rises past the card, then crosses. It is recomputed on resize and refresh.
- **16:9 layout easing.** From 16:10 (aspect 1.6) to 16:9 (about 1.78), `groupLayout` eases the group narrower (0.58 to 0.53 of half width) and further right (0.37 to 0.405). This keeps the Chapter 04 lanes clear of the evidence card at 1536 to 1920 wide.
- **Shader alpha caps.** The WebGL fragment alpha is capped at 0.7, the base alpha range drops from 0.42 to 0.95 to 0.38 to 0.72, the halo term from 0.35 to 0.25, and node point size growth from 1.0 to 0.75. This tones down clusters under text without adding effects.
- **Limits.** Results are single runs on one machine under software rendering. The desktop recording was cut short by frame drops (about 34 s of video for a 51 s run) and does not reach How It Works.

## Phase 17: Secure hosted demo (single Render Free Docker service)

### Overview

Phase 17 adds an opt-in `DEMO_MODE` and a deployment package. One Docker service on Render Free runs one uvicorn worker. `backend/serve.py` defines a Root_App that serves `/api/healthz`, mounts the existing `main.app` at `/api`, and serves `frontend/dist` with an SPA fallback. The browser calls relative `/api/*` URLs, so the Session_Cookie travels same-origin and audio streaming needs no change. With `DEMO_MODE` off, behaviour matches `1b17245`. The scope is new backend modules, `serve.py`, the build tool, deployment files and a small frontend gate. No file in `backend/chroma_data/` is touched.

### Architecture

```mermaid
flowchart LR
  B[Browser] -->|/api/*| R[Root_App serve.py]
  B -->|other GET| S[Static dist + SPA fallback]
  R --> H[/api/healthz]
  R --> M[Demo middleware: body cap, origin check, auth, limiter]
  M --> A[Existing main.app]
  A --> D[(Demo_Store + Manifest)]
  A --> P[Groq / Cloudflare chain]
```

Request order inside the mount: body-size cap, Origin check on state-changing methods, session verification, route guard (ingest, delete, repo allowlist), limiter, route. `/api/healthz`, `/api/demo/login` and `/api/demo/status` skip the session check. Any middleware error denies the request.

### Components and Interfaces

- **`backend/demo/config.py`**: reads `DEMO_MODE`, `DEMO_STORE_DIR`, `DEMO_PASSWORD`, `DEMO_SESSION_SECRET`, `DEMO_PUBLIC_ORIGIN`, `DEMO_TRUST_PROXY`, quota variables. `validate()` returns the first failure. In demo mode, a failure puts the service in a not-ready state: `/api/healthz` returns 503 `{ready:false}` and every other `/api` route returns 503. The process stays up so Render's health check reports the reason class without secrets.
- **`backend/demo/auth.py`**: session token is `base64url(payload).HMAC-SHA256`, payload holds a random session id and expiry. Verification uses `hmac.compare_digest` and rejects expired or malformed tokens. Login throttling keeps a per-Client_Key deque of failures (5 per 15 minutes) and a global counter.
- **`backend/demo/limits.py`**: in-memory sliding windows and daily budgets (UTC day), per session, per Client_Key and global; two `asyncio.Semaphore` pairs (LLM, STT/TTS) acquired without waiting, so a full pool gives 503 with Retry-After. A body-cap ASGI wrapper checks Content-Length and counts streamed bytes. Defaults: question 500 chars, audio 2 MB, TTS 1500 chars, 110 questions per day. Capacity basis: about 3.1K tokens per question, Groq `gpt-oss-120b` at about 200K tokens per day, Cloudflare at about 130 to 143 neurons per answer from 10,000, so about 150 answers per day, minus a margin for maintainer testing.
- **Client IP**: with `DEMO_TRUST_PROXY` on, take the `X-Forwarded-For` entry Render documents as the client (Render states it sets the first entry to the real client IP; task 102 re-checks the current docs before coding). Authenticated limits use the session id first, and the IP limit is a second bound. Counters reset on restart.
- **Repo guard**: a dependency applied to `/repos`, `/rag/answer`, `/repos/{id}/commits/{sha}` and the turn routes. `repo_id` must equal the Manifest `repo_id`, else 404. A response scrubber removes path fields from repo summaries.
- **TurnStore**: the record gains an optional `session_id`. In demo mode lookups require a match and return 404 otherwise. Local mode ignores the field.
- **`backend/tools/build_demo_store.py`**: clone, `git rev-parse HEAD` equals the pinned SHA, run the existing ingest into `DEMO_STORE_DIR`, write `manifest.json`, re-open the store and compare counts. The ONNX model is fetched once into a cache directory set through an environment variable (the chromadb cache path is identified in task 103), and the runtime image carries it.
- **`backend/serve.py`**: mounts the existing app and confirms its startup runs under the mount. The mounted app's `main.py` creates its `PersistentClient` at import, so demo mode must select the Demo_Store before import; task 103 resolves this by setting the persist directory from the demo configuration at import time.
- **Frontend**: `demoStatus.ts` calls `/api/demo/status` once. A `PasswordGate` component and a demo banner are added; ingest, change-repository and delete controls are hidden in demo mode. 429 and 503 map to quota and busy messages using Retry-After.
- **Deployment files**: three-stage `Dockerfile`, `.dockerignore`, `render.yaml`, `DEPLOY_RENDER.md`, `backend/requirements-runtime.txt`.

### Data Models

- **Manifest**: `{repo_url, sha, license, commit_count, chunk_count, repo_id, embedding_model}`.
- **Session token payload**: `{sid, exp}`.
- **Status response**: `{demo: bool, authenticated: bool, repo?: {repo_id, name, sha, commit_count}}`.
- **Limit error body**: `{error, retry_after_s}` with a Retry-After header.

### Error Handling

| Condition | Status |
|---|---|
| Missing or invalid demo config or manifest mismatch | 503 not-ready, API refuses |
| No or invalid session | 401 |
| Bad Origin on a state-changing request | 403 |
| Ingest or delete in demo mode | 403 |
| Other `repo_id`, other session's turn, unknown `/api` path | 404 JSON |
| Oversize body, audio, question or TTS text | 413 |
| Rate or budget exceeded, login throttle | 429 with Retry-After |
| Concurrency pool full | 503 with Retry-After |

Responses and logs never include the password, secret, session token, paths or prompts.

### Testing Strategy

Property-based testing applies only to the token and limiter logic, and tests use hypothesis for these:

- A signed token verifies; any single-byte change or expired time is rejected.
- A sliding window never admits more than its limit within the window.

Everything else uses example and integration tests (pytest with httpx for the guards, vitest for the gate UI), because they are routing, configuration and I/O. Hypothesis tests run at least 100 examples.

Gate order: A (security), B (regression, baselines 565 backend and 362 frontend), C (native resource run with psutil and a labelled mock provider, then at most 4 real questions and 1 real voice round trip), D (`tools/verify_hosted.py` after the maintainer deploys, pending). Docker, Podman and WSL are unavailable here, so image build and container limits are not tested locally, and Gate C has no CPU cap.

### Phase 17 implementation notes

- Free-tier instances sleep and cold-start; the UI and `DEPLOY_RENDER.md` say so. No uptime pings.
- Hosted answers use the same provider chain and the same evidence verifier as local mode. Judges' questions and retrieved excerpts go to Groq and Cloudflare as in the local edition; recorded audio goes to Groq only; answer text goes to Microsoft's Edge TTS service.
- Capacity figures are estimates from earlier single-sample runs, not guarantees.

### Phase 17 task 102 notes (limits, Client_Key, session-scoped turns)

- **Render and the client IP (checked in task 102).** Render publishes no page on forwarding headers: `render.com/docs/web-services` has no mention of `X-Forwarded-For`, and no `True-Client-IP` is documented. The only Render-hosted source is the feature-request thread https://feedback.render.com/features/p/send-the-correct-x-forwarded-for. A Render reply there says Render sets the first entry to the real client IP, but a user test in the same thread reports that Render appends to a client-supplied `X-Forwarded-For` and does not reset it, so the first entry can be spoofed. The thread also notes undocumented `CF-Connecting-IP` and `True-Client-IP` headers, which Render has not promised. Conclusion: no authoritative documentation, so the implementation uses the safest reading, the right-most `X-Forwarded-For` entry (the one Render's proxy appends). `DEMO_TRUST_PROXY=render` selects it; the default `off` uses the socket peer and ignores every header. A missing or unparseable header falls back to the socket peer. Uncertainty: if Render adds a further proxy hop after the client entry, the right-most entry could be a shared edge address, which would pool all judges into one IP bucket. That is why the IP caps are looser (3 times the session caps, `DEMO_IP_FACTOR`) and why session ids are the primary key. Re-check with `render.yaml` deployed (task 103 / Gate D) by logging `safe_id` of the client key for two different networks.
- **Defaults and derivation.** Per session: questions 5/min and 30/day, STT 4/min and 20/day, TTS 8/min and 60/day. Per IP: 3 times those. Global per UTC day: questions 100, STT 60, TTS 150. Basis: Groq `gpt-oss-120b` about 200K tokens per day at about 3.1K tokens per question is about 60 answers; Cloudflare 10,000 neurons at about 140 per answer is about 70; Groq `gpt-oss-20b` adds a separate allowance; about 150 in total, minus a margin for maintainer testing gives 100. This differs from Requirement 102.2, which says 110; the task brief asked for 100 and the value is configurable (`DEMO_GLOBAL_Q_PER_DAY`). A voice turn (`/audio/transcribe`) charges one question, one STT and one TTS unit. A typed question that the browser then speaks charges a question and a TTS unit. Limits are checked and charged together, so a refused request charges nothing.
- **Order.** Auth, guards, body cap, limits, route. A request refused by an earlier layer never spends quota. An over-long question or TTS text is refused (413) before quota is charged.
- **Concurrency.** Two `asyncio.Semaphore` pools (LLM 2, STT/TTS 2), acquired without waiting. The pool is held for the whole ASGI call, so a streaming TTS response releases its slot when the stream ends, fails or the client disconnects. `/audio/transcribe` holds one slot in each pool. A full pool returns 503 `Kin is busy` with `Retry-After: 5`.
- **Caps.** JSON bodies 16 KB, audio bodies 2 MB plus 64 KB of multipart overhead, audio file 2 MB (`MAX_UPLOAD_BYTES` stays 25 MB in local mode), question 500 characters, TTS text 1,500 characters. Content-Length over the cap gives 413 before any read; chunked bodies are cut off when the count passes the cap. Timeouts: STT 30 s (`DEMO_STT_TIMEOUT_S`, `asyncio.wait_for`), edge-tts total 60 s (`DEMO_TTS_TOTAL_TIMEOUT_S`, demo only), inference stays under `LLM_REQUEST_DEADLINE_S`.
- **Turns.** `turn_record` adds `session_id` only when given (demo mode). `GET /turns/{id}` and the commit `?turn_id=` resolve only for the owning session; a turn with no owner is never visible in demo mode. The audio and TTS routes take no turn id, and no audio is stored per turn. The Answer_Cache key and entries hold no session data (asserted by a test); the existing sanitized `llm_cache hit` line carries only repo id and entry count.
- **Counters** live in memory and reset on restart and on Render spin-down.

### Phase 17 task 103 notes (store build, runtime pins, Root_App)

- **Demo_Repo.** `pallets/itsdangerous`, BSD-3-Clause (LICENSE.txt at the pinned SHA has the three-clause text: redistribution of source and binary forms is allowed with the copyright notice, conditions and disclaimer kept; the build copies it to `LICENSE-itsdangerous.txt` in the store). Pinned SHA `672971d66a2ef9f85151e53283113f33d642dabd` was the `main` HEAD in `git ls-remote` on the check date, so no tag fallback was needed.
- **Commit lookups need no clone at runtime.** `commit_detail` in `rag/forensics.py` parses the stored document of the collection, and the `/repos/{id}/commits/{sha}` route only uses `store.collection`. The clone is only needed at build time. `repo_id` is the sha256 of the resolved clone path, so the image build must always use the same path, for example `/app/demo/repos/itsdangerous`. The manifest records the `repo_id` actually produced. The RepoInfo `path` metadata stays in the store but demo responses scrub it.
- **ONNX model cache.** `ONNXMiniLM_L6_V2.DOWNLOAD_PATH = Path.home() / ".cache/chroma/onnx_models/all-MiniLM-L6-v2"`, fixed when chromadb is imported. There is no chromadb env override. On Linux `Path.home()` follows `HOME` (on Windows `USERPROFILE`). The build tool's `--model-cache` is a HOME-style directory: it sets the class attribute and downloads the archive into `<dir>/.cache/chroma/onnx_models/all-MiniLM-L6-v2/`. The runtime image must set `HOME=<same dir>`; chromadb then finds `onnx/model.onnx` and `onnx/tokenizer.json` and downloads nothing. Checked locally by pointing `USERPROFILE` and `HOME` at the cache and reading `DOWNLOAD_PATH` and a 384-dim embedding. The `onnx.tar.gz` (79 MB) can be deleted after extraction.
- **Root_App.** `serve.create_app(api, dist_dir)`; `serve.app` uses `main.app` and `FRONTEND_DIST`. The root lifespan enters `api.router.lifespan_context(api)`, so any `on_event` or lifespan handler of the mounted app still runs (`main.app` has none; a test covers the wiring). Missing `dist` leaves the API running and answers non-API GETs with a 503 JSON body without a path.

### Implementation notes and open risks

State at task 106: gates A, B and C are recorded in `backend/tests/eval/results/phase17_gates.md`. Gate D is pending. Nothing has been deployed.

- **Docker image unbuilt.** Docker, Podman and WSL are unavailable on the development machine, so `docker build` has never run. Dockerfile stage order, paths, the non-root user, `GIT_PYTHON_REFRESH=quiet` and the model cache location were checked only by native equivalents. The first Render build is the first real test. Size (about 1 to 1.3 GB) and build time (10 to 20 minutes) are estimates.
- **Render client IP.** Render documents no forwarding header. A Render reply in a feature-request thread says the first `X-Forwarded-For` entry is the real client, while a user test there reports that Render appends to a client-supplied value. The implementation uses the right-most entry under `DEMO_TRUST_PROXY=render` and runs uvicorn with `--no-proxy-headers`. If Render adds another hop, all judges could share one IP bucket. IP caps are 3 times the session caps and session ids are the main key. Verify at Gate D.
- **Native memory peak 337 MB, no CPU cap.** The native run with a fake provider peaked at 337.3 MB (real-inference run 333.8 MB, idle about 205 to 211 MB) against a 450 MB target. It ran on Windows, without a container, without a CPU limit and with the 1.5 s fake provider for the load phases. Render Free has 512 MB and a shared CPU share, so container memory and embedding latency are unmeasured.
- **Cold start.** Render spins down after 15 idle minutes and a spin-up takes about a minute. Native start to healthz was 7.6 s. The image's cold start is unmeasured. The UI shows a waking message and polls for about 2 minutes. No keep-alive pings.
- **Cloudflare latency.** In the real run, `groq_120b` was skipped twice by the token-window preflight and Cloudflare answered. One Cloudflare call took 27.8 s and the multi-commit question took 28.4 s in total. `LLM_REQUEST_DEADLINE_S` defaults to 45 s. Judges may see slow answers when Groq is throttled. Single sample.
- **`httpx2` logger fix.** The real run found the Cloudflare account ID in two log lines. openai 3.x logs through `httpx2` and `httpcore2`, which `main.py` did not silence. `main.py` now sets `httpx`, `httpcore`, `httpx2` and `httpcore2` to WARNING and `test_log_disclosure.py` covers all four. The live run was not repeated, so the fix is verified by the unit test only.
- **Other.** Counters reset on restart and spin-down. The global daily numbers are estimates of free provider allowances. The voice transcript comparison in the real run was inconclusive because the header text was not kept. The Gemini fallback stays off.

### Phase 17 release integration notes

Commit `002e48c` is deployed to Render. Task 107 reuses `tools/verify_hosted.py`, which needs the password only for authenticated probes, so the agent runs the unauthenticated subset and the maintainer runs the rest. Task 108 changes site copy and two build env values only. Task 109 adds a maintainer-run capture script and documentation. The Azure Pipelines grounding limitation is recorded only, with no engine change. Hosted, native and manual results stay in separate report sections.

**Outcomes (tasks 107 to 109).**

- **Task 107 (Gate D).** `tools/verify_hosted.py --unauthenticated-only` ran against https://gitkin-demo.onrender.com: 16 of 16 checks, one wrong-password login, no password or inference. Findings: an unknown `/api` path without a cookie returns 401 (the session check runs before routing), so the JSON 404 is covered only by the authenticated run and native Gate A. No `Strict-Transport-Security` header (optional hardening; HTTP redirects to HTTPS with 301). The shipped bundle has no key material. The probes hit a warm instance (first healthz 823 ms), so cold start is unmeasured. The maintainer's manual hosted checks passed (login, 677-commit repository selected, typed and voice questions, a 4-commit fallback-signer answer, Forensics, Stop and Replay). Report: `backend/tests/eval/results/phase17_gate_d.md` and `phase17_gate_d_hosted.json`.
- **Pending (maintainer).** The authenticated run needs `--skip-quota-burst --real-questions 1`, because `--real-questions 0` makes the cross-session turn check fail and the run exit 1. Render dashboard checks (memory peak against 512 MB, secret-free logs, restarts, cold start) are also pending.
- **Task 108.** The deploy-site workflow sets `VITE_APP_URL` and `VITE_APP_HOSTED`; site copy describes the protected hosted demo. Commit `291d81d` is local and not pushed or deployed.
- **Task 109.** README, SUBMISSION, DEPLOY_RENDER and steering updated. Gallery capture script `site/tests/e2e/gallery.capture.ts` with `site/playwright.gallery.config.ts` and `GALLERY.md` (script commands and manual checklist). The script is maintainer-run only, after the site is deployed, and was compile-checked and listed (`--list`) but never run against the live sites. The password goes only in the Devpost private testing instructions.
- **Known limitation, semantic grounding.** One hosting question was answered by naming Azure Pipelines as the CI system without separating CI from application hosting. The verifier checks SHAs, quotes and numbers, not concept fit. Recorded only, no engine change.
- **Test counts at release.** Backend 699, frontend 372 in 37 files, browser audio e2e 6, site 59 unit and 111 Playwright.

## Phase 18: Mobile responsiveness of the marketing site (site/ only)

### Overview

Phase 18 fixes mobile framing and layout in `site/` and nothing else. The desktop experience is approved and stays byte-for-byte unchanged in code and in pixels. All work is confined to the narrow branch of `groupLayout`, the existing `max-width: 900px` and `max-width: 520px` CSS blocks and tests under `site/tests/`. The numbers below are starting points. The exact values are chosen during implementation from screenshots at 360x800, 393x873, 412x915 and 430x932.

### Narrow-branch group layout

Today, for `aspect < 1.15`, `groupLayout` returns `sx = halfW * 0.98`, `sy = min(halfH * 0.82, halfW * 1.7)`, `sz = halfW * 0.8` and `ox = 0`. On a phone (aspect about 0.45) the `halfW * 1.7` term does not bind, `halfH * 0.82` does, and `sy` is about 1.7 times `sx`, so the formation is stretched vertically and centred behind the text.

The change is to derive one uniform scale from the smaller half-extent, for example `s = min(halfW * 0.98, halfH * 0.82)`, and return `sx = sy = s` with `sz` scaled from `s` and `ox = 0`, so the formation keeps its proportions, is centred horizontally and fits inside the viewport. The formation square then spans the full width on a phone and is vertically centred. A small vertical nudge for text clearance is optional. `GroupLayout` has no vertical offset field, and adding one would touch renderer code shared with desktop, so the nudge is made only if it can be done inside `groupLayout` and `formationScreenBox` without changing any wide-branch result. Otherwise it is reported (Requirement 110.18). The wide branch (`aspect >= 1.15`) is not edited. The edit is made in the narrow `return` statement only, so the wide-branch lines and the `k` blend are untouched.

`formationScreenBox` calls `groupLayout` and needs no change for the narrow branch. Its tests confirm the box stays inside the viewport. Chapter 04 has no overlay on narrow screens, so the evidence points are not affected.

### CSS scope

Spacing, readability, overflow and tap-target fixes go only into the existing `@media (max-width: 900px)` and `@media (max-width: 520px)` blocks in `site/src/styles/base.css`, `scenes.css` and `sections.css`, or into new rules placed inside those blocks. No rule outside a mobile media query changes. Each fix is made only after task 110.1 confirms the defect (for example a measured horizontal overflow, an overlap, or a Tap_Target under 44 px). The touch behaviour stays as it is: the mobile tier keeps `pointer: false`, and any hover-only content found by the audit is reported or fixed inside the mobile blocks.

### Error Handling

- If a fix needs a change outside the Narrow_Branch or the mobile media queries, it is not made and is reported with the evidence.
- If the desktop pixel comparison shows any difference, the change that caused it is reverted before the report.

### Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 60: Wide-branch layout is unchanged

*For any* aspect greater than or equal to 1.15, `groupLayout` SHALL return exactly the values of the pre-Phase-18 implementation (a frozen reference copy in the test).

**Validates: Requirements 110.4**

### Property 61: Narrow-branch formation fits and keeps proportion

*For any* viewport width and height with an aspect under 1.15, `formationScreenBox` SHALL lie fully inside the viewport and be horizontally centred, and `groupLayout` SHALL return `sy / sx` within the desktop proportion range (1.0 to 1.5, the wide-branch range between aspect 1.15 and 1.78), with the Phase 18 uniform scale giving a ratio of 1.

**Validates: Requirements 110.1, 110.2**

### Testing Strategy

- **Property-based tests** (Vitest with fast-check, at least 100 runs, tagged in the Phase 16 style) in `site/tests/unit/` for Properties 60 and 61. Property 60 compares `groupLayout` with a frozen copy of the old function over generated aspects from 1.15 to 4. Property 61 generates widths from 320 to 1100 and heights from 480 to 2400 with an aspect under 1.15 and checks the box bounds and the ratio. Unit examples cover the four Mobile_Viewports and the two Desktop_Viewports.
- **Playwright** (Chromium, mobile emulation): `scrollWidth` equals the viewport width, Tap_Target sizes, section presence and anchor links at the four Mobile_Viewports, reusing the existing site suite.
- **Screenshots** before and after at the four Mobile_Viewports and the two Desktop_Viewports, saved in the git-ignored `site/scratch/` folder and inspected by eye.
- **Desktop pixel comparison** of the 1366x768 and 1920x1080 screenshots before and after, which must show no difference.
- **Commands**: `npm test`, `npm run test:e2e` and `npm run build` in `site/`.
- Results are single runs on one machine and day. Browser emulation is not equivalent to a physical device, and the report says so.