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

- [-] 41. Final checkpoint - Phase 7 complete
  - Run `pytest` from `backend/` and report the exact passed, failed and skipped counts.
  - Commit the Phase 7 changes locally with a descriptive message; do not run `git push`, change remotes or modify git config.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 29.6, 33.5_

## Notes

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
    { "id": 40, "tasks": ["41"] }
  ]
}
```
