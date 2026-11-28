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
## NecroCommit Tech Stack
- Backend: Python 3.11+, FastAPI, pydantic-settings, gitpython, chromadb, openai SDK
- Embeddings: text-embedding-3-small (1536 dims) via OpenAI API
- LLM: gpt-4o via OpenAI Chat Completions API
- TTS: OpenAI TTS (tts-1, voice configurable)
- STT: OpenAI Whisper (whisper-1)
- Frontend: Vite 5, React 18, TypeScript 5, no UI framework (plain CSS)
- Testing: pytest, hypothesis, pytest-asyncio
- Vector store: ChromaDB PersistentClient (local disk)
- Secrets: python-dotenv + pydantic-settings; .env in .gitignore
```
