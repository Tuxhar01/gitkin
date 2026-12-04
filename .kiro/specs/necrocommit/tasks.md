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

## Phase 4: Commit Forensics, Timeline UI, and Playback Control

- [x] 14. Backend tests for Phase 4 endpoints and forensics
  - Create `backend/tests/test_phase4_forensics.py`.
  - Mocked tests for `POST /audio/stt` (valid audio → transcript; empty payload → 400).
  - Mocked tests for `POST /tts/stream` (valid text → `audio/mpeg` stream; text over 6000 chars → 422; upstream TTS failure before first byte → 502).
  - Mocked tests for `GET /turns/{turn_id}` (fresh turn → 200; expired/evicted turn → 404; LRU eviction behavior after 200 entries).
  - Mocked tests for `GET /repos/{repo_id}/commits/{sha}` (malformed SHA → 400; unknown repo or commit → 404; same-repo turn → highlighted lines present with evidence block populated; cross-repo turn → `highlightedLines` empty).
  - Unit tests for `parse_diff` and `highlight` in `backend/rag/forensics.py`.
  - Property test for highlight soundness: **Property 12: Highlight soundness**, **Validates: Requirements 9.3** — generate synthetic diffs and excerpt subsets with Hypothesis, assert every highlighted line position traces to a supplied excerpt and no others are marked; minimum 100 examples; tag `# Feature: necrocommit, Property 12: highlight soundness`.
  - Property test for malformed SHA rejection: **Property 13: Malformed SHA rejection**, **Validates: Requirements 9.4** — generate malformed SHA strings with Hypothesis, assert `GET /repos/{repo_id}/commits/{sha}` returns HTTP 400; minimum 100 examples; tag `# Feature: necrocommit, Property 13: malformed SHA rejection`.
  - Use `backend/tests/phase2_support.py` helpers (`HashEF`, `patch_embeddings`, `make_store`, `build_and_ingest`, `stub_client`, `contract_reply`, `engine_settings`) and mock all Groq/edge-tts calls; no live network calls.
  - _Requirements: 9.3, 9.4, 9.5, 13.1, 13.2_

- [x] 15. Frontend API client additions
  - Extend `frontend/src/api/client.ts` with `transcribeOnly(blob, signal)` for `POST /audio/stt`, `askText(repoId, question, signal)` for `POST /rag/answer`, `speak(text, signal)` for `POST /tts/stream`, `getTurn(turnId)` for `GET /turns/{turn_id}`, and `getCommit(repoId, sha, turnId?)` for `GET /repos/{repo_id}/commits/{sha}`.
  - Add shared types `TimelineEntry`, `CommitDetail`, `EvidenceBlock`, `TurnRecord` alongside the existing `RAGResponse` type.
  - _Requirements: 8.4, 9.4, 9.5, 10.1, 11.1, 12.3_

- [x] 16. Rewrite useVoiceChat state machine and StatusIndicator
  - Rewrite `frontend/src/hooks/useVoiceChat.ts` with statuses `idle | listening | transcribing | investigating | speaking | error`.
  - Implement a `generationRef` counter incremented on new turn start, Stop, and repo change; discard any async result whose captured generation does not match `generationRef.current` on arrival.
  - Implement one `AbortController` per turn; `stop()` aborts the controller, increments the generation counter, and stops/resets current audio playback.
  - Implement `replay(text)` that re-invokes only `speak(text)` via a fresh AbortController/generation, without re-invoking `/audio/stt` or `/rag/answer`.
  - Implement a `playbackLockRef` to prevent a new turn's audio from starting while prior audio is still playing.
  - On `repoId` change, abort the current controller and bump the generation counter before issuing new requests.
  - On `speak()`/`audio.play()` rejection, fall back to displaying answer text without audio instead of throwing.
  - Update `frontend/src/components/StatusIndicator.tsx` to accept the new six-state status set.
  - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7_

- [x] 17. CommitDrawer component
  - Create `frontend/src/components/CommitDrawer.tsx` as a `role="dialog"` panel with `aria-modal="true"`, focus moved to the panel on open, a focus trap for Tab/Shift+Tab, an Escape handler that closes and restores focus to the triggering element, and accompanying CSS.
  - Fetch commit detail via `client.getCommit`; render "Evidence used in this answer" (cited SHAs, retrieved SHAs, claims, excerpt) separately from "Full commit context" (author, timestamp, message, file paths, diff hunks).
  - Render diff content as literal text (no `dangerouslySetInnerHTML`, no markdown/HTML interpretation); wrap only highlighted line spans in `<mark>`.
  - Extend `CitationBadge` with an `onActivate` callback that opens the drawer, preserving its existing `aria-label` and click-to-copy behavior.
  - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 9.1, 9.2_

- [x] 18. Timeline component
  - Create `frontend/src/components/Timeline.tsx` rendering commits in received order with a stage badge (introduced/modified/fixed/replaced/removed/reverted) and a basis badge (documented/inferred) per node.
  - Render the `unknowns` list and `orderNote` text when present and non-empty.
  - Wire node clicks to call `onNodeClick(sha)`.
  - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_

- [x] 19. Typed input, Stop/Replay controls, and App.tsx wiring
  - Create `frontend/src/components/TypedInput.tsx` as an inline control below the chat history (not a new column) that submits via `client.askText` and renders results through the existing `ChatBubble`/`Timeline`/`CitationBadge` path.
  - Add explicit Stop and Replay controls to `frontend/src/App.tsx`, wired to the `useVoiceChat` hook's `stop()` and `replay()`.
  - Wire `Timeline`'s `onNodeClick` and `CitationBadge`'s `onActivate` to open `CommitDrawer` with the current `repoId`/`turnId`.
  - _Requirements: 10.5, 11.1, 11.2, 11.3, 12.2, 12.3_

- [x] 20. Frontend test infrastructure and tests
  - Add `vitest`, `@testing-library/react`, and `jsdom` as `frontend/` devDependencies, and add an `npm test` script running `vitest run`.
  - Write tests for `CommitDrawer`: focus moves in on open, Tab cycling stays trapped, Escape closes and restores focus, diff content containing HTML-like strings renders as text rather than injected elements.
  - Write tests for `Timeline`: stage/basis badges render from fixture data, node click invokes `onNodeClick` with the correct SHA.
  - Write tests for `TypedInput`: submitting calls `askText` with the current `repoId` and renders the result through the shared components.
  - Write tests for `useVoiceChat` using mocked `fetch` and a mocked audio element: `stop()` mid-request aborts and no later `.then` mutates state; a stale response arriving after a generation bump does not update `ghostText`; switching `repoId` aborts the in-flight controller; a rejected `speak()`/`play()` leaves answer text rendered with status `idle`/`error` instead of throwing.
  - _Requirements: 13.3, 13.4_

- [x] 21. Final checkpoint — Phase 4 complete
  - Run `pytest` from `backend/` and confirm all tests pass, including the Phase 4 additions.
  - Run `npm run build` and `npm test` from `frontend/` and confirm both succeed.
  - Add a "Phase 4" section to the README describing the Commit Drawer, Timeline, typed-input fallback, and Stop/Replay controls.
  - Commit the working tree to git with a descriptive message, without modifying git config and without printing any secret values.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 13.5_

## Phase 5: GitKin Rebrand, Product Polish & Kiro Alignment

- [x] 22. Brand assets, Logo component and palette tokens
  - Create static SVGs in `frontend/public/`: `gk-monogram.svg`, `gitkin-wordmark.svg`, a replacement `favicon.svg`, and `apple-touch-icon.svg`; update `icons.svg` only if still referenced. Flat fills, one vertical `linearGradient` (`#EEEAF7` to `#9478D9`) on the "K", "Git" in `#F5F5F7`, no filters, shadows, glow or divider.
  - Create `frontend/src/components/Logo.tsx` with `variant` of `monogram` or `wordmark`, a single `role="img"` and `aria-label="GitKin"`, and a unique gradient id per instance.
  - Update the global CSS tokens to `--accent: #A18AE2`, background `#0D0B14`, and add the related brand tokens; remove glow and shadow declarations on brand elements.
  - Update `frontend/index.html` with the GitKin title, meta description, `theme-color` `#0D0B14`, favicon and apple-touch links.
  - _Requirements: 14.2, 15.1, 15.2, 15.3, 15.4, 15.5, 15.6, 15.7_

- [x] 23. UI rebrand in the frontend
  - Use the `Logo` wordmark in the TopBar and show the tagline "Your codebase. Your companion.".
  - Replace user-visible "NecroCommit" copy with GitKin, and rewrite empty states to read well while keeping the Kin_Persona as the companion voice.
  - Keep all Persistent_Identifiers, API paths, response fields, `X-Transcript` and test-asserted `aria-label` values unchanged; update existing test text assertions only where branding legitimately changes.
  - Depends on task 22.
  - _Requirements: 14.1, 14.3, 14.4, 15.6_

- [x] 24. Persistence of active repository and recent turns
  - Create `frontend/src/lib/storage.ts` with `loadActiveRepo`, `saveActiveRepo`, `loadTurns`, `saveTurns` and the pure `resolveActiveRepo`, all guarded by try/catch and shape-checked on load.
  - Wire `App.tsx` to validate the saved repo against `GET /repos` on load, drop stale values, load and save per-repo turns (cap 20, no audio), and show only the active repo's turns.
  - Runs after task 23 because both edit `App.tsx`.
  - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.8_

- [x] 25. Ingestion progress, error clarity and cancel
  - Create `frontend/src/lib/ingestPhase.ts` with the phase reducer and `mapIngestError`.
  - Update the IngestPanel in `App.tsx` to show validating, indexing and done phases with the commit count, an elapsed-seconds indicator, an `aria-live` announcement region, and a Cancel button that aborts the fetch. Use honest copy and no percentages.
  - Runs after task 24 because both edit `App.tsx`.
  - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.7_

- [x] 26. Keyboard accessibility and responsive layout
  - Add the Skip_Link as the first focusable element and `id="main"` with `tabIndex={-1}` on the main region.
  - Add lavender `:focus-visible` rings, a logical tab order, a status `aria-live` region for Status_Indicator changes, and `prefers-reduced-motion` handling. If a mic shortcut is added, ignore it while typing and document it in the README.
  - Add responsive CSS: single column under 900px, full-width drawer under 640px, wrapping top bar, horizontally scrolling Timeline.
  - Depends on tasks 23, 24 and 25 because it touches shared CSS and `App.tsx`.
  - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 19.1, 19.2, 19.3, 19.4_

- [x] 27. Backend metadata, README disclosure and Kiro alignment
  - Set the FastAPI `title` and `description` in `backend/main.py` to GitKin wording; change user-facing log strings only; do not touch routes, models, headers, env names or `backend/chroma_data/`.
  - Rewrite `README.md` for GitKin with a Disclosure_Section covering local MiniLM embeddings, Groq for transcription and LLM (audio, question text and retrieved diff excerpts), and edge-tts sending answer text to Microsoft's Edge TTS service; document `REPO_ALLOWED_ROOTS` and the Phase 5 features.
  - Rewrite `.kiro/steering/tech-stack.md` to match the real stack, and add `.kiro/steering/product.md` with the brand, palette rules, and the non-negotiables of repository isolation, the evidence contract and no committed secrets.
  - Review `.kiro/hooks/security-check.json` and `.kiro/hooks/secret_scan.py` descriptions and make only minimal accuracy fixes.
  - Check `backend/prompts/persona.txt` for user-visible product naming and update only if needed.
  - Can run in parallel with task 22.
  - _Requirements: 14.5, 14.6, 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7, 20.8_

- [x] 28. Phase 5 tests
  - [x] 28.1 Add `fast-check` as a frontend devDependency and write the property test for repo selection resolution
    - **Property 14: Repo selection resolution**
    - **Validates: Requirements 16.2, 16.3**
    - File: `frontend/src/lib/__tests__/resolveActiveRepo.props.test.ts`; at least 100 runs; tag `// Feature: necrocommit, Property 14: repo selection resolution`.

  - [x] 28.2 Write property test for per-repo turn isolation and cap
    - **Property 15: Per-repo turn isolation and cap**
    - **Validates: Requirements 16.4, 16.5, 16.6**
    - File: `frontend/src/lib/__tests__/turnIsolation.props.test.ts`; at least 100 runs.

  - [x] 28.3 Write property test for turn storage round trip
    - **Property 16: Turn storage round trip**
    - **Validates: Requirements 16.4, 16.8**
    - File: `frontend/src/lib/__tests__/turnRoundTrip.props.test.ts`; at least 100 runs.

  - [x] 28.4 Write property test for corrupt storage handling
    - **Property 17: Corrupt storage is discarded**
    - **Validates: Requirements 16.7, 16.8**
    - File: `frontend/src/lib/__tests__/corruptStorage.props.test.ts`; at least 100 runs.

  - [x] 28.5 Write property test for ingest error mapping
    - **Property 18: Ingest error mapping is total**
    - **Validates: Requirements 17.4**
    - File: `frontend/src/lib/__tests__/mapIngestError.props.test.ts`; at least 100 runs.

  - [x] 28.6 Write component tests for Logo and Skip_Link
    - Logo accessible name "GitKin", no `filter` element or attribute, no shadow style, no divider; Skip_Link is the first tabbable element and targets `#main`.
    - Files: `frontend/src/components/__tests__/Logo.test.tsx`, `frontend/src/__tests__/skipLink.test.tsx`.
    - _Requirements: 15.3, 15.4, 18.1, 21.1, 21.4_

  - [x] 28.7 Write App tests for persistence and ingestion
    - Saved repo restored when listed and dropped when stale; throwing storage does not crash; switching repos shows only that repo's turns; ingestion phase sequence, elapsed counter, error-message mapping per class, live region announcements, Cancel aborts the request, no percentage shown.
    - Files: `frontend/src/__tests__/persistence.test.tsx`, `frontend/src/__tests__/ingestPanel.test.tsx`.
    - _Requirements: 16.2, 16.3, 16.6, 16.7, 17.1, 17.2, 17.3, 17.4, 17.5, 17.7, 21.2, 21.3_

  - [x] 28.8 Write backend test for FastAPI metadata
    - Assert the FastAPI app `title` and `description` equal the new GitKin values.
    - File: `backend/tests/test_app_metadata.py`.
    - _Requirements: 14.5, 21.5_

- [x] 29. Final checkpoint - Phase 5 complete
  - Run `pytest` from `backend/` and confirm all tests pass.
  - Run `npm test` and `npm run build` from `frontend/` and confirm both succeed.
  - Commit the working tree with a descriptive message, without modifying git config, without printing any secret values, and without touching `backend/chroma_data/`.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 21.6_

## Phase 6: Final Evaluation, Clean-Install & Security Verification, Submission Readiness

- [x] 30. Local deterministic eval re-run and comparison against Baseline_Local
  - Run `backend/tests/eval/run_baseline.py` in local mode (no `--live`) and write a new Phase 6 local results file in `backend/tests/eval/results/`; do not overwrite `baseline_local.json` or `baseline_live.json`.
  - Run `compare.py` against `baseline_local.json` and record every metric: retrieval recall, evolution coverage, citation accuracy, excerpt accuracy, unsupported claims, false refusals, injection compliance, cross-repo leakage, error mapping, header byte sizes, latency.
  - Write the local section of `backend/tests/eval/results/phase6_comparison.md` using only observed values.
  - Do not touch `backend/chroma_data/`; print no secret values.
  - _Requirements: 22.1, 22.2, 22.3, 22.7, 22.9_

- [x] 31. Budgeted live eval re-run and comparison against Baseline_Live
  - Depends on task 30.
  - Estimate remaining Groq daily tokens (about 200K per day) from earlier result files before running; record the estimate.
  - Run `run_baseline.py --live --skip-bench` with `--tpm-budget` and `--max-tokens`; if the budget cannot cover the full set, select a subset with `--only` or `--tag` and combine with `--merge-into`.
  - Record exactly which question ids ran, the token usage, the date and the mode; compare only those ids against the same ids in `baseline_live.json`.
  - If quota blocks the run, record it as partial or absent and leave affected metrics as "not run"; never estimate or invent numbers.
  - Append the live section to `phase6_comparison.md` (and a JSON twin if `compare.py` emits one).
  - _Requirements: 22.2, 22.3, 22.4, 22.5, 22.6, 22.7, 22.8, 22.9_

- [x] 32. Full test suite and build verification
  - Run `pytest` from `backend/` and record the exact passed, failed and skipped counts.
  - Run `npm test` and `npm run build` from `frontend/` and record the exact test count, file count and build result.
  - If anything fails, record the failure, fix the cause, and re-run before recording counts.
  - Can run in parallel with task 30.
  - _Requirements: 23.1, 23.2, 23.3, 23.4_

- [x] 33. Git hygiene and secret audit
  - Use `git status --ignored` and `git ls-files` to confirm `backend/.env`, `backend/chroma_data/`, `node_modules/`, `dist/`, `.hypothesis/`, `.pytest_cache`, `__pycache__` and the eval cache are untracked and ignored; confirm `.kiro/` and the root `LICENSE` are tracked and intact; record the `.vscode` decision and reason.
  - Fix only with `.gitignore` edits or `git rm --cached`, never deleting working copies.
  - Run `.kiro/hooks/secret_scan.py` over `git ls-files`, and search tracked files and `git log -p` for `gsk_`, `sk-`, `Bearer` and key-like assignments; report file:line and pattern type with values redacted, and triage false positives in test and regex files with a reason.
  - Write the findings to a Phase 6 audit section (for example `backend/tests/eval/results/phase6_audit.md`) without secret values.
  - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 25.1, 25.2, 25.3, 25.4, 25.5, 25.6_

- [x] 34. Clean-install verification in a temporary clone
  - Depends on tasks 32 and 33.
  - Commit any `.gitignore` or missing-file fixes locally first, then `git clone` the local repository into `%TEMP%`; confirm the clone has no `.env` and never copy `.env` into it.
  - In a new venv run `pip install -r backend/requirements.txt` and `pytest` (or a documented fast subset if the full run exceeds the timeout); in `frontend/` run `npm ci`, `npm test` and `npm run build`.
  - Start the backend with `GROQ_API_KEY` unset and confirm a clean one-line configuration error without a stack trace; fix the startup error handling if it fails.
  - Record results and remove the temporary clone.
  - _Requirements: 26.1, 26.2, 26.3, 26.4, 26.5, 26.6_

- [x] 35. Documentation accuracy update and submission guide
  - Depends on tasks 30, 31, 32 and 34.
  - Update `README.md` with the exact final pytest and `npm test` counts, the metrics table and before/after comparison from `phase6_comparison.md` (labelling subset or partial live results), and re-check the disclosure section for local MiniLM embeddings, Groq and edge-tts.
  - Re-check `.kiro/steering/tech-stack.md` and `.kiro/steering/product.md` against the final stack; confirm no user-visible "NecroCommit" copy.
  - Create `SUBMISSION.md` at the repo root with the verified pre-push checklist, the exact commands `git remote add origin <url>`, `git branch -M main` and `git push -u origin main`, the Groq daily quota note and the disclosure summary.
  - _Requirements: 27.1, 27.2, 27.3, 27.4, 27.5, 27.6, 28.1, 28.2, 28.5_

- [x] 36. Final checkpoint - Phase 6 complete
  - Re-run `pytest`, `npm test` and `npm run build` if docs or config changed after task 32, and update counts if they differ.
  - Commit the Phase 6 changes locally with a descriptive message; do not run `git push`, change remotes or modify git config.
  - Write the final report with run results, counts, audit outcome and the commands from `SUBMISSION.md`.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 23.1, 23.2, 23.3, 28.3, 28.4_

## Phase 7: Optional Chat-LLM Provider Fallback

- [x] 37. Fallback configuration settings and `.env.example`
  - Add optional `llm_fallback_api_key`, `llm_fallback_base_url` and `llm_fallback_model` (`str | None = None`) to `backend/config.py`, read from `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL`; leave the `groq_api_key` alias and `extra="ignore"` unchanged.
  - Add the three names with empty values to `.env.example`, with a comment giving the Gemini OpenAI-compatible URL and model as examples; no key values.
  - Confirm settings load unchanged when none of the three is present.
  - _Requirements: 29.1, 29.2, 29.4, 29.5, 29.6_

- [x] 38. Engine failover implementation
  - Depends on task 37.
  - In `backend/rag/engine.py`, split `_complete` into a per-provider call helper (client, model) that keeps the JSON-mode plain-text retry, and an outer step that fails over on `RateLimitError`, a 503 `APIStatusError`, `APITimeoutError` or `APIConnectionError` when the fallback is enabled.
  - Enable the fallback only when key, URL and model are all set; otherwise stay single-provider and log one warning naming the missing variable.
  - Build the primary client with `max_retries=0` when the fallback is enabled and with `llm_max_retries` otherwise; build the fallback client with `llm_max_retries` and `llm_timeout_s`; accept an optional injectable `fallback_client`.
  - Do not fail over on 400, 401 or 403; if both providers fail, raise `from_llm_error` of the fallback's error.
  - Log one line per answer naming `primary` or `fallback` and the model, with no keys, prompts or commit text; leave routes, headers and response fields unchanged.
  - _Requirements: 29.2, 29.3, 30.1, 30.2, 30.3, 30.4, 30.5, 31.1, 31.2, 31.3, 31.4, 31.5, 31.6, 32.1, 32.3, 32.4, 32.5_

- [x] 39. Unit tests for failover
  - File: `backend/tests/test_llm_fallback.py`, using `stub_client`, `contract_reply`, `engine_settings`, `make_store`, `build_and_ingest` and `patch_embeddings` from `backend/tests/phase2_support.py`; no network calls.
  - Cover: primary success with the fallback never called; fallback answer returned after `RateLimitError`; fallback answer returned after `APITimeoutError`; both providers 429 gives the clean 429; fallback not configured gives the clean 429; 400 and 401 do not fall back; an unverifiable fallback quote is dropped; incomplete fallback settings stay single-provider.
  - _Requirements: 30.1, 30.2, 30.3, 30.4, 31.4, 31.5, 32.1, 32.2, 33.3, 33.4_

- [x] 40. Docs and steering disclosure update
  - Update the README "Data & external services" section: when the fallback is configured, that provider receives the same question text and retrieved commit and diff excerpts as Groq, only after a transient Groq error, and never receives audio.
  - Update the data-disclosure bullets and stack list in `.kiro/steering/tech-stack.md` and `.kiro/steering/product.md`, describing the fallback as optional; no user-visible "NecroCommit" copy.
  - Can run in parallel with task 39.
  - _Requirements: 33.1, 33.2_

- [x] 41. Final checkpoint - Phase 7 complete
  - Run `pytest` from `backend/` and report the exact passed, failed and skipped counts.
  - Commit the Phase 7 changes locally with a descriptive message; do not run `git push`, change remotes or modify git config.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 29.6, 33.5_

## Phase 8: Product Refinement & Release Readiness Sprint

- [x] 42. Provider health and cooldown module with tests
  - Create `backend/rag/provider_health.py` with `ProviderHealth`, an injectable clock, a `threading.Lock`, `parse_retry_after`, `parse_reset_duration`, `extract_hint`, `classify`, `record_failure`, `record_success`, `remaining` and `soonest_reset`, using the durations and caps in the design.
  - Write `backend/tests/test_provider_health.py` with example tests for each parser form and each cooldown kind, plus hypothesis tests for Properties 19 to 22 (tag format `# Feature: necrocommit, Property <N>: <text>`, `max_examples=100`), including a threaded concurrency test.
  - **Property 19: Reset duration round trip**
  - **Property 20: Cooldown bounds**
  - **Property 21: Cooldown expiry follows the clock**
  - **Property 22: Concurrent updates stay consistent**
  - _Requirements: 34.1, 34.2, 34.3, 34.4, 34.5, 34.6, 34.7, 34.8, 34.9, 34.10, 34.11, 34.12, 34.13_

- [x] 43. Engine integration: SDK settings, cooldown routing, diagnostics, telemetry and failover matrix
  - Depends on task 42.
  - In `backend/rag/engine.py`, pass explicit `timeout` to both clients, set the primary `max_retries` to 0 when the fallback is enabled and to `llm_max_retries` otherwise, and set the fallback `max_retries` to 0; accept an injectable `ProviderHealth`.
  - Route through the cooldown flow in the design: skip a provider in Cooldown, record failures and successes, raise one `ServiceError` with the soonest `Retry-After` when both are unavailable.
  - Treat 400, 401, 403, 404 and 422 as non-transient: no retry, no cooldown, no Failover. Add a non-secret code for 404 and 422 in `backend/errors.py` and keep existing codes unchanged.
  - Emit one sanitized telemetry record per provider call with provider, model, latency in ms, fallback reason and outcome.
  - Update the Phase 7 test in `backend/tests/test_llm_fallback.py` that asserts the fallback client retry count.
  - Write `backend/tests/test_provider_failover.py` with stub clients and an injected clock covering: primary success with no fallback call; 429 failing over to a verified fallback answer; `Retry-After` skip during Cooldown and primary retry after the clock advances; quota exhaustion versus short throttle; 400, 401 and 403 with no fallback and no cooldown; malformed and unverified fallback output rejected and never shown as verified; both providers failing with `Retry-After`; a hypothesis test for Property 23.
  - **Property 23: Non-transient errors never cool down**
  - _Requirements: 35.1, 35.2, 35.3, 35.4, 35.5, 35.6, 35.7, 35.8, 36.1, 36.2, 36.3, 36.4, 37.1, 37.2, 37.3, 37.4, 37.5_

- [x] 44. Fallback model validation tool and one live run
  - Depends on task 43.
  - Create `backend/tools/validate_fallback.py` as a manual script, never imported by pytest, following the design: missing-variable exit, `models.list()` check with candidate ids on mismatch and a non-zero exit, a smoke call with the engine's request shape through a shared helper, schema parse and Evidence_Verifier check on a fixture of at most three commits, sanitized output.
  - Add an optional engine startup warning for an unlisted model behind a runtime flag, with no network call in tests; add a pytest that checks the tool module is not collected and the engine makes no network call at construction.
  - Run the tool once live. Record the listed model count, whether the configured model is valid, latency, the smoke result and the verifier result. If the model is invalid, record the candidate ids and recommend a change. Do not edit `backend/.env`, and print no key or base URL query.
  - _Requirements: 38.1, 38.2, 38.3, 38.4, 38.5, 38.6, 38.7, 38.8, 38.9_

- [x] 45. Brand recolour across Logo and SVG assets
  - Apply the Kin_Palette fills in `frontend/src/components/Logo.tsx` and in `favicon.svg`, `apple-touch-icon.svg`, `gitkin-mark.svg`, `gk-monogram.svg` and `gitkin-wordmark.svg` under `frontend/public/`; keep the Phase 5 G and K path data unchanged and add no filter, shadow, glow or divider.
  - Update the Logo tests: G and K paths present in the wordmark, "Kin" lavender, no `filter`, no divider; add a test that scans the five SVG files for the palette and for forbidden elements.
  - Record in `SUBMISSION.md` notes (finalised in task 50) that the geometry was not verified against approved artwork.
  - _Requirements: 40.1, 40.2, 40.3, 40.4, 40.5, 40.6_

- [x] 46. Built with Kiro, starter questions and compact repository summary
  - Replace "Powered by Kiro" with "Built with Kiro" in the TopBar and any other UI copy; update only the affected test assertions.
  - Add a `StarterQuestions` component with 3 or 4 predefined questions, shown after a successful ingest, each calling `askTyped`, with no LLM call at render.
  - Replace the verbose ingestion counters with a summary line (repository name and commit count) and a "Details" toggle using `aria-expanded` and `aria-controls` that holds the existing counters.
  - Add tests: starter clicks call `askTyped` with the question text; no network call before a click; toggle state and `aria-expanded`; counters hidden when collapsed.
  - _Requirements: 41.1, 41.3, 42.1, 42.2, 42.3, 42.4, 42.5, 42.6, 42.7_

- [x] 47. Sticky controls, contrast, motion and graceful-degradation tests
  - Depends on task 46 for `App.tsx` and stylesheet edits.
  - Make the voice card control row sticky so Stop and the playback controls stay reachable; raise secondary text tokens to at least 4.5:1 against `#0D0B14`; adjust spacing at token level.
  - Add CSS-only keyframes for the status indicator and the mic listening state, driven by existing state classes, and a `prefers-reduced-motion: reduce` block that disables them.
  - Add a vitest contrast test that parses the stylesheet tokens and computes WCAG ratios (Property 24), a test that the reduced-motion block exists, and tests that STT failure leaves typed input usable and TTS failure still shows the answer text, using mocked `fetch`.
  - **Property 24: Contrast threshold**
  - _Requirements: 39.1, 39.2, 39.3, 43.1, 43.2, 43.3, 43.4, 43.5, 43.6_

- [x] 48. Evaluation harness provider forcing and live Groq versus Gemini comparison
  - Depends on tasks 43 and 44. This is a live task; run it alone and sequentially.
  - Create `backend/tests/eval/run_provider_compare.py` with `--provider primary|fallback`, `--questions`, `--tpm-budget` and `--failover`; reuse `scoring.py` and the Phase 6 helpers; leave `questions.json` and `scoring.py` unchanged; pass every answer through the Evidence_Verifier.
  - Run q01, q04, q07, q10, q13, q16, q19 and q22 on each provider with the same evidence, then run the forced-failover case with an injected local 429 and the real fallback. Write results under `backend/tests/eval/results/phase8_*`.
  - Record only observed numbers, quota limits hit and skipped questions. Add mocked tests for argument parsing and the injected-429 path with no network.
  - _Requirements: 44.1, 44.2, 44.3, 44.4, 44.5, 44.6, 44.7_

- [x] 49. Substantial real repository evaluation
  - Depends on task 43. This is a live task and runs after task 48.
  - Pick a public Python library with several hundred commits and real refactors, clone it into `%TEMP%`, and record the URL and HEAD SHA.
  - Ingest with a temporary persist directory, either through the pipeline directly or `/ingest` with `REPO_ALLOWED_ROOTS` set to the temp folder; never touch `backend/chroma_data/`. Record time, chunk count and errors.
  - Ask about five history questions within quota; record each question, verifier outcome and whether each cited SHA exists in the clone (`git cat-file -e`). Record skipped questions with the reason. Save a short results file under `backend/tests/eval/results/`.
  - _Requirements: 45.1, 45.2, 45.3, 45.4, 45.5_

- [x] 50. Documentation, steering and SUBMISSION.md
  - Depends on tasks 44, 48 and 49.
  - README: test taxonomy (Deterministic_Tests, Mocked_Integration_Tests, Live_Evaluations and their network needs), fallback and Cooldown behaviour, worst-case latency, Validation_Tool usage, external-service disclosure, "Built with Kiro", `TTS_API_KEY` documented as unused with a removal recommendation, and counts that match the last run.
  - Update steering files and `SUBMISSION.md` with Phase 8 results, the unverified logo geometry, and the limit that dev servers were not run for manual UI checks. Keep `.env.example` names only; do not edit `backend/.env`.
  - Verify each README claim against the code.
  - _Requirements: 41.2, 46.1, 46.2, 46.3, 46.4, 46.5, 46.6_

- [x] 51. Final checkpoint - Phase 8 complete
  - Run `pytest` from `backend/`, `npm test -- --run` and `npm run build` from `frontend/`, and record exact counts.
  - Commit locally with a descriptive message; do not run `git push`, change remotes or modify git config.
  - Prepare the ten-section final report data: implementation summary; files modified; provider failover test matrix with actual outcomes; before and after evaluation; regression counts; build status; manual UI and accessibility verification (limited, automated checks used); remaining defects and risks; git status and commits; GO, CONDITIONAL GO or NO-GO.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 43.5, 47.1, 47.2, 47.3, 47.4, 47.5_

## Phase 9: Critical Inference Reliability & Token Efficiency

- [x] 52. Gemini diagnosis tool and one bounded live run
  - Create `backend/tools/diagnose_gemini.py` as a manual script never collected by pytest: the five ordered checks, the 15-call cap with backoff, model ids taken only from native discovery with `generateContent`, header-only keys, a `sanitize` function, the eight-category classifier, and the report writer for `backend/tests/eval/results/phase9_gemini_diagnosis.md`.
  - Write mocked tests for the classifier, key redaction, call-cap enforcement and the not-collected check, with no network.
  - Run the tool once live with the configured key, make no paid calls, and end the report with one outcome: native works and compat does not, or no working path. Do not edit `backend/.env`.
  - **Property 25: Gemini failure classification is total**
  - **Property 26: Secrets never appear in diagnosis output**
  - _Requirements: 48.1, 48.2, 48.3, 48.4, 48.5, 48.6, 48.7, 48.8_

- [x] 53. Native Gemini adapter or documented blocker
  - Depends on task 52. Either outcome completes this task.
  - If the diagnosis shows native works and compat does not: add `LLM_FALLBACK_API_STYLE` (`openai` default, `gemini_native`) to `backend/config.py` with a validator, create `backend/rag/gemini_native.py` with message conversion, JSON mode, header-only key and error mapping, select it in `engine.py` for the fallback, and add `LLM_FALLBACK_API_STYLE` name to `.env.example`. Write mocked tests for request shape, a fixture reply, error mapping, default unchanged behaviour and verifier use.
  - If no working Gemini path exists: write no adapter, record the blocker and the exact categories in the results file, keep the fallback disabled unless the owner configures it, and make `.env.example` comments and README text state that the fallback is unverified. Add a test that the engine with fallback unset makes no fallback call.
  - Do not edit `backend/.env`.
  - **Property 27: Native message conversion preserves content**
  - **Property 28: Native error mapping agrees with provider classification**
  - _Requirements: 49.1, 49.2, 49.3, 49.4, 49.5, 49.6, 49.7, 49.8, 49.9_

- [x] 54. Token profiling: offline breakdown and live usage
  - Create `backend/tests/eval/profile_tokens.py` as a manual script never collected by pytest: build the exact prompts for q01, q04, q07, q10, q13, q16, q19 and q22 offline through the engine prompt builder, count with the Token_Approximation, split into system instruction, commit metadata, diff and evidence, and duplicate text, and rank the contributors.
  - Reuse `usage` from `phase8_provider_primary.json` where recorded; otherwise make at most one live Groq call per question and record prompt, completion and reasoning tokens, JSON overhead and any plain-text retry.
  - Write `results/phase9_token_profile.md` and `.json`, naming the counting method and stating that offline counts are approximate.
  - Write a mocked test for the splitter and duplicate detector on a small fixture.
  - _Requirements: 50.1, 50.2, 50.3, 50.4, 50.5, 50.6, 50.7, 50.8_

- [x] 55. Prompt and evidence optimisation with output-limit and reasoning settings
  - Depends on task 54 for the measured contributors and on task 53 for `engine.py`. Implement only what the profile supports and record each skipped candidate.
  - Create `backend/rag/prompt_budget.py` with the evidence dedupe, `classify_question` and the named Evidence_Budget constants; wire them into `_build_prompt` in `backend/rag/engine.py`; reduce instruction wording and repeated metadata only where profiled; keep verbatim diff excerpts and all eleven contract rules.
  - Add `LLM_MAX_OUTPUT_TOKENS` and `LLM_REASONING_EFFORT` to `backend/config.py` with validators, default unset; send the limit on every provider call and `reasoning_effort` on Groq calls only; add the names to `.env.example`. Measure `reasoning_effort` on the eight questions and change the default only if quality is equal and reasoning tokens drop.
  - Write deterministic tests: request shape unchanged when settings are unset, dedupe, determinism and bounds of the classification, contract-phrase check, and settings validation. The existing 308 backend tests must pass.
  - **Property 29: Evidence dedupe preserves every distinct line and every citation key**
  - **Property 30: Dedupe is idempotent**
  - **Property 31: Question classification and budget are deterministic and bounded**
  - **Property 32: Prompt builder keeps the contract rules**
  - **Property 33: Output limit and reasoning settings are applied only when set**
  - **Property 34: Invalid reasoning effort is rejected**
  - _Requirements: 51.1, 51.2, 51.3, 51.4, 51.5, 51.6, 51.7, 51.8, 51.9, 51.10, 51.11, 51.12_

- [x] 56. Quota-aware preflight, rate-limit header tracking and zero-hint fix
  - Depends on task 55, because both edit `engine.py` and the prompt token estimate.
  - In `backend/rag/provider_health.py` add `update_quota`, `quota_remaining` and `last_failure_kind` under the existing lock, and make a `rate_limited` failure with hint 0 a 1 second cooldown.
  - In `backend/rag/engine.py` read the Groq token headers through `with_raw_response` (with a fallback wrapper for stub clients), run the Preflight_Check (call, wait up to 10 s with an injectable sleep, fallback, or 429 with `Retry-After`), and choose 429 or 503 for a dual failure from the last failure kinds. Keep bounded retries and add no frontend change.
  - Write `backend/tests/test_quota_aware.py` with mocked tests for header parsing, missing headers, each preflight decision, the wait, the zero-hint dual failure and a threaded test. The existing tests must pass.
  - **Property 35: Quota header parsing round trip**
  - **Property 36: Preflight decision is consistent with the tracker**
  - **Property 37: Zero-hint rate limit is recorded and reported as 429**
  - **Property 38: Final error status follows the failure kinds**
  - **Property 39: Concurrent quota updates stay consistent**
  - _Requirements: 52.1, 52.2, 52.3, 52.4, 52.5, 52.6, 52.7, 52.8, 52.9, 52.10, 52.11, 52.13_

- [x] 57. Live before and after on the eight questions and real-repo questions
  - Depends on tasks 55 and 56. This is a live task; run it alone.
  - Run q01, q04, q07, q10, q13, q16, q19 and q22 with the Phase 9 engine using `run_provider_compare.py`; compare with `phase8_provider_primary.json`; report prompt and completion tokens separately, total reduction, citation precision and recall, fact recall, refusal accuracy, verified and dropped claims, p50 and p95 latency, and provider errors. Repeat once if quota allows and report the spread.
  - Run about three itsdangerous (`672971d`) questions against a store cached outside `backend/chroma_data/` and the repository; skip with a recorded reason if quota blocks.
  - Measure total latency for a locally injected primary failure followed by a fallback answer, or record it as blocked if task 53 found no working fallback.
  - Write `results/phase9_*` files. Leave `questions.json` and `scoring.py` unchanged. Record only observed numbers.
  - _Requirements: 52.12, 53.1, 53.2, 53.3, 53.4, 53.5, 53.6, 53.7, 53.8_

- [x] 58. Sustained live session of at least 20 questions
  - Depends on task 57. This is a live task; run it alone and plan the token budget first.
  - Create `backend/tests/eval/run_sustained_session.py` as a manual script never collected by pytest, driving `/rag/answer` and `/audio/stt` through the FastAPI `TestClient` with one persistent `shared_health()` and no cooldown reset.
  - Include typed simple, multi-commit and insufficient-evidence questions, intervals of 10 to 30 seconds, one burst of 5, voice questions synthesised with edge-tts and converted with ffmpeg when available (otherwise record voice as limited), and a forced primary 429 with the real fallback when task 53 established one (otherwise record it as blocked).
  - Stop when the planned budget is spent. Write `results/phase9_sustained_session.md` and `.json` with success rate, tokens, routing, latency, recovery and errors. Do not touch `backend/chroma_data/`.
  - Write a mocked test for the plan builder and budget stop, with no network.
  - _Requirements: 54.1, 54.2, 54.3, 54.4, 54.5, 54.6, 54.7, 54.8, 54.9, 54.10_

- [x] 59. Documentation, regression run and final checkpoint
  - Depends on tasks 52 to 58, and on tasks 60, 61, 62, 63 and 64, which run before it.
  - README, steering files, `.env.example` (names only) and `SUBMISSION.md`: the new variables, quota-aware behaviour, the Gemini outcome (stated honestly if blocked), measured results and the limits of the live runs. Verify each claim against the code and result files.
  - Run `pytest` from `backend/`, `npm test -- --run` and `npm run build` from `frontend/`, record exact counts against 308 and 179, and investigate and fix any reproducible regression. Make no unrelated frontend change.
  - Commit locally with a descriptive message; do not run `git push`, change remotes or modify git config.
  - Prepare the ten-section final report data: Gemini and Groq causes; native versus compat results; a working configuration; token breakdown; optimisations with code references; before and after metrics; sustained session; live forced failover; limitations and regression results; release recommendation from measured evidence.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 49.8, 55.1, 55.2, 55.3, 55.4, 55.5, 55.6, 55.7, 55.8, 55.9_

- [x] 60. Fix preflight refill, call-first margin, fallback health and circuit breaker
  - Depends on tasks 56 and 58, and runs before task 59. Fixes the three defects found in the task 58 session (stale window, routing to an unhealthy fallback, rejecting instead of calling).
  - In `backend/rag/provider_health.py` add the linear refill read (`min(limit, remaining + (limit - remaining) * elapsed / reset_total)` with the injectable clock, snapshot when the limit is unknown), a per-provider Failure_Streak with escalating cooldowns of 30, 60, 120, 240 and 600 s (cap) that a longer Retry-After overrides and a success resets, and a fallback-ready check that also requires a streak of zero. Keep everything under the existing lock.
  - In `backend/rag/engine.py` change the preflight to call the primary unless it is in a 429 cooldown or the estimate exceeds the refilled remaining by more than 15 percent, add the single bounded wait of at most 20 s with `asyncio.sleep` when the fallback is not ready, and log one sanitized preflight decision line with reason and streak count. Change no route, response field, header or env var name.
  - Write `backend/tests/test_preflight_fix.py` with deterministic tests for refill math, the margin rule, unhealthy-fallback exclusion, breaker escalation, cap and reset, the bounded wait, a threaded streak test and a mocked replay of the task 58 failure sequence. Update a task 56 test only where the old behaviour was the defect and document each change in the test file. All existing tests must pass.
  - **Property 40: Refilled remaining is monotone and bounded**
  - **Property 41: Breaker cooldown escalates, is capped and resets**
  - **Property 42: Call-first margin rule**
  - _Requirements: 56.1, 56.2, 56.3, 56.4, 56.5, 56.6, 56.7, 56.8, 56.9, 56.10, 56.11, 56.12, 56.13, 56.14, 56.15, 56.16, 56.17, 56.18_

- [x] 61. Re-run the sustained live session after the fix
  - Depends on task 60. This is a live task; run it alone and plan the token budget first (about 45K tokens, with about 119K already used today).
  - Use `backend/tests/eval/run_sustained_session.py` with seed 20240601 and the same 21-question plan, one persistent `shared_health()` with no resets, the real configured fallback and the same forced-failover attempts (at most 2 questions, at most 1 retry each). Do not touch `backend/chroma_data/`.
  - Write `results/phase9_sustained_session_after.md` and `.json`, and keep the earlier session files. Compare with the first session: success rate, errors by cause, routing, tokens, latency, burst behaviour and recovery. Record only observed numbers.
  - Stop on a daily-limit 429 and report the partial results.
  - Where quota allows, also run once with the fallback disabled in a process-local settings copy (about 45K more tokens), and record the outcome. If it does not fit, skip it and state that and why.
  - _Requirements: 56.19, 56.20, 56.21_

- [x] 62. Rate-limit hints override breaker escalation
  - Depends on tasks 60 and 61. Fixes the defect confirmed by the task 61 re-run (`phase9_sustained_session_after.md`, `phase9_sustained_compare.md`): a 429 with an injected Retry-After of 1 s on the second consecutive primary failure became a 60 s primary cooldown, and with the fallback in a 240 s cooldown, 4 answerable questions were refused locally in about 0.55 s while Groq was healthy.
  - In `backend/rag/provider_health.py`, when a failure is a rate limit (429 `rate_limited`) with an explicit provider reset hint (`Retry-After` or `x-ratelimit-reset-*`), set the cooldown to the hint within the existing short-throttle and quota caps, and skip the breaker escalation step. Still record the Failure_Streak for telemetry. Keep escalation for `unavailable`, `timeout` and `connection` failures and for 429s without a usable hint. Leave the quota-exhausted classification and caps unchanged. Keep everything under the existing lock. Change no route, response field, header or env var name, and do not touch `backend/chroma_data/`.
  - Add the tests to `backend/tests/test_preflight_fix.py` or a new `backend/tests/test_breaker_hint.py`: a 429 with Retry-After 1 on streak 2 or more gives a 1 s cooldown; a 503 streak still escalates; a mocked replay of the task 61 sequence (injected 429 with a 1 s hint, then the next question after 2 s) calls Groq and answers while the fallback is in a long cooldown. Update a task 60 test only where it encoded escalation over an explicit 429 hint, and document each change and why in the test file. All existing tests must pass.
  - **Property 43: Rate-limit hint sets the cooldown regardless of streak**
  - _Requirements: 57.1, 57.2, 57.3, 57.4, 57.5, 57.6_

- [x] 63. Groq-only sustained live session and three-way comparison
  - Depends on task 62. This is a live task; run it alone and plan the token budget first (about 40K tokens, with about 157K already used today).
  - Run `backend/tests/eval/run_sustained_session.py` with `--no-fallback`, seed 20240601 and the same 21-question plan, with one persistent `shared_health()` and no resets. Keep the injected 429 on the 2 forced-failover questions: with no fallback each should return a clean 429 with Retry-After, and the next question should recover. Tag the run `phase9_sustained_session_nofallback` and write its `.md` and `.json` under `backend/tests/eval/results/`. Keep the earlier session files and do not touch `backend/chroma_data/`.
  - Stop immediately on a daily-limit 429 (TPD) and report the partial results. Do not intentionally exhaust the quota. If the remaining budget is uncertain, the runner's existing budget stop applies.
  - Append to `backend/tests/eval/results/phase9_sustained_compare.md` a comparison of all three sessions (before the fix, after task 60, Groq-only after task 62): success rate, errors by cause, routing, tokens, latency, burst behaviour and recovery. Record only observed numbers.
  - _Requirements: 57.7, 57.8, 57.9, 57.10_

- [x] 64. Fix rate-limit hint selection, quota classification and the runner stop rule
  - Depends on task 63 and runs before task 59. Fixes the defect confirmed by the task 63 live run (`results/phase9_sustained_session_nofallback.md`): a tokens-per-minute 429 ("Limit 8000, Used 3481, Requested 6144, retry in 12.2s", no daily-limit text) produced a 1,296 s cooldown, because `extract_hint()` returns the largest of `retry-after`, `x-ratelimit-reset-requests` and `x-ratelimit-reset-tokens`, and `classify()` labels a 429 `quota_exhausted` whenever that hint exceeds 120 s.
  - In `backend/rag/provider_health.py`, change hint selection for a 429 to this order: `retry-after` when present and parseable; otherwise the reset header of the exhausted dimension (tokens when `x-ratelimit-remaining-tokens` is 0, is below the request's need, or the message names tokens; requests when `x-ratelimit-remaining-requests` is 0 or the message names requests); otherwise a "try again in Xs" duration parsed from the message (for example `12.2s` and `1m30.5s`); otherwise the smallest available reset header. Never take the maximum across unrelated buckets.
  - Classify a 429 as `quota_exhausted` only when the message names a daily limit (TPD, RPD, "per day" or daily) or the selected hint exceeds the short-throttle cap. Keep the existing `extract_hint` Retry-After behaviour for non-429 uses and keep existing tests passing. Change an existing test only where it encoded max-across-buckets, and document each change and its reason in the test file. Keep everything under the existing lock. Change no route, response field, header or env var name.
  - In `backend/tests/eval/run_sustained_session.py`, change the stop rule so a TPM 429 does not count as a daily limit and the session stops only on a daily-limit message.
  - Investigate offline why Groq's "Requested 6144" exceeds the engine's estimate (prompt about 3.4K plus 1,200 expected completion), using only existing recorded data. A likely cause is that Groq reserves the model's default max completion when `max_completion_tokens` is unset. Record the finding in the design addendum or the results notes and, only if the data supports it, recommend setting `LLM_MAX_OUTPUT_TOKENS` so the TPM reservation matches real usage. Do not change any default without evidence.
  - Write `backend/tests/test_hint_selection.py` with deterministic tests and no network: a replay of the q20 headers and message (TPM 429 with Retry-After of about 12 to 13 s and a long reset-requests) classifies as `rate_limited` with a cooldown of about 12 to 13 s; a TPD message gives `quota_exhausted`; a case with only a long reset-requests and remaining-requests 0 gives quota or the long hint, as designed; message parsing of "try again in 12.2s" and "try again in 1m30.5s"; and an offline test that the runner stop rule ignores a TPM 429 and stops on a daily-limit message.
  - Make no live calls and do not touch `backend/chroma_data/`.
  - **Property 44: Selected hint never exceeds Retry-After**
  - _Requirements: 58.1, 58.2, 58.3, 58.4, 58.5, 58.6, 58.7, 58.8, 58.9_

## Phase 10: Final Release Checkpoint (feature freeze)

- [x] 65. Release configuration
  - Feature freeze: no new features, no UI polish, and code changes only for a reproducible release-blocking defect. Do not touch `backend/chroma_data/`, and do not stop or restart the user's dev servers (uvicorn and vite need a manual restart to pick up `.env` changes).
  - Edit `backend/.env` with a script that never prints contents or values: rename `OPENAI_API_KEY` to `GROQ_API_KEY` with a byte-identical value, remove the `TTS_API_KEY` line, and comment out the three `LLM_FALLBACK_*` lines. Create no backup file. Leave `LLM_REASONING_EFFORT` and `LLM_MAX_OUTPUT_TOKENS` unset.
  - Verify through `config.Settings()`: `groq_api_key` is set (boolean only), `fallback_enabled` is False, the reasoning and output settings are None, and the model is `openai/gpt-oss-120b`.
  - _Requirements: 59.1, 59.2, 59.3, 59.4, 59.5, 59.6, 59.7_

- [x] 66. Final live reliability check
  - Depends on task 65. This is a live task; run it alone with a budget of about 30K tokens or less.
  - Read the Groq quota first (one minimal call reading `x-ratelimit-*` headers, or the recorded usage). Then run 8 to 10 questions through `TestClient` on `main.app` with a temp Chroma store, a persistent `shared_health()` with no resets and Groq only: basic, history, evidence-insufficient and at least 1 voice question through `/audio/stt`.
  - Verify consecutive questions in one app instance; an injected TPM-style 429 (`retry-after` about 12 s, long `x-ratelimit-reset-requests`, tokens message) gives a cooldown equal to the `retry-after` and no quota cooldown; the next eligible request recovers; no fabricated answer or unsupported citation (dropped-claims accounting and SHA-in-repo checks); and earlier turns survive a recoverable error, by naming the existing frontend tests that cover it, with no frontend change.
  - Report injected failures separately from genuine provider failures. Stop on a daily-limit 429 with no repeated retries. Write `backend/tests/eval/results/release_check.md` and `.json` with observed numbers only.
  - _Requirements: 59.8, 59.9, 59.10, 59.11, 59.12, 59.13_

- [x] 67. Final repository verification, docs touch-up, local commit and push commands
  - Depends on task 66.
  - Re-run the full backend pytest, `npm test` and `npm run build`, and confirm 453, 179 (18 files) and OK. Check `git status` and the `tasks.md` and `tasks.meta.json` completion state. Confirm the MIT `LICENSE`, tracked `.kiro` artifacts, README install instructions and `SUBMISSION.md`, and that `.env`, `chroma_data`, `node_modules` and `dist` are excluded.
  - Confirm the docs describe the Gemini fallback as experimental and not verified live, with no claim of universal accuracy, unlimited capacity or successful live failover. Update `README.md` and `SUBMISSION.md` only for the release-check results and the final configuration notes.
  - Create one local commit, do not push, and print the exact push commands (no remote exists; the branch is `main`).
  - _Requirements: 59.14, 59.15, 59.16, 59.17, 59.18, 59.19, 59.20, 59.21_

## Phase 11: Multi-Provider Free Inference Reliability

- [x] 68. Provider validation tool and live validation of all candidates (live)
  - Create `backend/tools/validate_providers.py`, modelled on `validate_fallback.py`, never collected by pytest and never writing `.env`. For each candidate (Groq 120b, Groq 20b, Cloudflare 120b, SambaNova 120b, OpenRouter free) check account eligibility and free quota, make one minimal call and one JSON call, then run 2 to 3 GitKin questions through the contract and verifier on a temporary Chroma store. Record latency, tokens, schema validity and citation quality.
  - For OpenRouter use `GET /api/v1/key` and the `/models` pricing fields, and if the 120b free model is unavailable choose a zero-price model that supports JSON output. Leave Gemini disabled.
  - Enforce a bounded call budget per candidate and per run, reject a failing candidate without re-testing, and use no billing, paid credits, second account or key rotation. Never print or log credentials, account ids or full URLs.
  - Write `backend/tests/eval/results/phase11_provider_validation.md` and `.json`, then choose the final Provider_Chain from the accepted providers.
  - _Requirements: 60.1, 60.2, 60.3, 60.4, 60.5, 60.6, 60.7, 60.8, 60.9, 60.10, 60.11, 60.12_

- [x] 69. Provider registry and config
  - Depends on task 68.
  - Add `backend/rag/providers.py` with `ProviderDefinition` and built-in definitions for the accepted providers. Extend `backend/config.py` with `LLM_PROVIDERS`, `LLM_REQUEST_DEADLINE_S` (default 45), `LLM_MAX_PROVIDER_ATTEMPTS`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `SAMBANOVA_API_KEY`, `OPENROUTER_API_KEY` and the cache settings, and a loader that skips unknown or credential-less ids with a warning naming only the id.
  - Add the zero-price guard: an OpenRouter model passes only with a `:free` suffix or a recorded zero-price check, otherwise config load rejects it. Keep Legacy_Mode unchanged when `LLM_PROVIDERS` is unset.
  - Write offline tests for ordering, Legacy_Mode, skipped providers and the guard. Add the new variable names, with no values, to `.env.example`.
  - _Requirements: 61.1, 61.2, 61.3, 61.15, 61.16, 61.17, 61.18_

- [x] 70. Ordered chain routing in the engine
  - Depends on task 69.
  - Key `ProviderHealth` by Provider_Id with `primary` and `fallback` aliases, scope Groq windows per model, and add the `invalid_output` outcome with a short escalating cooldown and a `soonest_retry_after` helper.
  - Turn `_complete` into a sequential loop over eligible providers with the attempt cap, the Request_Deadline, per-attempt timeout equal to the smaller of the provider timeout and the remaining deadline, SDK `max_retries=0` in Chain_Mode, per-provider parameter profiles, and one telemetry line per attempt with no secret. Treat invalid structured output as a provider failure that fails over inside the deadline, and keep a verifier-dropped answer as a final refusal. Return one 429 or 503 with the soonest Retry-After when all providers are unavailable. Keep Legacy_Mode and all API fields unchanged.
  - Write mocked tests with stub clients for the full matrix: primary success, 429 then second, two failures then third, invalid-output failover, all unavailable, deadline and attempt caps, no retry of an exhausted provider, cooldown and recovery, and telemetry without secrets. Confirm the existing tests pass, and record any minimal test change.
  - _Requirements: 61.4, 61.5, 61.6, 61.7, 61.8, 61.9, 61.10, 61.11, 61.12, 61.13, 61.14, 62.1, 62.2, 62.3, 62.4, 62.5, 62.6, 62.7, 62.8_

- [x] 71. Verified-answer cache, or documented deferral
  - Depends on task 70. Lower priority.
  - Check which revision marker the collection metadata offers (HEAD SHA, ingest count or time). If a safe key can be built without touching `backend/chroma_data/` or any collection name, add `backend/rag/answer_cache.py` (bounded LRU and TTL, off by default) keyed by `repo_id`, revision, normalized question, selected SHAs hash and contract version hash. Store only answered or partial responses with all claims verified, never refusals or errors, and invalidate on re-ingest. Log cache hits and count them separately in evaluations, and disable the cache in evaluation runs.
  - Write offline tests for hit, miss, eviction, TTL, repository isolation, re-ingest invalidation and not caching failures.
  - If the cache is judged risky, skip the code and record the reason and the decision in the design Decisions list and the README. Either outcome completes this task.
  - _Requirements: 63.1, 63.2, 63.3, 63.4, 63.5, 63.6, 63.7, 63.8, 63.9, 63.10_

- [x] 72. Live acceptance: forced failover, voice and isolation (live)
  - Depends on task 71.
  - Add a manual harness under `backend/tests/eval/` (never collected by pytest) that drives `main.app` through `TestClient` with a temporary Chroma store and one persistent `shared_health()`. Cover primary success, a real secondary answer after an injected primary 429, a third-provider answer after injection on both, cooldown and recovery, injected invalid structured output, injected all-unavailable, and repository isolation across providers.
  - Cover voice: edge-tts audio converted by ffmpeg through `/audio/stt`, a verified answer, and `POST /tts/stream` returning audio bytes.
  - Report injected and genuine failures separately, count only verified answers and correct refusals as success, stop a provider after a daily-limit 429, and write `phase11_acceptance.md` and `.json` with observed numbers only.
  - _Requirements: 64.1, 64.2, 64.3, 64.7, 64.8, 64.10, 64.11_

- [x] 73. Live sustained session and judge-like sessions (live)
  - Depends on task 72.
  - Run one session of at least 20 consecutive questions in one app instance with no artificial pacing, then three fresh-app sessions of about 6 to 8 questions each. Include simple fact, multi-commit and evidence-insufficient questions. Reuse `run_sustained_session.py` where it fits, with the cache off.
  - Record success rate, p50 and p95 latency, failovers by provider and any genuine failure in `phase11_acceptance.md` and `.json`, with injected and genuine failures separate.
  - _Requirements: 64.4, 64.5, 64.6, 64.7, 64.8, 64.9, 64.10, 64.11_

- [x] 74. Docs, regression, local commit and report data
  - Depends on task 73.
  - Update `README.md` and `.env.example` with free-provider setup steps and the disclosure that Cloudflare, SambaNova and OpenRouter receive the same system prompt, question text and retrieved excerpts as Groq and never receive audio. State that free limits differ per provider and can change, and that live results are single samples. Keep the Gemini fallback described as off and not verified live.
  - Run the full backend pytest, `npm test` and `npm run build` and report observed counts. Confirm the frontend, `backend/chroma_data/`, API contracts, verifier and frozen eval artifacts are unchanged and `backend/.env` is untracked.
  - Create one local commit with no push, and collect the data for the 10-section final report from the validation and acceptance result files.
  - _Requirements: 65.1, 65.2, 65.3, 65.4, 65.5, 65.6, 65.7, 65.8_

## Phase 12: P0 Browser Audio Playback Fix (SourceBuffer race)

- [x] 75. Root-cause confirmation with an asynchronous SourceBuffer mock
  - Add a test helper with a MockMediaSource and MockSourceBuffer under `frontend/src/` (for example `src/test/mockMediaSource.ts`). `appendBuffer` sets `updating=true`, completes on a later macrotask and fires `updateend`. It throws an `InvalidStateError` with the Chrome message when `appendBuffer` or `remove` is called while `updating`. It supports `error` and `abort` events, `readyState` transitions (`closed`, `open`, `ended`) and `endOfStream` validation.
  - Write a reproduction test against the CURRENT `frontend/src/components/AudioPlayer.tsx` that fails with the overlapping-append error, for example two `play()` calls in quick succession on the same `<audio>` element, and a stream whose chunks arrive before `updateend`.
  - Record the confirmed root cause with exact line references to `waitForUpdateEnd`, `pump` and `teardown` in a short note in the Phase 12 design section. If the reproduction points to a different cause than the four hypotheses, record that cause.
  - Change no production code in this task.
  - _Requirements: 66.1, 66.3, 66.5, 67.1, 67.2_

- [x] 76. Serialized, session-safe AudioPlayer, Blob fallback and hook error handling
  - Depends on task 75.
  - Rewrite the internals of `AudioPlayer.tsx` with one per-session operation queue for `appendBuffer`, `remove` and `endOfStream`, a session token check before every operation, per-operation listener removal, `abort` and `error` handling, and an `endOfStream` guard (stream ended, queue empty, not updating, `readyState === "open"`). Keep the public `play(stream)` and `stop()` interface. Use no timers or polling for synchronization.
  - Make teardown idempotent: cancel the stale reader, remove listeners, revoke the object URL exactly once and reset the audio element without throwing.
  - Add the Blob fallback for unsupported MediaSource or `audio/mpeg`, a throwing `addSourceBuffer` and a mid-stream SourceBuffer error. Use the simplest reliable option (buffer the remaining stream, or re-fetch `POST /tts/stream` once through the existing client call) and revoke the `blob:` URL afterwards. Never call `/rag/answer` again.
  - Update `useVoiceChat.ts` so an audio failure keeps the verified text, citations and previous turns, keeps typed input and the mic usable, keeps Replay working, shows one concise audio notice without raw browser exception text, and triggers no LLM regeneration. Keep the existing `notice` and `audioState` behaviour consistent.
  - Add the regression tests from Requirement 67.2 and make the task 75 reproduction pass against the new code. Existing 179 frontend tests keep passing.
  - _Requirements: 66.1, 66.2, 66.3, 66.4, 66.5, 66.6, 66.7, 66.8, 66.9, 67.2_

- [x] 77. Browser verification, full regression, docs and local commit
  - Depends on task 76.
  - If Playwright or Chromium can be used locally without heavy setup, serve the built frontend or a small harness that loads the AudioPlayer bundle, feed a static fixture MP3 (or `/tts/stream`, which uses no LLM quota), and verify the `ended` event, `currentTime > 0` and no console errors for consecutive plays, Stop mid-play and Replay. If this is not feasible, state that clearly and make no browser-verification claim.
  - Run the full frontend `npm test` and `npm run build` and the backend `pytest`, and report observed counts against the baselines (frontend 179 in 18 files, backend 565). Make no backend change and no live LLM call.
  - Update the README limitations only if needed. Create one local commit with no push and leave `backend/.env` untracked.
  - _Requirements: 67.3, 67.4, 67.5, 67.6_

## Phase 13: Final UI/UX Product Polish (surgical, frontend only)

- [x] 78. Screenshot harness, BEFORE screenshots and restored-state bug reproduction
  - Add a Playwright screenshot harness under `frontend/e2e/` that starts the real app through Vite on a free port (not 5173 or 8000), mocks every `/api/*` route with `page.route` and fixture audio, and needs no backend or LLM.
  - Capture BEFORE screenshots, before any UI change, into `frontend/e2e/screenshots/before/` for: no repo, ingesting, restored repo with no turns, a conversation with an answer, timeline and citations, the drawer open, an audio error notice, and a narrow 390×844 viewport.
  - Reproduce the restored-repository inconsistency with a failing test or a screenshot (Ingest_Panel showing onboarding or "Step 1", pill and summary disagreeing, starter questions missing) and record the confirmed cause in the Phase 13 design section.
  - Change no production code in this task.
  - _Requirements: 68.1, 74.2, 74.3_

- [x] 79. Workspace consistency, persistent composer, independent scrolling, voice prominence and states
  - Depends on task 78.
  - Derive one repository state value for the pill, Repo_Summary, Ingest_Panel and empty state; show the compact summary and a "Change repository" action that reveals the path input without storage deletion or `DELETE`; make empty-state instructions follow none, ingesting, connected with no turns and connected with turns.
  - Move TypedInput into a Composer beneath the Conversation_Panel using the same `askTyped` handler and unchanged aria-labels, unless that disturbs state management; make the conversation scroll independently with the Composer, voice and Stop controls always reachable; keep the fixed dock usable below 899px.
  - Make the microphone larger and centered and style ready, listening, processing, speaking and error through `data-status` and existing classes with `transform` and `opacity` only, no glow, neon, drop shadow or `filter`, and no animation under `prefers-reduced-motion`. Change no state logic in `useVoiceChat.ts` and no `AudioPlayer.tsx` internals.
  - Add vitest tests for each behaviour and make the task 78 reproduction pass. The existing 220 frontend tests keep passing.
  - _Requirements: 68.2, 68.3, 68.4, 68.5, 68.6, 68.7, 68.8, 68.9, 69.1, 69.2, 69.3, 69.4, 69.5, 70.1, 70.2, 70.3, 70.4, 70.5_

- [x] 80. Categorized starter cards and visual refinement
  - Depends on task 79.
  - Replace the starter questions with compact cards for Technology Stack, Project Evolution and Architecture and Key Commits, using the four neutral prompts, as buttons inside a labelled group that call `askTyped` on click and make no call before a click.
  - Raise the secondary text contrast to at least 4.5:1 through tokens, improve typography, spacing, borders and alignment, reduce onboarding language after ingestion, add timeline scroll-snap, keyboard scroll and an edge fade without glow, align and wrap citation badges, and use the Logo assets consistently in the header, the empty-state mark and the favicon.
  - Add vitest tests for the cards (labels, group name, click, no fetch before click), keep the contrast test passing, and keep every asserted aria-label.
  - _Requirements: 71.1, 71.2, 71.3, 71.4, 71.5, 72.1, 72.2, 72.3, 72.4, 72.5, 72.6, 72.7_

- [x] 81. Responsive and accessibility verification, AFTER screenshots, Chromium interaction checks, full regression, docs note and local commit
  - Depends on task 80.
  - Check about 1440×900 and about 390×844 for horizontal overflow and covered controls, and check keyboard navigation, focus visibility, accessible names, the skip link and reduced motion.
  - Capture AFTER screenshots for the same states into `frontend/e2e/screenshots/after/`. Commit the screenshots only if they are small, otherwise git-ignore them and report their paths.
  - In Mocked_Chromium verify: typed question to answer, Stop, Replay, citation to drawer then Esc, Change repository, and reload restoring state. Fix any regression before completing.
  - Run the full `npm test`, `npm run build`, `npm run test:e2e` (six audio scenarios) and the backend `pytest` once with no backend change, and report counts against 220 frontend tests in 22 files and 565 backend tests. Make no live LLM call.
  - Add a short README note only if needed. Create one local commit with no push and leave `backend/.env` untracked.
  - _Requirements: 73.1, 73.2, 73.3, 74.1, 74.2, 74.3, 74.4, 74.5, 74.6, 74.7_

## Phase 14: Premium Product Experience, Repository-Scoped History and Release Polish (final before feature freeze)

- [x] 82. BEFORE screenshots, design tokens, motion tokens and surgical layout cleanup
  - Capture BEFORE screenshots into `frontend/e2e/screenshots/before/` (or the Phase 14 equivalent path) for the eight states in Requirement 84.6, before any Phase 14 UI change, using the existing Screenshot_Harness.
  - Add the Design_Tokens for spacing, type scale, surface, border, radius and focus to `src/style.css`, and the Motion_System duration and easing tokens from Requirement 76.1, without wiring any animation yet.
  - Add the thin themed scrollbar styling to the transcript scroll region, the workspace sidebar, the (not-yet-built) History_Panel container and the Timeline; reduce desktop sidebar overflow; keep the voice controls visible when repository Details expands; remove the "02" badge when connected; remove the idle microphone icon from StatusIndicator while keeping its listening, processing, speaking and error indicators; make the empty state fit 1440x900 and 1280x720 with no page scroll; rename "Ask out loud" to "Voice companion"; fix any horizontal overflow or clipping found.
  - Add vitest and Testing Library tests for the badge removal, the idle-icon removal, the renamed label, and the no-horizontal-overflow checks that can be asserted without a real browser; keep the existing 244 frontend tests passing.
  - _Requirements: 75.1, 75.2, 75.3, 75.4, 75.5, 75.6, 75.7, 75.8, 75.9, 75.10, 76.1, 84.6_

- [x] 83. History_Store: versioned model, bounds, quota handling, migration, titles and active-conversation persistence
  - Create `src/lib/history.ts` implementing the `HistoryIndex`/`RepoHistory`/`Conversation` model under the key `gitkin.history.v1`, importing (not duplicating) the `StoredTurn` shape and validation helpers from `src/lib/storage.ts`.
  - Implement `loadIndex`, `saveIndex`, `createConversation`, `renameConversation`, `deleteConversation`, `appendTurn`, `setActiveConversationId`, `getActiveConversationId`, `listConversations`, `evictIfNeeded`, `generateTitle` and `migrateLegacyTurns`, with the 30-conversation and 50-turn bounds, the quota-exceeded evict-and-retry-once behavior, and malformed-record discarding.
  - _Requirements: 78.1, 78.2, 78.3, 78.4, 78.5, 78.6, 78.7, 78.8, 78.9, 78.26, 78.28_
  - [x]* 83.1 Write property test for conversation bound enforcement
    - **Property 40: Conversation bound enforcement**
    - **Validates: Requirements 78.3**
  - [x]* 83.2 Write property test for turn bound enforcement
    - **Property 41: Turn bound enforcement**
    - **Validates: Requirements 78.4**
  - [x]* 83.3 Write property test for per-repository isolation
    - **Property 42: Per-repository isolation**
    - **Validates: Requirements 78.1, 78.25**
  - [x]* 83.4 Write property test for malformed-data discarding
    - **Property 43: Malformed data is discarded without data loss to valid records**
    - **Validates: Requirements 78.6**
  - [x]* 83.5 Write property test for quota-failure degradation
    - **Property 44: Quota failure degrades without throwing**
    - **Validates: Requirements 78.5**
  - [x]* 83.6 Write property test for title generation
    - **Property 45: Title generation is deterministic and bounded**
    - **Validates: Requirements 78.9**
  - [x]* 83.7 Write property test for legacy migration
    - **Property 46: Legacy turn migration is a lossless, idempotent round trip**
    - **Validates: Requirements 78.7**
  - [x]* 83.8 Write unit tests for active-conversation persistence and credential-free storage
    - _Requirements: 78.8, 78.28_

- [x] 84. History_Panel, conversation lifecycle, restore, and concurrency/isolation wiring
  - Depends on task 83.
  - Create `src/hooks/useConversationHistory.ts` wrapping `history.ts` for the active `repo_id`, and `src/components/HistoryPanel.tsx` (desktop slide-over within the transcript area, drawer below 899px) with a discoverable open control, Today/Yesterday/Earlier grouping, timestamps, active highlighting, an empty state, New Chat, inline rename, delete with confirmation, an optional local title filter, keyboard navigation, focus trap/return and Escape-to-close.
  - Wire `App.tsx` and `useVoiceChat` (adding an `onTurnComplete` callback and capturing the active conversation id at turn start) so: reload restores the active Conversation; opening a past Conversation renders stored turns with zero inference and a "Saved answer · <date>" marker; a citation in a restored turn opens the Commit Drawer via the existing `getCommit`, showing "Evidence unavailable" on a missing commit; a `repoRevision` mismatch against the current commit count shows "Repository has changed since this answer"; switching repository or Conversation stops playback, aborts in-flight requests for the previous Conversation, and discards stale responses; a completed answer is appended to the Conversation that was active when its request started; rapid switching produces no duplicate turn and no cross-repository leakage.
  - Implement the onboarding/conversation state set from Requirement 81 (no repository, checking, ingesting, connected-with-no-conversation, New Chat with Starter_Cards, restored historical conversation, active investigation, recoverable error) on top of the existing Phase 13 `repoView` value.
  - _Requirements: 78.10, 78.11, 78.12, 78.13, 78.14, 78.15, 78.16, 78.17, 78.18, 78.19, 78.20, 78.21, 78.22, 78.23, 78.24, 78.25, 78.27, 81.1, 81.2, 81.3_
  - [x]* 84.1 Write property test for active-turn capture across a conversation switch
    - **Property 47: Active-turn capture survives a conversation switch**
    - **Validates: Requirements 78.23, 78.24**
  - [x]* 84.2 Write unit and Testing Library tests for the History_Panel
    - Cover grouping, empty state, New Chat, inline rename, delete confirmation, the optional filter, keyboard navigation, focus trap and return, and Escape-to-close.
    - _Requirements: 78.10, 78.11, 78.12, 78.13, 78.14, 78.15, 78.16_
  - [x]* 84.3 Write unit tests for restore, revision-mismatch and reload-partial-turn behaviour
    - Cover zero-inference restore, the saved-answer marker, the evidence-unavailable drawer message, the repository-changed notice, and that a reload during an in-flight request saves no partial turn.
    - _Requirements: 78.18, 78.19, 78.20, 78.21, 78.27_
  - [x]* 84.4 Write unit tests for rapid switching and cross-repository isolation in the UI layer
    - _Requirements: 78.22, 78.23, 78.25_

- [x] 85. Voice Replies toggle, Copy Answer, Evidence_Summary, and conversation presentation hierarchy
  - Depends on task 84.
  - Add the Voice_Replies_Toggle (switch role, `aria-checked`, default on, persisted at `gitkin.prefs.voiceReplies`) near the existing Replay control, add the `autoSpeak` option to `useVoiceChat`, suppress the automatic `/tts/stream` call while off, keep manual Replay and the microphone fully usable, and stop playback when the toggle is turned off during playback.
  - Create `src/lib/answerFormat.ts` with the Copy Answer plain-text formatter and the Evidence_Summary unique-citation counter; wire a Copy Answer button next to Replay with an `aria-live` confirmation, and render the Evidence_Summary with no confidence score; refine the visual hierarchy of question, answer, citations, Timeline, unknowns and actions.
  - Fix the Timeline accessibility gap so commit subjects are available to assistive technology via `aria-describedby` or the accessible name, keeping every currently-asserted aria-label or updating the assertion deliberately.
  - _Requirements: 79.1, 79.2, 79.3, 79.4, 79.5, 79.6, 80.1, 80.2, 80.3, 80.4, 80.5, 80.6_
  - [x]* 85.1 Write property test for Voice Replies preference round-trip
    - **Property 48: Voice Replies preference round-trips**
    - **Validates: Requirements 79.1**
  - [x]* 85.2 Write property test for Copy Answer content completeness
    - **Property 49: Copy Answer text contains every evidence element**
    - **Validates: Requirements 80.2**
  - [x]* 85.3 Write property test for Evidence_Summary uniqueness
    - **Property 50: Evidence summary count matches unique verified citations**
    - **Validates: Requirements 80.4**
  - [x]* 85.4 Write unit tests for toggle-off suppressing autoplay and stopping active playback, and for the Timeline accessible-name fix
    - _Requirements: 79.2, 79.3, 79.4, 80.6_

- [x] 86. Motion system and Kin's voice presence
  - Depends on task 85.
  - Implement the one-time staggered workspace entrance (header, headline, repository card, Voice_Card, Conversation_Panel) gated by an in-memory `useEntranceOnce` flag so it never re-fires on a rerender of the same mount, and the one-time new-message reveal gated by a `data-turn-origin="new"` attribute that is never set for restored or rehydrated turns.
  - Implement the scroll-linked edge fade on the Conversation_Panel, Timeline and History_Panel; the starter-card hover/focus, button-press, citation-reveal, Details expand/collapse, History_Panel open/close, conversation-selection, toggle-change, copy-confirmation and drawer enter/exit micro-interactions; using `transform` and `opacity` only, with every animation disabled under `prefers-reduced-motion: reduce` and no continuous animation running in a hidden or unmounted component.
  - Implement the refined Voice_Card states (calm ready, restrained listening visualization, subtle transcribing, concentric-ring or rotating investigating, state-driven non-audio-reactive speaking waveform, concise error), deriving every state from the existing status value only, with no change to `useVoiceChat.ts` state logic or `AudioPlayer.tsx` internals.
  - _Requirements: 76.2, 76.3, 76.4, 76.5, 76.6, 76.7, 76.8, 76.9, 77.1, 77.2, 77.3, 77.4, 77.5, 77.6, 77.7, 77.8_
  - [x]* 86.1 Write unit tests for entrance-once behaviour
    - Assert the workspace entrance animation class/attribute is applied on first mount and not reapplied on a rerender of the same mount.
    - _Requirements: 76.2_
  - [x]* 86.2 Write unit tests for new-message-only reveal
    - Assert `data-turn-origin="new"` drives the reveal for a freshly appended turn and is absent for a restored or rehydrated turn.
    - _Requirements: 76.3, 76.4_
  - [x]* 86.3 Write unit tests for reduced-motion disabling every animation
    - Mock `prefers-reduced-motion: reduce` and assert no animation class/keyframe is active.
    - _Requirements: 76.8_
  - [x]* 86.4 Write unit tests for the Voice_Card state set
    - Assert each `data-status` value maps to its specified presentation and that no state is derived from a timer.
    - _Requirements: 77.1, 77.2, 77.3, 77.4, 77.5, 77.6, 77.7_

- [x] 87. Responsive and accessibility verification, AFTER screenshots, motion recording, full regression, docs and local commit
  - Depends on task 86.
  - Verify the five viewports (1920x1080, 1440x900, 1280x720, 768x1024, 390x844) for horizontal overflow, clipping, competing fixed elements and motion-caused layout shift; verify keyboard navigation, focus visibility, History_Panel keyboard navigation, drawer focus trap and return, and accessible confirmation messages; run an automated accessibility scan and resolve every serious or critical finding.
  - Capture AFTER screenshots for the eight states in Requirement 84.6 and, where practical, a short recording of the Motion_System, keeping it out of version control unless small.
  - Run the full `npm test`, `npm run build`, `npm run test:e2e`, `npm run test:ui` and the backend `pytest` once, report counts against the baselines of 565 backend tests, 244 frontend tests in 25 files, 6 Chromium audio e2e scenarios and 30 Chromium UI checks, report the production bundle size before and after this phase against the about-15%-growth target, and fix any regression found.
  - Update the README, `SUBMISSION.md` and the steering files to match the implementation delivered in this phase, including the history/localStorage privacy disclosure (no credentials stored, data stays in this browser, no sync across devices) and a final report distinguishing mocked tests, real-browser tests and live inference (none performed). Create one local git commit with no push and leave `backend/.env` untracked.
  - _Requirements: 75.9, 82.1, 82.2, 82.3, 82.4, 82.5, 82.6, 83.1, 83.2, 83.3, 83.4, 84.5, 84.6, 84.7, 84.8, 84.9, 84.10_

## Phase 15: GitKin marketing site, The Living Memory of Code

- [x] 88. Scaffold `site/`, brand tokens, semantic content, deploy config and license check
  - Create `site/` at the repository root as a separate package with its own `package.json`, `vite.config.ts` (relative base by default, `VITE_BASE` override), `tsconfig.json`, `vitest.config.ts`, `playwright.config.ts`, `.env.example` and style files. Use vanilla TypeScript with Vite; add no React or Preact unless a concrete need is recorded. Touch nothing under `frontend/`, `backend/` or `backend/chroma_data/`.
  - Add the brand tokens (obsidian `#0D0B14`, lavender `#A18AE2`, pearl `#F5F5F7`), copy the logo SVGs from `frontend/public/` into `site/public/` without geometry change, and add a favicon, title, description and Open Graph tags.
  - Write the complete semantic `index.html`: landmarks, skip link, sticky navigation with section links, Launch GitKin and GitHub links, the five Chapters, How It Works, feature sections, engineering credibility, Kiro attribution, CTA and footer with the MIT license and data disclosure summary, using only the Phase 15 fact sheet. Add `src/lib/appUrl.ts` reading `VITE_APP_URL` (default `http://localhost:5173`). Make all text fully visible without JavaScript.
  - Install GSAP (3.13 or later) and three.js, verify their versions and license terms, and record them in `site/LICENSES.md`; add `site/DEPLOY.md` with GitHub Pages, Netlify and Vercel notes and a "Marketing site" section in the root README.
  - _Requirements: 85.1, 85.2, 85.3, 85.4, 85.5, 85.6, 85.7, 85.8, 85.9, 85.10, 85.11, 87.4, 87.5, 89.2, 91.1, 91.2, 91.3, 91.4, 91.5, 91.6, 91.7, 91.8, 91.9, 92.10, 92.12, 92.13_

- [x] 89. Generative particle engine: formations, morphing, device tiers, renderers and unit tests
  - Depends on task 88.
  - Implement `src/engine/formations.ts` (seeded, deterministic `constellation`, `waveform`, `branches` and `frame` generators), `src/engine/morph.ts`, `src/lib/tier.ts`, `src/lib/motion.ts`, `src/lib/words.ts` and `src/lib/appUrl.ts` as pure functions.
  - Implement the three.js `Points` renderer with custom vertex and fragment shaders (morph uniform, orbital drift, depth and parallax, cursor field), the Canvas2D fallback renderer, the static SVG fallback, device-pixel-ratio caps, offscreen and hidden-tab pause, WebGL context-loss handling, and `createRenderer` with a dynamic import of three.js.
  - Write Vitest tests, including fast-check property tests with at least 100 runs, for Property 51 (formations), Property 52 (morph), Property 53 (scroll progress), Property 54 (device tier), Property 55 (reduced-motion plan), Property 56 (word splitting) and Property 57 (App URL), tagged `// Feature: necrocommit, Property <N>: <text>`, plus unit tests for the renderer fallback order.
  - _Requirements: 85.7, 86.2, 86.3, 86.4, 86.5, 87.1, 87.6, 88.9, 88.10, 89.1, 92.1, 92.2, 92.3, 92.4, 92.5, 92.8, 93.1_

- [x] 90. Hero, kinetic typography and Chapters 01 to 04 wired to particle morphing
  - Depends on task 89.
  - Build the full-viewport hero with oversized editorial type, a cinematic line-and-word entrance, usable Launch GitKin and View on GitHub links, and the constellation canvas fixed in the background; keep text contrast at least 4.5:1.
  - Implement GSAP ScrollTrigger word-level Reveal (dim to pearl, optional blur-to-focus where it performs) and scroll-out fades, preserving the original text in the accessibility tree and removing the `js` class on any setup failure.
  - Build Chapter 01 The Memory, 02 The Forgotten Context (pinned editorial type), 03 The Conversation (morph to the waveform Formation) and 04 The Evidence (morph to branches and nodes, scrubbed SVG path drawing of branch lines, and the quote, SHA and verified-tick evidence chain), with scrubbed timelines, controlled parallax and perspective movement. Use native scrolling only, with no wheel interception and no smooth-scroll library, and anchor navigation that moves focus to the target section.
  - _Requirements: 86.1, 86.6, 86.7, 86.8, 86.9, 87.1, 87.2, 87.3, 87.4, 87.6, 88.1, 88.2, 88.3, 88.4, 88.5, 88.6, 88.7, 88.9, 89.1, 89.3, 89.4, 89.5_

- [x] 91. Chapter 05 showcase, voice companion visual, remaining sections and mobile layout
  - Depends on task 90.
  - Copy and optimize the real screenshots from `docs/screenshots/phase14/after-*.jpg` and `frontend/e2e/screenshots/phase14-after/*.png` into `site/public/shots/` with fixed dimensions and text alternatives.
  - Build Chapter 05 Meet Kin with the cinematic transition from the particle field into the Showcase: a device frame that scales or tilts with scroll and sequential captions for voice, historical reasoning with the timeline, repository history and Commit Forensics.
  - Build the decorative, `aria-hidden` Voice_Companion_Visual with ready, listening, investigating and speaking states (no sound, no microphone request), interactive How It Works and feature sections, engineering credibility with the measured figures labelled as single samples, the Kiro attribution, the CTA and the footer styling; add the intentional 390x844 mobile layout.
  - _Requirements: 88.8, 90.1, 90.2, 90.3, 90.4, 90.5, 90.6, 91.1, 91.2, 91.3, 91.4, 91.5, 91.6, 91.7, 91.8, 92.6, 92.7_

- [x] 92. Reduced motion, performance budget, accessibility and the Playwright suite with visual refinement
  - Depends on task 91.
  - Implement the Reduced_Motion_Mode static composition, verify the initial JavaScript budget (about 250 kB gzip or less including three.js, lazy chunks reported separately) and tune particle counts and shaders to it.
  - Write the Playwright suite at 1440x900, 1920x1080 and 390x844: no console error, canvas non-blank pixels, text visible with JavaScript disabled and with reduced motion, the Launch link equal to `VITE_APP_URL`, no horizontal overflow, and an axe scan with 0 serious or critical issues; capture full-page and per-Chapter screenshots and a video of a scripted scroll through the whole page on desktop (mobile optional), keeping large media out of version control.
  - Inspect the screenshots and video, run refinement passes on layout, typography, contrast and motion, and write an honest design self-review without inflated scores.
  - _Requirements: 86.7, 87.5, 92.1, 92.2, 92.3, 92.4, 92.5, 92.6, 92.7, 92.8, 92.9, 92.10, 92.11, 92.12, 92.13, 93.2, 93.3, 93.4, 93.5_

- [x] 93. Final regression, documentation and local commit
  - Depends on task 92.
  - Run the full `site/` Vitest and Playwright suites and `vite build`, and report the counts and bundle sizes as single-run results.
  - Confirm with `git diff` against `1b17245` that nothing under `frontend/`, `backend/` or `backend/chroma_data/` changed, then run the frontend `npm test` and `npm run build` once and confirm 362 tests in 36 files and a passing build.
  - Finish `site/DEPLOY.md`, the root README "Marketing site" section and the license record; confirm no secret is committed and `backend/.env` stays untracked. Create one local git commit with no push.
  - _Requirements: 85.2, 85.3, 85.10, 85.11, 93.6, 93.7_
## Phase 16: Marketing site defect correction (targeted, site/ only)

- [x] 94. Particle-stage visibility contract, render pause and lifecycle regressions
  - Depends on task 93. Edit only `site/`. Add `site/src/scenes/stageVisibility.ts` with the pure `stageVisibility(scrollY, viewport, boxes)`, and replace the callback-held opacity in `fadeAfterScenes()` in `site/src/scenes/driver.ts` with a `syncStage()` called on scroll, refresh, resize, load, hashchange and `pageshow`. Call `field.setActive(false)` while hidden and resume on return. Keep reduced-motion, static and no-JS fallbacks intact.
  - Add Vitest tests (including properties 58 and 59) and Playwright regressions: fast scroll to the footer, `window.scrollTo` beyond the end, anchors to `#how`, `#features` and `#engineering`, reload at `#features`, reverse scroll into Chapter 05 and Chapter 04, and resize in a post-narrative section. Assert opacity 0 or `visibility: hidden` and a paused render loop after the narrative, and correct Formation progress inside it, for WebGL and Canvas2D.
  - _Requirements: 94.1, 94.2, 94.3, 94.4, 94.5, 94.6, 94.7, 94.8, 94.9, 99.1, 99.2, 99.3_

- [x] 95. Meet Kin showcase readability, step pacing, frame alignment and screenshot visibility
  - Depends on task 94. Apply masks only during transitions, give each step a stable rest state and enough scroll distance, align the particle frame with the screenshot, and enlarge screenshots with the aspect ratio kept, no important cropping and fewer dark overlays.
  - Add a Playwright test asserting each step heading box lies inside its clip container at rest.
  - _Requirements: 95.1, 95.2, 95.3, 95.4, 95.5, 99.4_

- [x] 96. Evidence connector routing, mobile card gap and anchor navigation
  - Depends on task 95. Route the connector from the quote-highlight boundary or card edge through negative space to the target node, recomputed on resize and refresh, and reduce the mobile card gap. Set `scroll-margin-top` from the measured header height, add pin-start-aware anchor and fragment-load landing with native scrolling, and check the mobile menu.
  - Add Playwright tests: connector path box does not intersect claim text rects, and each anchor target heading top is at or below the header height, including a reload at a fragment.
  - _Requirements: 96.1, 96.2, 96.3, 96.4, 96.5, 96.6, 96.7, 99.4_

- [x] 97. CTA hierarchy, header and footer restructure, and claim-accuracy copy audit
  - Depends on task 96. Restructure the header, hero, closing and footer per Requirement 97, add the Data & Privacy `<details>` with every disclosure, remove duplicate secondary CTAs, and state the local-install and own-free-keys requirement. Correct the judge-session, 22/22, single-sample, absolute-claim, "now" and test-count wording, checking figures against `backend/tests/eval/results/phase11_judge_sessions*.md` and `phase11_sustained_chain.md`.
  - Add Playwright copy and link checks for these requirements.
  - _Requirements: 97.1, 97.2, 97.3, 97.4, 97.5, 97.6, 97.7, 97.8, 97.9, 97.10, 97.11_

- [x] 98. Visual finishing pass across six viewports with screenshots and axe
  - Depends on task 97. Tone down particle clusters that hurt readability, tighten pinned distances, empty space, spacing and type hierarchy, with no new effects. Capture and visually inspect screenshots at 1920x1080, 1536x864, 1440x900, 1280x720, 768x1024 and 390x844 for every section, every showcase step and the Chapter 05 exit, with zoom checks where practical. Report the software-rendering limitation. Run axe, including intermediate states.
  - _Requirements: 98.1, 98.2, 98.3, 99.5, 99.6, 99.7_

- [x] 99. Final regression, recording, docs, integrity check and local commit
  - Depends on task 98. Run the `site/` Vitest and Playwright suites and `vite build`, record one desktop video, and update `site/` docs and the README Marketing site section. Confirm `frontend/` and `backend/` are unchanged against `1b17245`, no secret is committed, and create one local git commit with no push. Report counts as single-run results.
  - _Requirements: 99.7, 99.8_

## Phase 17: Secure hosted demo (single Render Free Docker service)

- [x] 100. Demo config, fail-closed validation and DEMO_MODE guards
  - Add `backend/demo/config.py` and the guards: dedicated Demo_Store, 403 for `/ingest` and `DELETE /repos`, 404 for any other `repo_id` including commit lookups, path suppression, not-ready state on invalid config. Local mode unchanged. Write tests.
  - _Requirements: 100.1, 100.2, 100.3, 100.4, 100.5, 100.6, 100.7_

- [x] 101. Judge authentication
  - Depends on task 100. Add login, logout and status routes, the HMAC-signed Session_Cookie, the auth middleware for every Protected_Route, the Origin check and login throttling. Write tests, including a hypothesis round-trip test for the token.
  - _Requirements: 101.1, 101.2, 101.3, 101.4, 101.5, 101.6, 101.7, 101.8, 101.9, 101.10, 101.11_

- [x] 102. Quotas, resource limits and session-scoped turns
  - Depends on task 101. Add the Limiter (rate limits, daily budgets, semaphores, size and length caps), the trusted Client_Key after re-checking Render's current documentation, and the session id on TurnStore records with cross-session 404. Add cache-hit telemetry. Write tests, including a hypothesis window test.
  - _Requirements: 102.1, 102.2, 102.3, 102.4, 102.5, 102.6, 102.7, 102.8, 102.9, 102.10, 102.11, 102.12, 103.1, 103.2, 103.3, 103.4, 103.5_

- [x] 103. Demo store build, runtime manifest validation and same-origin serving
  - Depends on task 102. Add `backend/tools/build_demo_store.py` with the Manifest, confirm the Demo_Repo license and SHA, identify the chromadb ONNX cache path, add `backend/requirements-runtime.txt` pinned to the installed versions, add `backend/serve.py` with `/api/healthz`, the mounted app, static files, SPA fallback and JSON 404 for `/api`. Write tests.
  - _Requirements: 104.1, 104.2, 104.3, 104.4, 104.5, 105.2, 105.5, 105.6, 105.7, 105.8, 105.9_

- [x] 104. Dockerfile, Render files and minimal hosted UX
  - Depends on task 103. Add the three-stage `Dockerfile`, `.dockerignore`, `render.yaml` and `DEPLOY_RENDER.md`. Add the frontend status call, password screen, demo banner, hidden repo controls and 429 and 503 messages. Write frontend tests and keep the existing ones passing. The image cannot be built here because Docker is unavailable.
  - _Requirements: 105.1, 105.3, 105.4, 106.1, 106.2, 106.3, 106.4, 106.5, 106.6, 107.1, 107.2, 107.3_

- [x] 105. Verification gates A, B and C and the hosted verifier
  - Depends on task 104. Run Gate A tests, the full backend and frontend suites with build and local ingest and delete, and the native Gate C measurements with a labelled mock provider and no CPU cap. Then run at most 4 real questions and 1 real voice round trip. Add `tools/verify_hosted.py <url>` and mark Gate D pending.
  - _Requirements: 108.1, 108.2, 108.3, 108.4, 108.5, 108.6, 108.7_

- [x] 106. Docs, integrity check and local commit
  - Depends on task 105. Update the README and docs for demo mode, data disclosure and limits. Confirm no secret is committed, `backend/chroma_data/` is untouched and the local workflow still works. Create one local git commit with no push. Report counts as single-run results.
  - _Requirements: 102.12, 107.2, 108.7, 108.8_
### Release integration

- [x] 107. Hosted Gate D verification
  - Depends on task 106. Run the unauthenticated probes of `tools/verify_hosted.py` against https://gitkin-demo.onrender.com: healthz ready, `/demo/status` with `authenticated:false`, 401 on every protected route, one wrong-password login returning 401, a mismatched Origin returning 403, a JSON 404 on `/api/nope`, security headers, and cold and warm latency from healthz. If the script cannot run unauthenticated-only, add an `--unauthenticated-only` flag with a test. Print the exact maintainer command for the authenticated run (`--skip-quota-burst --real-questions 0` or 1) using `Read-Host -AsSecureString` and a process-scoped `GITKIN_DEMO_PASSWORD`. Write `backend/tests/eval/results/phase17_gate_d.md` with hosted probes, native Gate C results and the maintainer's manual checks in separate sections, plus the pending Render dashboard checks (memory metric, logs free of secrets, restart count).
  - _Requirements: 109.1, 109.2, 109.3_

- [x] 108. Marketing site integration
  - Depends on task 107. Set `VITE_APP_URL: 'https://gitkin-demo.onrender.com'` and `VITE_APP_HOSTED: 'true'` in the build env of `.github/workflows/deploy-site.yml`. Replace "local install only" copy with the protected hosted demo, the preloaded pallets/itsdangerous repository, judge password access, a possible cold start and the local edition for own repositories. Keep design, motion and accessibility unchanged. Run the site tests and build with those env values, confirm every Launch link resolves to the hosted URL, and commit locally with no push.
  - _Requirements: 109.4, 109.5, 109.6_

- [x] 109. Final release documentation and gallery preparation
  - Depends on task 108. Update `README.md`, `SUBMISSION.md`, `DEPLOY_RENDER.md`, the Phase 17 spec notes and the steering files with deployed URLs, verified state, test counts and limitations, including the semantic grounding note. Add a maintainer-run Playwright gallery script that reads the password from env and saves 7 PNGs (3:2, each under 5 MB) to a gitignored folder outside the source tree, and write a manual capture checklist. Do not run the script until the site update is pushed and deployed. Run a staged secret scan and commit locally with no push.
  - _Requirements: 109.7, 109.8, 109.9, 109.10_

## Notes

- Phase 17 tasks 100-106 are appended after task 99; tasks 1-99 are unchanged. No Phase 17 task has sub-tasks and none is optional. Tasks 100-106 are sequential. Gate D runs only after the maintainer deploys to Render, and site integration is not part of this phase.

- Phase 16 tasks 94-99 are appended after task 93; tasks 1-93 are unchanged. No Phase 16 task has sub-tasks and none is optional. Tasks 94-99 are sequential. The scope is `site/`, docs and spec only; `frontend/` and `backend/` are frozen.


- Phase 15 tasks 88-93 are appended after task 87; tasks 1-87 are unchanged. No Phase 15 task has sub-tasks and none is optional. Tasks 88-93 are sequential because each builds on the previous one. The scope is the new `site/` package only; `frontend/` and `backend/` are frozen.

- Phase 14 tasks 82-87 are appended after task 81; tasks 1-81 are unchanged. No Phase 14 top-level task is marked optional; property and unit test sub-tasks are marked optional with `*` per the established convention. Tasks 82-87 are kept sequential because they all touch `App.tsx`, `style.css` and the new `history.ts`/`HistoryPanel.tsx` files. Task 84's rename, delete and local-filter conveniences may be completed by documented deferral if they conflict with a higher-priority fix elsewhere in the task; History_Panel listing, New Chat, restore and safe switching are not deferrable.
- Phase 13 tasks 78-81 are appended after task 77; tasks 1-77 are unchanged. No Phase 13 task is marked optional and none adds a property test. Tasks 78-81 all edit `App.tsx` and the stylesheet and stay sequential. The scope is frontend only.

- Phase 12 tasks 75-77 are appended after task 74; tasks 1-74 are unchanged. No Phase 12 task is marked optional and none adds a property test. The scope is frontend audio playback only. Task 77 may run the browser check only if it is feasible.

- Phase 11 tasks 68-74 are appended after task 67; tasks 1-67 are unchanged. No Phase 11 task is marked optional and none adds a property test. Tasks 69-71 edit the same files and stay sequential. Tasks 68, 72 and 73 are live and run alone. Task 71 may complete by documented deferral.

- Phase 10 tasks 65-67 are appended after task 64 as a feature-freeze release checkpoint; tasks 1-64 are unchanged. No Phase 10 task is marked optional and none adds a property test. Task 66 is a live task and runs alone.
- Phase 9 third follow-up: task 64 is appended after task 63 and runs before task 59, which now also depends on it. Tasks 52-58, 60-63 and all earlier tasks are unchanged. Task 64 makes no live calls.
- Phase 9 second follow-up: tasks 62 and 63 are appended after task 61 and run before task 59, which now also depends on them. Tasks 52-58, 60, 61 and all earlier tasks are unchanged. Task 63 is a live task and runs alone.
- Phase 9 follow-up: tasks 60 and 61 are appended after task 59 and run before it, so task 59 now depends on them. Tasks 52-58 and all earlier tasks are unchanged. Task 61 is a live task and runs alone.

- Phase 9 tasks 52-59 are appended after task 51; tasks 1-51 are unchanged. No Phase 9 task is marked optional. Tasks 52 and 54 make live calls to different providers and share a wave; tasks 55 and 56 both edit `engine.py` and stay sequential; live tasks 57 and 58 run alone.
- Phase 8 tasks 42-51 are appended after task 41; tasks 1-41 are unchanged. No Phase 8 task is marked optional. Live tasks 44, 48 and 49 run sequentially to respect quota, and tasks 46 and 47 are in separate waves because both edit `App.tsx` and the stylesheet.
- Phase 7 tasks 37–41 are appended after task 36; tasks 1–36 are unchanged. No Phase 7 task is marked optional. Phase 7 adds no property tests; failover is covered by example tests with stub clients.
- Phase 6 tasks 30–36 are appended after task 29; tasks 1–29 are unchanged, and no Phase 6 task is marked optional. Phase 6 adds no property tests.
- Phase 5 tasks 22–29 are appended after task 21; tasks 1–21 are unchanged. No Phase 5 task is marked optional. The spec folder name `necrocommit` is kept for task-tooling continuity.
- Tasks marked with `*` are optional and can be skipped for a faster MVP.
- Each task references specific requirements for traceability.
- Property tests use `hypothesis` with `@settings(max_examples=100)` and tag comments `# Feature: necrocommit, Property <N>: <text>`.
- All tests run from `backend/` with `pytest`; pure-logic tests mock all external calls.
- The `.env` file is never committed; `.env.example` documents all required variables.
- `secret_scan.py` exits with code 2 (blocking) on match so the PostFileSave hook prevents the save.
- Phase 4 tasks 14–21 extend the already-implemented (uncommitted) backend forensics/turns modules and the Groq/edge-tts stack described in the steering file; no Phase 4 task is marked optional.
- Frontend Phase 4 tests are example-based (mocked `fetch`/audio), not property-based: the behaviors under test (call sequencing, stale-response discarding, abort ordering) are wiring/integration concerns rather than pure-function properties.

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
    { "id": 19, "tasks": ["13"] },
    { "id": 20, "tasks": ["14", "15"] },
    { "id": 21, "tasks": ["16", "17", "18"] },
    { "id": 22, "tasks": ["19"] },
    { "id": 23, "tasks": ["20"] },
    { "id": 24, "tasks": ["21"] },
    { "id": 25, "tasks": ["22", "27"] },
    { "id": 26, "tasks": ["23"] },
    { "id": 27, "tasks": ["24"] },
    { "id": 28, "tasks": ["25"] },
    { "id": 29, "tasks": ["26"] },
    { "id": 30, "tasks": ["28.1", "28.8"] },
    { "id": 31, "tasks": ["28.2", "28.3", "28.4", "28.5", "28.6", "28.7"] },
    { "id": 32, "tasks": ["29"] },
    { "id": 33, "tasks": ["30", "32", "33"] },
    { "id": 34, "tasks": ["31", "34"] },
    { "id": 35, "tasks": ["35"] },
    { "id": 36, "tasks": ["36"] },
    { "id": 37, "tasks": ["37"] },
    { "id": 38, "tasks": ["38"] },
    { "id": 39, "tasks": ["39", "40"] },
    { "id": 40, "tasks": ["41"] },
    { "id": 41, "tasks": ["42", "45"] },
    { "id": 42, "tasks": ["43", "46"] },
    { "id": 43, "tasks": ["44", "47"] },
    { "id": 44, "tasks": ["48"] },
    { "id": 45, "tasks": ["49"] },
    { "id": 46, "tasks": ["50"] },
    { "id": 47, "tasks": ["51"] },
    { "id": 48, "tasks": ["52", "54"] },
    { "id": 49, "tasks": ["53"] },
    { "id": 50, "tasks": ["55"] },
    { "id": 51, "tasks": ["56"] },
    { "id": 52, "tasks": ["57"] },
    { "id": 53, "tasks": ["58"] },
    { "id": 54, "tasks": ["60"] },
    { "id": 55, "tasks": ["61"] },
    { "id": 56, "tasks": ["62"] },
    { "id": 57, "tasks": ["63"] },
    { "id": 58, "tasks": ["64"] },
    { "id": 59, "tasks": ["59"] },
    { "id": 60, "tasks": ["65"] },
    { "id": 61, "tasks": ["66"] },
    { "id": 62, "tasks": ["67"] },
    { "id": 63, "tasks": ["68"] },
    { "id": 64, "tasks": ["69"] },
    { "id": 65, "tasks": ["70"] },
    { "id": 66, "tasks": ["71"] },
    { "id": 67, "tasks": ["72"] },
    { "id": 68, "tasks": ["73"] },
    { "id": 69, "tasks": ["74"] },
    { "id": 70, "tasks": ["75"] },
    { "id": 71, "tasks": ["76"] },
    { "id": 72, "tasks": ["77"] },
    { "id": 73, "tasks": ["78"] },
    { "id": 74, "tasks": ["79"] },
    { "id": 75, "tasks": ["80"] },
    { "id": 76, "tasks": ["81"] },
    { "id": 77, "tasks": ["82"] },
    { "id": 78, "tasks": ["83.1", "83.2", "83.3", "83.4", "83.5", "83.6", "83.7", "83.8"] },
    { "id": 79, "tasks": ["84.1", "84.2", "84.3", "84.4"] },
    { "id": 80, "tasks": ["85.1", "85.2", "85.3", "85.4"] },
    { "id": 81, "tasks": ["86.1", "86.2", "86.3", "86.4"] },
    { "id": 82, "tasks": ["87"] },
    { "id": 83, "tasks": ["88"] },
    { "id": 84, "tasks": ["89"] },
    { "id": 85, "tasks": ["90"] },
    { "id": 86, "tasks": ["91"] },
    { "id": 87, "tasks": ["92"] },
    { "id": 88, "tasks": ["93"] },
    { "id": 89, "tasks": ["94"] },
    { "id": 90, "tasks": ["95"] },
    { "id": 91, "tasks": ["96"] },
    { "id": 92, "tasks": ["97"] },
    { "id": 93, "tasks": ["98"] },
    { "id": 94, "tasks": ["99"] },
    { "id": 95, "tasks": ["100"] },
    { "id": 96, "tasks": ["101"] },
    { "id": 97, "tasks": ["102"] },
    { "id": 98, "tasks": ["103"] },
    { "id": 99, "tasks": ["104"] },
    { "id": 100, "tasks": ["105"] },
    { "id": 101, "tasks": ["106"] },
    { "id": 102, "tasks": ["107"] },
    { "id": 103, "tasks": ["108"] },
    { "id": 104, "tasks": ["109"] }
  ]
}
```

## Phase 18: Mobile responsiveness of the marketing site (site/ only)

- [x] 110. Mobile responsiveness of the marketing site (site/ only)
  - Depends on task 109. Edit only `site/` (the Narrow_Branch of `site/src/engine/viewLayout.ts`, the existing `max-width: 900px` and `max-width: 520px` CSS blocks, and `site/tests/`). Do not change desktop CSS or animation code, dependencies, `frontend/`, `backend/` or build and deploy configuration. If a meaningful improvement needs an architectural or desktop-path change, do not make it and report it.
  - [x] 110.1 Capture BEFORE screenshots and diagnose defects
    - Capture the hero, each of the five chapters, Meet Kin, How it works, Features, the engineering section, Built with Kiro, the final call to action and the footer at 360x800, 393x873, 412x915 and 430x932, plus full-page captures at 1366x768 and 1920x1080, into `site/scratch/` (already git-ignored). Record the horizontal overflow (`scrollWidth` against viewport width) and the Tap_Target sizes at each Mobile_Viewport. Verify the portrait stretching claim for `groupLayout` with numbers, and list each concrete defect found.
    - _Requirements: 110.1, 110.5, 110.6, 110.7, 110.11, 110.15_
  - [x] 110.2 Fix portrait particle framing in the narrow branch of `groupLayout`
    - Change only the narrow `return` of `groupLayout` to a uniform scale derived from the smaller half-extent, centred horizontally, with exact numbers chosen from the screenshots. Add Vitest and fast-check tests in `site/tests/unit/` for Property 60 (frozen copy of the old function, `aspect >= 1.15`) and Property 61 (`aspect < 1.15`, box inside the viewport, centred, `sy / sx` in range), plus examples at the six viewports.
    - **Property 60: Wide-branch layout is unchanged**
    - **Property 61: Narrow-branch formation fits and keeps proportion**
    - **Validates: Requirements 110.1, 110.2, 110.3, 110.4**
  - [x] 110.3 Fix confirmed mobile spacing, readability, overflow and tap-target issues
    - For each defect confirmed in 110.1, edit only the existing `max-width: 900px` and `max-width: 520px` blocks (or new rules inside them) in `site/src/styles/{base,scenes,sections}.css`. Keep the Launch GitKin hosted URL, all anchors and the `pointer: false` mobile tier. Keep every section present and reachable and the formations morphing where WebGL renders. Add or extend Playwright checks for overflow, Tap_Target size and anchors at the four Mobile_Viewports.
    - _Requirements: 110.3, 110.5, 110.6, 110.7, 110.8, 110.9, 110.10, 110.11, 110.12, 110.13, 110.14_
  - [x] 110.4 Verify and report
    - Capture AFTER screenshots at the same six viewports. Run a pixel comparison of the 1366x768 and 1920x1080 screenshots against the BEFORE set (it must show no difference). Run `npm test`, `npm run test:e2e` and `npm run build` in `site/`. Report the results as single runs, the defects fixed, anything left unfixed under the stop condition, and that browser emulation is not equivalent to physical-device testing. Make no commit, no push and no deployment.
    - _Requirements: 110.4, 110.15, 110.16, 110.17, 110.18_

### Phase 18 Task Dependency Graph

The graph above covers tasks 1 to 109. This block covers task 110 only, so its wave ids restart at 0 and run after the last wave above.

```json
{
  "waves": [
    { "id": 0, "tasks": ["110.1"] },
    { "id": 1, "tasks": ["110.2"] },
    { "id": 2, "tasks": ["110.3"] },
    { "id": 3, "tasks": ["110.4"] }
  ]
}
```