# Implementation Plan: NecroCommit

## Overview

Build NecroCommit incrementally: scaffold → config → ingestion → audio → RAG → TTS → frontend → property tests → security tooling. Each task builds directly on its predecessors, ending with all components wired together and verified by automated tests.

## Tasks

- [x] 1. Project scaffold
  - Create `backend/` and `frontend/` directory trees matching the deployment layout in the design.
  - Create `frontend/` with `vite.config.ts` using `npm create vite` (React + TypeScript template).
  - Add root `.gitignore` including `.env`, `chroma_data/`, `node_modules/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`.
  - Create `.env.example` listing `OPENAI_API_KEY`, `TTS_API_KEY`, `CHROMA_PERSIST_DIR`, `PERSONA_PROMPT_PATH`, `TOP_K` with no values.
  - Create `.kiro/steering/tech-stack.md` with the canonical stack documented in the design.
  - Create `.kiro/hooks/security-check.json` with the PostFileSave secret-scan hook definition from the design.
  - Create `.kiro/hooks/secret_scan.py` that greps source files for `sk-`, `Bearer `, and hex strings ≥32 chars; exits with code 2 and prints file+line on match.
  - Create `backend/prompts/persona.txt` with the four-rule ghost persona prompt from the design.
  - _Requirements: 5.1, 5.3, 7.3, 7.4, 7.5_

- [x] 2. Backend environment and config
  - [x] 2.1 Implement `backend/config.py` — `Settings` BaseSettings class
    - Define `Settings(BaseSettings)` with fields `openai_api_key`, `tts_api_key`, `chroma_persist_dir`, `persona_prompt_path`, `top_k` and `SettingsConfigDict(env_file=".env")`.
    - In `backend/main.py` wrap `Settings()` construction in a try/except; log the missing field name and call `sys.exit(1)` on `ValidationError`.
    - _Requirements: 7.1, 7.2, 7.3_

  - [x] 2.2 Write property test for missing env var error naming
    - **Property 10: Missing env var error names the missing field**
    - **Validates: Requirements 7.2**
    - File: `backend/tests/test_config_props.py`
    - Use `@given(st.sampled_from(["openai_api_key","tts_api_key"]))`, `monkeypatch.delenv`, assert field name appears in `str(ValidationError)`.

- [x] 3. Git ingestion pipeline
  - [x] 3.1 Implement `backend/ingestion/models.py` — `CommitRecord` dataclass
    - Define `CommitRecord` with fields `sha`, `author_name`, `author_email`, `timestamp`, `message`, `diff`, `file_paths`.
    - _Requirements: 1.1_

  - [x] 3.2 Implement `backend/ingestion/pipeline.py` — `Ingestion_Pipeline`
    - Implement `ingest_repository(repo_path, collection)` using `gitpython` to walk all commits reachable from HEAD.
    - Extract all seven `CommitRecord` fields; use empty string for diff when a commit has no changes.
    - Before embedding, call `collection.get(ids=[sha])`; skip the commit if already present.
    - Embed `message + "\n" + diff` via OpenAI `text-embedding-3-small`; upsert into ChromaDB with SHA as `id` and all other fields in metadata (`file_paths` serialized as JSON string).
    - Return `IngestResult(ingested=..., skipped=..., errors=[...])`.
    - Raise a descriptive `ValueError` naming the path when `repo_path` is not a valid Git repo.
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

  - [x] 3.3 Add `POST /ingest` router in `backend/main.py`
    - Accept `IngestRequest(repo_path)`, call `ingest_repository`, return `IngestResult`.
    - _Requirements: 1.1, 1.4_

  - [x] 3.4 Write property tests for ingestion (Properties 2, 3, 4)
    - **Property 2: Ingestion SHA round-trip** — `@given(commit_record_strategy())`, ingest, `collection.get`, assert `result["ids"] == [record.sha]`. **Validates: Requirements 1.6, 6.2**
    - **Property 3: Idempotent ingestion** — ingest twice, assert `collection.count()` unchanged. **Validates: Requirements 1.5, 6.3**
    - **Property 4: Empty-diff commits are retained** — `@given(commit_record_strategy(diff=st.just("")))`, assert record appears in ChromaDB. **Validates: Requirements 1.2**
    - File: `backend/tests/test_ingestion_props.py`

  - [x] 3.5 Write unit tests for ingestion edge cases
    - Zero-commit repo → `IngestResult(ingested=0, skipped=0, errors=[])`.
    - Invalid repo path → `ValueError` with path in message.
    - Known SHA already in collection → skipped count increments, collection size unchanged.
    - File: `backend/tests/test_unit_ingestion.py`
    - _Requirements: 1.2, 1.4, 1.5_

- [x] 4. Audio receiver endpoint
  - [x] 4.1 Implement `backend/audio/receiver.py` — `Audio_Receiver` router
    - Create `APIRouter(prefix="/audio")` with `POST /transcribe` accepting `UploadFile`.
    - Reject zero-byte or missing files with HTTP 400 and `{"detail": "Audio payload is empty"}`.
    - Read raw bytes and pass to `Transcription_Service`; on `TranscriptionUpstreamError` return HTTP 502 with sanitized message; log full upstream error server-side.
    - _Requirements: 2.1, 2.4, 2.5_

  - [x] 4.2 Implement `backend/audio/transcription.py` — `Transcription_Service`
    - Implement `async def transcribe(audio_bytes: bytes) -> str`.
    - Call `openai.audio.transcriptions.create(model="whisper-1", file=("audio.webm", audio_bytes, "audio/webm"))`.
    - Raise `TranscriptionUpstreamError` on any API exception.
    - _Requirements: 2.2, 2.3, 2.5_

  - [x] 4.3 Write property test for audio byte passthrough integrity
    - **Property 6: Audio byte passthrough integrity**
    - **Validates: Requirements 2.2**
    - File: `backend/tests/test_audio_props.py`
    - Use `@given(st.binary(min_size=1, max_size=4096))`; mock `Transcription_Service` to capture bytes; assert captured bytes equal payload.

  - [x] 4.4 Write property test for malformed audio rejection
    - **Property 7: Malformed audio payload rejection**
    - **Validates: Requirements 2.4**
    - File: `backend/tests/test_audio_props.py`
    - Use `@given(st.one_of(st.just(b""), st.binary(min_size=1, max_size=512)))`, `assume(not payload.startswith(b"\x1a\x45\xdf\xa3"))`; assert HTTP 400 with non-empty detail.

  - [x] 4.5 Write unit tests for audio receiver
    - Zero-byte upload → HTTP 400; Whisper error → HTTP 502 with sanitized body; `Content-Type` forwarded correctly.
    - File: `backend/tests/test_unit_audio.py`
    - _Requirements: 2.4, 2.5_

- [x] 5. Checkpoint — backend ingestion and audio
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. RAG engine
  - [x] 6.1 Implement `backend/rag/engine.py` — `RAG_Engine`
    - Implement `_load_persona()` reading `prompts/persona.txt`; raise `PersonaFileNotFoundError` if absent (caught by `main.py` → `sys.exit(1)`).
    - Implement `_build_prompt(question, commits, persona)` returning a `list[dict]` where the first message has `role="system"` and `content=persona`, followed by a user message containing all commit SHAs, messages, and diffs, then the user question.
    - Implement `async def answer(question: str) -> RAGResponse`:
      - Embed question, query ChromaDB for top-k `CommitRecord` metadata.
      - If ChromaDB is empty, return `RAGResponse(text="The repository has not yet been ingested...", cited_shas=[], fallback=True)` without calling LLM.
      - Build prompt, call OpenAI Chat Completions (gpt-4o); pass response to `Citation_Validator`.
      - If validation fails, return `RAGResponse` with 422-signaling text and `fallback=True`.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 5.1, 5.2, 5.4_

  - [x] 6.2 Write property test for prompt including all retrieved commit fields
    - **Property 8: Prompt includes all retrieved commit fields**
    - **Validates: Requirements 3.2**
    - File: `backend/tests/test_rag_props.py`
    - Use `@given(st.lists(commit_record_strategy(), min_size=1, max_size=10))`; assert SHA, message, and diff of every record appear in the joined prompt text.

  - [x] 6.3 Write property test for persona as first system message
    - **Property 9: Persona prompt is always the first system message**
    - **Validates: Requirements 5.4**
    - File: `backend/tests/test_rag_props.py`
    - Use `@given(st.text(min_size=1, max_size=500))`; assert `messages[0]["role"] == "system"` and `messages[0]["content"] == persona_text`.

  - [x] 6.4 Write unit tests for RAG engine
    - Missing `persona.txt` → startup failure; empty ChromaDB → fallback response without LLM call; non-empty ChromaDB → LLM called with top-k records in prompt.
    - File: `backend/tests/test_unit_rag.py`
    - _Requirements: 3.6, 5.2_

- [x] 7. Citation validator
  - [x] 7.1 Implement `backend/rag/citation.py` — `Citation_Validator`
    - Define `SHA_PATTERN = re.compile(r'\[SHA:([0-9a-f]{40})\]')`.
    - Implement `extract_citations(text: str) -> list[str]` using `SHA_PATTERN.findall`.
    - Implement `validate_citations(shas, collection) -> ValidationResult`: call `collection.get(ids=shas)`; collect any SHA absent from returned IDs into a `missing` list; set `valid=not missing`.
    - _Requirements: 3.4, 3.5_

  - [x] 7.2 Write property test for citation extraction completeness
    - **Property 5: Citation extraction completeness**
    - **Validates: Requirements 3.4**
    - File: `backend/tests/test_citation_props.py`
    - Use `@given(shas=st.lists(sha_strategy(), min_size=0, max_size=10), noise=st.text())`; build text with tokens; assert `len(extracted) == len(shas)` and all SHAs present.

  - [x] 7.3 Write property test for citation grounding
    - **Property 1: Citation grounding**
    - **Validates: Requirements 3.4, 3.5, 6.1**
    - File: `backend/tests/test_citation_props.py`
    - Use `@given(commit_records=st.lists(...), question=st.text(...))`; ingest into isolated Chroma; mock LLM to inject real SHAs; assert all `[SHA:...]` tokens in response exist in ChromaDB.

- [x] 8. Wire RAG + citation into audio transcribe endpoint
  - Extend `POST /audio/transcribe` handler in `receiver.py`: after transcription, call `RAG_Engine.answer(question)`, then call `TTS_Service.stream_speech` and return `StreamingResponse`.
  - Return HTTP 422 with `{"detail": "Response contained unverifiable citations; no answer produced"}` when `RAGResponse.fallback` is set due to bad citations.
  - _Requirements: 3.5, 4.1, 4.2, 4.3_

- [x] 9. TTS streaming service
  - [x] 9.1 Implement `backend/tts/service.py` — `TTS_Service`
    - Implement `async def stream_speech(text: str) -> AsyncIterator[bytes]`.
    - Call `openai.audio.speech.with_streaming_response.create(model="tts-1", voice="...", input=text, response_format="mp3")`.
    - Yield 4 KB chunks; raise `TTSUpstreamError` before yielding any bytes on API error.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [x] 9.2 Add `GET /tts/stream` router in `backend/main.py`
    - Accept `text` as a URL-encoded query parameter.
    - Return `StreamingResponse(stream_speech(text), media_type="audio/mpeg")`.
    - On `TTSUpstreamError` return HTTP 502 with sanitized message.
    - _Requirements: 4.1, 4.2, 4.4_

  - [x] 9.3 Write unit tests for TTS service
    - TTS API error before first byte → HTTP 502; response `Content-Type` is `audio/mpeg`; chunks forwarded without buffering (verify async generator yields multiple times).
    - File: `backend/tests/test_unit_tts.py`
    - _Requirements: 4.2, 4.4_

- [x] 10. Checkpoint — full backend pipeline
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. Frontend scaffold and API client
  - [x] 11.1 Set up Vite + React + TypeScript project in `frontend/`
    - Configure `vite.config.ts` with a `/api` proxy to `http://localhost:8000` to avoid CORS during development.
    - Create `frontend/src/api/client.ts` with typed `fetch` wrappers for `POST /audio/transcribe` and `GET /tts/stream`, including error normalization.
    - _Requirements: 2.1, 4.1_

  - [x] 11.2 Implement `MicRecorder.tsx` component
    - Request microphone permission via `getUserMedia`.
    - Record with the `MediaRecorder` API, producing a `Blob` of type `audio/webm`.
    - Expose `onRecordingComplete(blob: Blob)` callback to parent.
    - _Requirements: 2.1_

  - [x] 11.3 Implement `AudioPlayer.tsx` component
    - Accept a `ReadableStream` from `/tts/stream`.
    - Feed chunks to `AudioContext` via `MediaSource` for progressive playback.
    - Expose `play(stream: ReadableStream)` method.
    - _Requirements: 4.1, 4.3, 4.5_

  - [x] 11.4 Implement `ChatBubble.tsx` and `CitationBadge.tsx` components
    - `ChatBubble` renders a turn: user question text and ghost response text.
    - `CitationBadge` renders an inline `[SHA:<value>]` token as a clickable badge linking to the commit in the source repo (URL configurable via prop).
    - _Requirements: 3.3, 3.4_

  - [x] 11.5 Implement `StatusIndicator.tsx` component
    - Display one of four states: idle, recording, processing, error.
    - Accepts `status: "idle" | "recording" | "processing" | "error"` and an optional `message` prop.
    - _Requirements: 2.4, 4.4_

  - [x] 11.6 Implement `useVoiceChat.ts` custom hook
    - Orchestrate: record → `POST /audio/transcribe` → fetch `GET /tts/stream` → play.
    - Expose `{ status, transcript, ghostText, startRecording, stopRecording }`.
    - Set `StatusIndicator` state at each transition; surface errors from both endpoints.
    - _Requirements: 2.1, 2.3, 4.1_

  - [x] 11.7 Wire all components in `App.tsx`
    - Compose `MicRecorder`, `AudioPlayer`, `ChatBubble`, `CitationBadge`, `StatusIndicator`, and `useVoiceChat` into the main app layout.
    - _Requirements: 2.1, 3.3, 4.1_

- [x] 12. Property test for secret scanner
  - [x] 12.1 Write property test for secret scanner
    - **Property 11: Secret scanner flags known API key patterns**
    - **Validates: Requirements 7.5**
    - File: `backend/tests/test_security_props.py`
    - Use `@given(st.one_of(sk_key_strategy(), hex_string_strategy()))`; write secret to `tmp_path` file; run `secret_scan.py`; assert exit code ≠ 0.

- [x] 13. Final checkpoint — all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP.
- Each task references specific requirements for traceability.
- Property tests use `hypothesis` with `@settings(max_examples=100)` and tag comments `# Feature: necrocommit, Property <N>: <text>`.
- All tests run from `backend/` with `pytest`; pure-logic tests mock all external calls.
- The `.env` file is never committed; `.env.example` documents all required variables.
- `secret_scan.py` exits with code 2 (blocking) on match so the PostFileSave hook prevents the save.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1", "3.1"] },
    { "id": 2, "tasks": ["2.2", "3.2"] },
    { "id": 3, "tasks": ["3.3", "3.4", "3.5"] },
    { "id": 4, "tasks": ["4.1", "4.2"] },
    { "id": 5, "tasks": ["4.3", "4.4", "4.5"] },
    { "id": 6, "tasks": ["5"] },
    { "id": 7, "tasks": ["6.1"] },
    { "id": 8, "tasks": ["6.2", "6.3", "6.4", "7.1"] },
    { "id": 9, "tasks": ["7.2", "7.3"] },
    { "id": 10, "tasks": ["8"] },
    { "id": 11, "tasks": ["9.1"] },
    { "id": 12, "tasks": ["9.2", "9.3"] },
    { "id": 13, "tasks": ["10"] },
    { "id": 14, "tasks": ["11.1"] },
    { "id": 15, "tasks": ["11.2", "11.3"] },
    { "id": 16, "tasks": ["11.4", "11.5"] },
    { "id": 17, "tasks": ["11.6"] },
    { "id": 18, "tasks": ["11.7", "12.1"] },
    { "id": 19, "tasks": ["13"] }
  ]
}
```
