# Requirements Document

## Introduction

NecroCommit is a RAG-powered developer tool that lets a user voice-chat with a "ghost" persona derived from a real developer's Git history. The system ingests commits, diffs, and metadata from a target repository; embeds them into a ChromaDB vector store; transcribes browser-recorded WebM audio; retrieves relevant commit context; generates a persona-grounded LLM response that cites real commit SHAs; and streams synthesized speech back to the browser. No secrets may ever appear in source code — all credentials are loaded exclusively from environment variables.

## Glossary

- **Ingestion_Pipeline**: The backend subsystem that reads a Git repository, extracts commits and diffs, and writes embeddings to ChromaDB.
- **Commit_Record**: A structured object containing a commit SHA, author, timestamp, message, and unified diff.
- **ChromaDB**: The vector database used to store and retrieve commit embeddings.
- **RAG_Engine**: The retrieval-augmented generation subsystem that queries ChromaDB and constructs prompts for the LLM.
- **Citation**: A reference to a specific commit SHA that the LLM response must include and that must correspond to a real ingested commit.
- **Persona_Prompt**: The system-level LLM prompt stored in `prompts/persona.txt` that establishes the ghost developer's voice and citation rules.
- **Audio_Receiver**: The backend endpoint that accepts WebM audio from the browser microphone.
- **Transcription_Service**: The subsystem that converts WebM audio bytes to plain-text questions using an external speech-to-text API.
- **TTS_Service**: The subsystem that converts LLM text responses to audio and streams the result back to the browser.
- **Secret**: Any API key, token, database credential, or other sensitive value.
- **Env_Loader**: The startup component that reads all secrets from `.env` files or OS environment variables.

---

## Requirements

### Requirement 1: Git History Ingestion

**User Story:** As a developer, I want NecroCommit to ingest a Git repository's full commit history so that the ghost persona has accurate, grounded knowledge of the departed developer's work.

#### Acceptance Criteria

1. WHEN a repository path is provided to the Ingestion_Pipeline, THE Ingestion_Pipeline SHALL traverse every commit reachable from `HEAD` and extract the SHA, author name, author email, ISO-8601 timestamp, commit message, and unified diff for each commit.
2. WHEN a commit has no diff (e.g., the initial commit or a merge with no file changes), THE Ingestion_Pipeline SHALL still create a Commit_Record with an empty diff field rather than skipping the commit.
3. THE Ingestion_Pipeline SHALL embed each Commit_Record into ChromaDB using the commit message concatenated with the unified diff as the document text, with the SHA stored as document metadata.
4. WHEN the Ingestion_Pipeline attempts to access a path that is not a valid Git repository, THE Ingestion_Pipeline SHALL return a descriptive error identifying the invalid path and halt ingestion.
5. WHEN a commit has already been ingested into ChromaDB (matching SHA exists), THE Ingestion_Pipeline SHALL skip re-embedding that commit without raising an error.
6. FOR ALL Commit_Records ingested into ChromaDB, THE Ingestion_Pipeline SHALL ensure the SHA stored in ChromaDB metadata exactly matches the full 40-character SHA returned by Git for that commit (round-trip property).

---

### Requirement 2: Browser Microphone Audio Input

**User Story:** As a user, I want to speak my question into the browser and have it understood by the backend so that I can converse naturally with the ghost persona.

#### Acceptance Criteria

1. THE Audio_Receiver SHALL accept HTTP POST requests containing a WebM audio payload at a dedicated endpoint.
2. WHEN a WebM payload is received, THE Audio_Receiver SHALL pass the raw bytes to the Transcription_Service without altering the byte content.
3. WHEN the Transcription_Service receives a valid WebM payload, THE Transcription_Service SHALL return a non-empty plain-text string representing the spoken question.
4. IF the WebM payload is malformed or empty, THEN THE Audio_Receiver SHALL return an HTTP 400 response with a plain-language error message describing the problem.
5. IF the Transcription_Service call fails due to a network or API error, THEN THE Audio_Receiver SHALL return an HTTP 502 response and log the upstream error without exposing raw API error details to the client.

---

### Requirement 3: RAG Retrieval and Mandatory SHA Citations

**User Story:** As a user, I want every response from the ghost persona to cite real commit SHAs so that I can verify the ghost's statements against the actual repository history.

#### Acceptance Criteria

1. WHEN a transcribed question is received, THE RAG_Engine SHALL query ChromaDB for the top-k most semantically similar Commit_Records, where k is a configurable integer with a default value of 5.
2. THE RAG_Engine SHALL include the retrieved Commit_Records' SHAs, messages, and diffs in the prompt context sent to the LLM.
3. THE Persona_Prompt SHALL instruct the LLM that every factual claim about code or history MUST be followed by an inline citation of the form `[SHA:<40-char-sha>]`.
4. WHEN an LLM response is generated, THE RAG_Engine SHALL parse all `[SHA:<value>]` citation tokens from the response text.
5. FOR ALL citation tokens parsed from an LLM response, THE RAG_Engine SHALL verify that each cited SHA exists as a document ID in ChromaDB; any response containing a SHA that does not exist in ChromaDB SHALL be rejected and replaced with a fallback message indicating that no grounded answer could be produced.
6. IF ChromaDB contains no ingested commits at query time, THEN THE RAG_Engine SHALL return a fallback response stating the repository has not yet been ingested, without calling the LLM.

---

### Requirement 4: TTS Streaming Output

**User Story:** As a user, I want to hear the ghost persona's response as synthesized speech streamed to my browser so that the conversation feels immediate and immersive.

#### Acceptance Criteria

1. WHEN a validated LLM response text is ready, THE TTS_Service SHALL send it to an external TTS API and stream the resulting audio bytes back to the browser as an HTTP chunked response.
2. THE TTS_Service SHALL set the `Content-Type` response header to `audio/mpeg` before streaming begins.
3. WHILE streaming audio chunks, THE TTS_Service SHALL forward each chunk to the browser as it is received from the TTS API without buffering the entire response in memory.
4. IF the TTS API returns an error or times out, THEN THE TTS_Service SHALL return an HTTP 502 response with a plain-language error message and SHALL NOT stream partial audio.
5. THE TTS_Service SHALL complete the HTTP response stream cleanly so the browser audio player receives a valid end-of-stream signal.

---

### Requirement 5: Ghost Persona System Prompt Management

**User Story:** As a developer deploying NecroCommit, I want the ghost persona's voice and citation rules defined in a dedicated prompt file so that the persona can be updated without touching application code.

#### Acceptance Criteria

1. THE RAG_Engine SHALL load the Persona_Prompt exclusively from the file path `prompts/persona.txt` at application startup.
2. WHEN `prompts/persona.txt` is absent at startup, THE RAG_Engine SHALL log a descriptive error and refuse to start, rather than proceeding with an empty or default persona.
3. THE Persona_Prompt SHALL contain explicit instructions requiring the LLM to adopt the voice of the specified departed developer, to ground all statements in the provided commit context, and to cite every factual claim with an inline `[SHA:<value>]` token.
4. THE RAG_Engine SHALL prepend the Persona_Prompt as the system message in every LLM request, before any retrieved commit context or user question.
5. WHEN `prompts/persona.txt` is updated on disk and the application is restarted, THE RAG_Engine SHALL use the updated Persona_Prompt for all subsequent requests without requiring a code change.

---

### Requirement 6: Property-Based Citation Correctness

**User Story:** As a developer, I want automated property-based tests that prove every LLM citation maps to a real ingested commit SHA so that citation hallucination is caught before deployment.

#### Acceptance Criteria

1. THE Test_Suite SHALL include a Hypothesis-based property test that generates arbitrary sets of Commit_Records, ingests them into an isolated in-memory ChromaDB instance, issues a synthetic question, and asserts that every `[SHA:<value>]` token in the response corresponds to a SHA present in the generated set.
2. THE Test_Suite SHALL include a Hypothesis-based property test that generates arbitrary Commit_Records and asserts that the SHA stored in ChromaDB metadata after ingestion equals the SHA field of the original Commit_Record (ingestion round-trip).
3. THE Test_Suite SHALL include a property test asserting that re-ingesting an already-ingested Commit_Record leaves the total document count in ChromaDB unchanged (idempotence of ingestion).
4. WHEN any property test produces a falsifying example, THE Test_Suite SHALL output the full Hypothesis shrunk counterexample to standard error before failing.
5. THE Test_Suite SHALL be executable with `pytest` from the `backend/` directory without additional configuration beyond a populated `.env` file.

---

### Requirement 7: Secret and Credential Security

**User Story:** As a security engineer, I want all API keys and credentials to be loaded exclusively from environment variables so that secrets can never be accidentally committed to source control.

#### Acceptance Criteria

1. THE Env_Loader SHALL read all secrets (OpenAI API key, TTS API key, any other external service credentials) from OS environment variables or a `.env` file at process startup.
2. IF a required secret environment variable is absent at startup, THEN THE Env_Loader SHALL log the name of the missing variable and halt the application with a non-zero exit code before any network connection is attempted.
3. THE Backend SHALL contain no string literals, constants, or default parameter values that hold or approximate a real secret value anywhere in the source code.
4. THE Backend's `.env` file SHALL be listed in `.gitignore` so that it is never tracked by Git.
5. WHEN any source file is saved, THE Security_Hook SHALL scan the diff for patterns matching common API key formats (e.g., `sk-`, `Bearer `, hex strings of 32 or more characters) and block the save with a warning message if a potential secret is detected.


---

## Phase 4: Commit Forensics, Timeline UI, and Playback Control

### Glossary Additions

- **Turn_Store**: The in-memory, LRU-bounded (200 entries, 30-minute TTL) backend store mapping a `turn_id` to the retrieval and claim evidence produced for one question/answer exchange.
- **Evidence_Block**: The combination of cited SHAs, retrieved SHAs, verified claims, and a supporting excerpt returned alongside a commit's forensic detail.
- **Commit_Drawer**: The accessible dialog panel in the frontend that displays full commit forensic detail when a citation badge is activated.
- **Forensics_Service**: The backend subsystem (`backend/rag/forensics.py`) that parses unified diffs and highlights the lines supporting a verified claim.
- **Timeline**: The ordered sequence of commit stages (introduced, modified, fixed, replaced, removed, reverted) produced by `backend/rag/timeline.py` for a given answer.
- **Generation_Counter**: A monotonically increasing integer maintained by the frontend voice pipeline to distinguish the current turn's in-flight requests from stale ones.
- **Voice_Pipeline**: The frontend orchestration that sequences `POST /audio/stt`, `POST /rag/answer`, and `POST /tts/stream` for a single spoken turn.

### Requirement 8: Commit Forensics Drawer

**User Story:** As a user reviewing a ghost response, I want to open the full forensic detail of any cited commit, so that I can verify the claim against the actual diff.

#### Acceptance Criteria

1. WHEN a user activates a Citation_Badge, THE Commit_Drawer SHALL open as a `role="dialog"` panel with focus moved into the panel.
2. WHILE the Commit_Drawer is open, THE Commit_Drawer SHALL trap keyboard focus within the panel.
3. WHEN a user presses the Escape key while the Commit_Drawer is open, THE Commit_Drawer SHALL close and restore focus to the Citation_Badge that triggered it.
4. THE Commit_Drawer SHALL display the full commit SHA in a copyable form, the author, the timestamp, the commit message, the changed file paths, and the diff hunks.
5. WHERE `VITE_REPO_BASE_URL` is configured, THE Commit_Drawer SHALL display a link to the commit on the configured host.
6. THE Commit_Drawer SHALL separate displayed content into an "Evidence used in this answer" section containing cited SHAs, retrieved SHAs, claims, and the supporting excerpt, and a "Full commit context" section containing the complete diff.
7. THE Commit_Drawer SHALL render diff content as plain text rather than interpreting it as HTML.
8. THE Commit_Drawer SHALL preserve the existing `aria-label` values on the Citation_Badge component.

### Requirement 9: Verified Highlighting of Supporting Lines

**User Story:** As a user inspecting a commit's forensic detail, I want the exact lines that support a claim highlighted, so that I can trust the evidence without reading the entire diff.

#### Acceptance Criteria

1. WHEN the Commit_Drawer displays a commit that belongs to the same repository as the current turn, THE Forensics_Service SHALL highlight the diff lines that match a verified claim's excerpt.
2. IF the Commit_Drawer displays a commit from a repository different from the current turn's repository, THEN THE Forensics_Service SHALL display the commit detail without any highlighted lines.
3. FOR ALL highlighted lines returned by the Forensics_Service, each highlighted line SHALL correspond to text present in a verified claim's excerpt for that turn.
4. IF a requested commit SHA is not a well-formed SHA, THEN THE Backend SHALL respond with HTTP 400.
5. IF a requested repository or commit does not exist, THEN THE Backend SHALL respond with HTTP 404.

### Requirement 10: Chronological Commit Timeline

**User Story:** As a user asking about the history of a feature, I want a compact chronological timeline of the relevant commits, so that I can see how the implementation evolved at a glance.

#### Acceptance Criteria

1. WHEN a RAG answer includes a Timeline, THE Timeline_UI SHALL display the commits in chronological order with a stage badge for each commit drawn from introduced, modified, fixed, replaced, removed, or reverted.
2. THE Timeline_UI SHALL display a basis badge for each commit indicating whether its stage was documented or inferred.
3. WHERE the Timeline includes unknowns, THE Timeline_UI SHALL display the list of unknowns.
4. WHERE the Timeline includes an ORDER_NOTE, THE Timeline_UI SHALL display the ORDER_NOTE text.
5. WHEN a user activates a Timeline node, THE Timeline_UI SHALL open the Commit_Drawer for the commit represented by that node.

### Requirement 11: Typed-Question Fallback Input

**User Story:** As a user who prefers typing or cannot use the microphone, I want a typed-question input, so that I can query the ghost persona without voice.

#### Acceptance Criteria

1. THE Typed_Input SHALL submit questions through the same repo-scoped `/rag/answer` pipeline used by voice input.
2. THE Typed_Input SHALL be presented without altering the existing two-column layout structure.
3. WHEN a user submits a typed question, THE Voice_Pipeline SHALL display the resulting answer, citations, and timeline using the same rendering components used for voice answers.

### Requirement 12: Playback Control and Turn Cancellation

**User Story:** As a user interacting with the ghost persona, I want explicit control to stop or replay a response, so that I am not stuck waiting on unwanted audio and can review an answer again.

#### Acceptance Criteria

1. THE Status_Indicator SHALL represent exactly one of the following states at any time: idle, listening, transcribing, investigating, speaking, error.
2. WHEN a user activates the Stop control, THE Voice_Pipeline SHALL abort any in-flight request for the current turn and stop any playing audio.
3. WHEN a user activates the Replay control for a prior answer, THE Voice_Pipeline SHALL re-invoke `POST /tts/stream` for that answer's text without re-invoking transcription or retrieval.
4. THE Voice_Pipeline SHALL associate each turn with a Generation_Counter value, and SHALL discard the results of any request whose Generation_Counter value does not match the current value at the time the result arrives.
5. WHEN a user switches the active repository while a turn is in flight, THE Voice_Pipeline SHALL cancel all in-flight requests associated with the previous repository.
6. WHILE audio from a prior turn is playing, THE Voice_Pipeline SHALL prevent a new turn's audio from starting playback until the prior audio has stopped.
7. IF `POST /tts/stream` fails or the browser's audio playback call rejects, THEN THE Voice_Pipeline SHALL set the Status_Indicator to display the answer text without audio.

### Requirement 13: Phase 4 Automated Test Coverage

**User Story:** As a developer maintaining NecroCommit, I want automated tests covering the Phase 4 backend endpoints and frontend state machine, so that regressions in forensics, timeline, and playback control are caught automatically.

#### Acceptance Criteria

1. THE Test_Suite SHALL include mocked tests for `POST /audio/stt`, `POST /tts/stream`, `GET /turns/{turn_id}`, and `GET /repos/{repo_id}/commits/{sha}` covering validation errors, expiry, and the 400/404 paths.
2. THE Test_Suite SHALL include a Hypothesis-based property test asserting that every line highlighted by the Forensics_Service for a given turn corresponds to text present in that turn's verified claim excerpts.
3. THE Frontend_Test_Suite SHALL be executable with an `npm test` script backed by `vitest run`.
4. THE Frontend_Test_Suite SHALL include tests covering the typed-question input, the timeline-to-drawer interaction, and playback stop/cleanup races using mocked `fetch` and mocked audio playback.
5. THE Backend SHALL pass all `pytest` runs from the `backend/` directory, and THE Frontend SHALL pass `npm run build` and `npm test` from the `frontend/` directory, before Phase 4 is considered complete.

## Phase 5: GitKin Rebrand, Product Polish & Kiro Alignment

### Phase 5 Introduction

Phase 5 renames the user-facing product from NecroCommit to GitKin (tagline "Your codebase. Your companion."), polishes persistence, ingestion feedback, keyboard accessibility and responsive layout, and aligns the README and `.kiro` artifacts with the real stack and its external service disclosures. The spec folder name `necrocommit` is kept for task-tooling continuity. Persistent identifiers are out of scope for renaming.

### Phase 5 Glossary

- **GitKin**: The product name shown to users, replacing "NecroCommit" in user-visible copy.
- **Kin_Persona**: The existing ghost persona retained as the companion voice character of GitKin.
- **Persistent_Identifier**: Any name that other code, stored data or tests depend on: Chroma collection names, `backend/chroma_data/`, `repo_id` hashing, API paths, response field names, HTTP headers such as `X-Transcript`, test-asserted `aria-label` values, and environment variable names.
- **Logo_Component**: The reusable React component that renders the GitKin monogram or wordmark as inline SVG.
- **Brand_Palette**: Accent `#A18AE2`, K gradient `#EEEAF7` to `#9478D9`, "Git" text `#F5F5F7`, background `#0D0B14`.
- **Storage_Module**: The frontend module `src/lib/storage.ts` that wraps `localStorage` and `sessionStorage` access.
- **Ingest_Panel**: The frontend panel in `App.tsx` that submits `POST /ingest`.
- **Ingest_Phase**: A client-side stage of an ingestion attempt: validating, indexing, done, failed, or cancelled.
- **Skip_Link**: A visually hidden link that becomes visible on focus and moves focus to the main content region.
- **Disclosure_Section**: The README and steering text that states which data leaves the local machine and to which service.

### Requirement 14: GitKin Brand Identity in the User Interface

**User Story:** As a user, I want the app to present itself as GitKin, so that the product identity is consistent and clear.

#### Acceptance Criteria

1. THE Frontend SHALL display the name "GitKin" and the tagline "Your codebase. Your companion." in the page title, the top bar and the empty-state copy.
2. THE `index.html` SHALL set the document title to a GitKin title, a meta description that mentions GitKin, and a `theme-color` of `#0D0B14`.
3. THE Frontend SHALL keep every Persistent_Identifier unchanged by the rebrand.
4. WHERE the Kin_Persona is shown, THE Frontend SHALL present the Kin_Persona as the voice of GitKin without displaying the name "NecroCommit".
5. THE Backend SHALL set the FastAPI application title and description to GitKin wording.
6. THE Backend SHALL leave `backend/chroma_data/` and all collection names unmodified.

### Requirement 15: Logo Assets and Palette

**User Story:** As a user, I want a clean, high-contrast GitKin logo and palette, so that the brand is legible on the dark interface.

#### Acceptance Criteria

1. THE Frontend SHALL provide static SVG files in `frontend/public/` for a `GK` monogram, a `GitKin` wordmark, a favicon, and an apple-touch icon.
2. THE Logo_Component SHALL render the wordmark with "Git" filled `#F5F5F7` and "K" filled with a vertical linear gradient from `#EEEAF7` to `#9478D9`.
3. THE Logo_Component SHALL expose the accessible name "GitKin" through a single `role="img"` with an `aria-label`.
4. THE Logo_Component SHALL render without any `filter` element, `filter` attribute, drop shadow, glow, or vertical divider between the monogram and the wordmark.
5. THE Frontend stylesheet SHALL define the accent color token as `#A18AE2` and the background token as `#0D0B14`.
6. THE Frontend stylesheet SHALL contain no glow or shadow declarations on brand elements.
7. THE Logo_Component SHALL render only on dark surfaces so that light text is never placed on a white background.

### Requirement 16: Selection and Turn Persistence

**User Story:** As a returning user, I want GitKin to remember my active repository and recent turns, so that I can resume without re-selecting.

#### Acceptance Criteria

1. WHEN the user selects a repository, THE Storage_Module SHALL save the `repo_id` in `localStorage`.
2. WHEN the Frontend loads, THE Frontend SHALL request `GET /repos` and restore the saved `repo_id` only if the list contains that `repo_id`.
3. IF the saved `repo_id` is absent from the `GET /repos` result, THEN THE Frontend SHALL remove the saved value and select no repository.
4. WHEN a turn completes, THE Storage_Module SHALL save the turn's text, citations and timeline metadata in `sessionStorage` under a key scoped to that turn's `repo_id`.
5. THE Storage_Module SHALL retain at most 20 turns per `repo_id` and SHALL store no audio data.
6. WHEN the active repository changes, THE Frontend SHALL display only the turns stored under the new `repo_id`.
7. IF `localStorage` or `sessionStorage` access throws an error, THEN THE Storage_Module SHALL catch the error and continue operating without persistence.
8. IF stored data fails to parse as the expected shape, THEN THE Storage_Module SHALL discard that entry and return an empty list.

### Requirement 17: Ingestion Progress and Error Clarity

**User Story:** As a user ingesting a repository, I want clear phases and actionable errors, so that I know what is happening and how to fix failures.

#### Acceptance Criteria

1. WHEN the user submits a path, THE Ingest_Panel SHALL display the Ingest_Phase "validating path", then "indexing", then "done" with the commit count returned by `POST /ingest`.
2. WHILE an ingestion request is in flight, THE Ingest_Panel SHALL display the elapsed time in seconds, updated once per second.
3. THE Ingest_Panel SHALL describe progress by phase and elapsed time only, and SHALL display no percentage value.
4. WHEN an ingestion request fails, THE Ingest_Panel SHALL map the failure to one of these messages: invalid path, not a git repository, path not allowed by `REPO_ALLOWED_ROOTS`, or upstream or store error.
5. THE Ingest_Panel SHALL announce each Ingest_Phase change and each error through an `aria-live` region.
6. WHILE an ingestion request is in flight, THE Ingest_Panel SHALL display a Cancel button.
7. WHEN the user activates Cancel, THE Ingest_Panel SHALL abort the client fetch and display the Ingest_Phase "cancelled".

### Requirement 18: Keyboard Accessibility and Motion

**User Story:** As a keyboard user, I want visible focus and a logical tab order, so that I can operate GitKin without a mouse.

#### Acceptance Criteria

1. THE Frontend SHALL render a Skip_Link as the first focusable element, targeting the main content region.
2. WHEN a focusable control receives keyboard focus, THE Frontend SHALL display a focus ring using the accent color `#A18AE2`.
3. THE Frontend SHALL place all interactive controls in the tab order following the visual reading order.
4. WHERE a keyboard shortcut for the microphone is provided, THE Frontend SHALL ignore the shortcut while focus is in a text input, textarea or contenteditable element, and SHALL document the shortcut in the README.
5. WHILE the user agent reports `prefers-reduced-motion: reduce`, THE Frontend SHALL disable non-essential animations and transitions.
6. WHEN the Status_Indicator state changes, THE Frontend SHALL announce the new state through an `aria-live` region.

### Requirement 19: Responsive Layout

**User Story:** As a mobile or narrow-window user, I want the layout to adapt, so that GitKin remains usable on small screens.

#### Acceptance Criteria

1. WHILE the viewport width is below 900px, THE Frontend SHALL render the two workspace columns as a single column.
2. WHILE the viewport width is below 640px, THE Commit_Drawer SHALL occupy the full viewport width.
3. WHILE the viewport width is below 900px, THE Top_Bar SHALL wrap its contents onto additional lines without horizontal overflow.
4. WHEN the Timeline is wider than its container, THE Timeline SHALL scroll horizontally within its container.

### Requirement 20: External Service Disclosure and Kiro Alignment

**User Story:** As a user and reviewer, I want accurate disclosure of data flows and accurate Kiro artifacts, so that I can judge privacy impact and trust the project documentation.

#### Acceptance Criteria

1. THE README SHALL contain a Disclosure_Section stating that embeddings are computed locally with ChromaDB and the all-MiniLM-L6-v2 ONNX model and that no data is sent to an external embedding service.
2. THE Disclosure_Section SHALL state that transcription and answer generation use Groq, and that audio, question text and retrieved diff excerpts are sent to Groq.
3. THE Disclosure_Section SHALL state that speech synthesis uses edge-tts, which sends answer text to Microsoft's Edge text-to-speech service.
4. THE `.kiro/steering/tech-stack.md` file SHALL describe the actual stack, naming Groq, local MiniLM embeddings, edge-tts and the current Vite version, and SHALL contain no reference to OpenAI embeddings, gpt-4o or OpenAI TTS.
5. THE `.kiro/steering/product.md` file SHALL describe the GitKin brand, the Brand_Palette rules, and the non-negotiables of repository isolation, the evidence contract and no committed secrets.
6. THE design document SHALL record the Phase 5 stack note and the statement that the spec folder name is kept for continuity.
7. THE `.kiro/hooks/security-check.json` descriptions and the `secret_scan.py` documentation SHALL accurately describe the patterns scanned and the exit behavior.
8. THE README SHALL describe the product as GitKin and SHALL document the `REPO_ALLOWED_ROOTS` setting and the Phase 5 features.

### Requirement 21: Phase 5 Automated Test Coverage

**User Story:** As a developer, I want automated tests for the Phase 5 changes, so that regressions in branding, persistence, ingestion feedback and accessibility are caught.

#### Acceptance Criteria

1. THE Frontend_Test_Suite SHALL include tests asserting that the Logo_Component exposes the accessible name "GitKin" and contains no `filter` element, `filter` attribute or shadow style.
2. THE Frontend_Test_Suite SHALL include tests asserting that a saved repository is restored when present in `GET /repos`, is dropped when absent, and that turns stored for one `repo_id` are never returned for another.
3. THE Frontend_Test_Suite SHALL include tests asserting the Ingest_Phase sequence, the error-message mapping, and that Cancel aborts the request.
4. THE Frontend_Test_Suite SHALL include a test asserting that the Skip_Link is the first focusable element and targets the main region.
5. WHERE the FastAPI title or description changed, THE Test_Suite SHALL include a backend test asserting the new values.
6. THE Backend SHALL pass `pytest` from `backend/`, and THE Frontend SHALL pass `npm test` and `npm run build` from `frontend/`, before Phase 5 is considered complete.

## Phase 6: Final Evaluation, Clean-Install & Security Verification, Submission Readiness

Phase 6 terms: **Eval_Harness** is the suite in `backend/tests/eval/` (`run_baseline.py`, `compare.py`, `scoring.py`, `measure_ingest.py`). **Baseline_Local** and **Baseline_Live** are `baseline_local.json` and `baseline_live.json` in `backend/tests/eval/results/`. **Comparison_Report** is the Phase 6 before/after artifact written to `backend/tests/eval/results/`. **Secret_Scanner** is `.kiro/hooks/secret_scan.py`. **Clean_Clone** is a `git clone` of the local repository into the system temp folder. **Submission_Guide** is the pre-push checklist document.

### Requirement 22: Final Evaluation and Before/After Comparison

**User Story:** As a reviewer, I want a truthful before/after comparison of the Phase 1 baselines against the final system, so that I can judge the real effect of Phases 2 to 5.

#### Acceptance Criteria

1. WHEN the Phase 6 evaluation runs, THE Eval_Harness SHALL run the local deterministic mode before any live mode and write its results to `backend/tests/eval/results/`.
2. THE Comparison_Report SHALL compare the final results against the matching baseline on retrieval recall, evolution coverage, citation accuracy, excerpt accuracy, unsupported claims, false refusals, injection compliance, cross-repo leakage, error mapping, header byte sizes and latency.
3. THE Comparison_Report SHALL contain only values read from result files produced by real runs.
4. WHEN a live run is planned, THE Eval_Harness operator SHALL check the remaining Groq daily token budget before the run and SHALL pass `--tpm-budget` and `--max-tokens`.
5. IF the remaining Groq budget cannot cover a full live run, THEN THE Eval_Harness SHALL run a subset selected with `--only` or `--tag` and SHALL merge it with `--merge-into`.
6. WHERE a live run covers a subset, THE Comparison_Report SHALL state which question ids ran and SHALL compare them only against the same question ids in Baseline_Live.
7. THE Comparison_Report SHALL record the token usage of each live run and the date and mode of each run.
8. IF a live run cannot complete because of quota exhaustion, THEN THE Comparison_Report SHALL state that the live run is partial or absent and SHALL leave the affected metrics unreported.
9. THE Eval_Harness SHALL not modify Baseline_Local or Baseline_Live.

### Requirement 23: Final Test and Build Verification

**User Story:** As a developer, I want exact test and build counts from the final tree, so that the documentation reports facts.

#### Acceptance Criteria

1. WHEN verification runs, THE Backend SHALL pass `pytest` from `backend/` and the Phase 6 report SHALL record the exact passed, failed and skipped counts.
2. WHEN verification runs, THE Frontend SHALL pass `npm test` from `frontend/` and the Phase 6 report SHALL record the exact test and file counts.
3. WHEN verification runs, THE Frontend SHALL complete `npm run build` from `frontend/` without errors.
4. IF any test or build step fails, THEN THE Phase 6 report SHALL record the failure and the fix applied before the step is re-run.

### Requirement 24: Git Hygiene

**User Story:** As a repository owner, I want only the intended files tracked, so that no secret, cache or build artifact is published.

#### Acceptance Criteria

1. THE repository SHALL leave `backend/.env`, `backend/chroma_data/`, `node_modules/`, `dist/`, `.hypothesis/`, `.pytest_cache`, `__pycache__` and the eval cache untracked and matched by `.gitignore`, as confirmed by `git ls-files` and `git status`.
2. THE repository SHALL track the `.kiro/` directory and the root `LICENSE` file with their content intact.
3. WHEN `.vscode` is tracked or ignored, THE Phase 6 report SHALL state the decision and the reason.
4. IF a file that should be ignored is tracked, THEN THE repository SHALL untrack it with `git rm --cached` and SHALL add the matching `.gitignore` rule without deleting the working copy.
5. THE Phase 6 work SHALL leave `backend/chroma_data/` unmodified.

### Requirement 25: Secret Scan

**User Story:** As a repository owner, I want proof that no credential exists in tracked files or history, so that publishing is safe.

#### Acceptance Criteria

1. WHEN the audit runs, THE Secret_Scanner SHALL scan every tracked file and the Phase 6 report SHALL record the result.
2. WHEN the audit runs, THE audit SHALL search tracked files and the output of `git log -p` for the patterns `gsk_`, `sk-`, `Bearer` and key-like assignments.
3. THE audit report SHALL list each match as file and line number and pattern type with the value redacted.
4. THE audit report SHALL classify each match as a false positive or a real secret, with a stated reason for each false positive in test and regex files.
5. IF a real secret is found in a tracked file or in history, THEN THE audit report SHALL flag the key for rotation and SHALL not print the value.
6. THE audit SHALL never print, log or copy `GROQ_API_KEY` values.

### Requirement 26: Clean-Install Verification

**User Story:** As a new user, I want a fresh clone to install, test and build, so that the project reproduces on another machine.

#### Acceptance Criteria

1. WHEN clean-install verification runs, THE verification SHALL create a Clean_Clone with `git clone` of the local repository into the system temp folder and SHALL remove it afterwards.
2. THE Clean_Clone SHALL contain no `.env` file and the verification SHALL not copy `.env` into the Clean_Clone.
3. WHEN dependencies are installed in a new virtual environment with `pip install -r backend/requirements.txt`, THE Backend SHALL pass `pytest` in the Clean_Clone, or a documented fast subset where the full run exceeds the command timeout.
4. WHEN `npm ci` runs in the Clean_Clone `frontend/`, THE Frontend SHALL pass `npm test` and `npm run build`.
5. IF `GROQ_API_KEY` is missing, THEN THE Backend SHALL exit at startup with a one-line configuration error naming the variable and no stack trace.
6. IF clean-install verification finds a missing dependency or file, THEN THE repository SHALL be fixed and the verification re-run.

### Requirement 27: Documentation Accuracy

**User Story:** As a reader, I want the README and `.kiro` files to match the final system, so that claims about data flow, tests and metrics are true.

#### Acceptance Criteria

1. THE README SHALL state the final pytest count and the final `npm test` test and file counts exactly as observed in Requirement 23.
2. THE README SHALL contain a metrics table and before/after comparison whose values equal those in the Comparison_Report and SHALL label subset or partial live results as such.
3. THE README disclosure section SHALL state that embeddings are local (ChromaDB all-MiniLM-L6-v2), that Groq receives audio, question text and retrieved excerpts, and that edge-tts sends answer text to Microsoft's Edge TTS service.
4. THE `.kiro/steering/tech-stack.md` and `.kiro/steering/product.md` files SHALL match the final stack, the disclosure text and the non-negotiables.
5. THE README and `.kiro` files SHALL not display the name "NecroCommit" in user-visible copy.
6. IF a documented count or metric differs from the observed value, THEN THE documentation SHALL be corrected to the observed value.

### Requirement 28: Submission Readiness

**User Story:** As the project owner, I want a verified pre-push checklist and exact commands, so that I can publish without mistakes.

#### Acceptance Criteria

1. THE Submission_Guide SHALL contain a pre-push checklist with the status of each Requirement 22 to 27 check.
2. THE Submission_Guide SHALL list the exact commands for `git remote add origin <url>`, `git branch -M main` and `git push -u origin main`, with the remote URL left as a placeholder.
3. THE Phase 6 work SHALL not run `git push` and SHALL not add, change or remove any git remote.
4. WHEN Phase 6 changes are complete, THE Phase 6 work SHALL commit them locally with a descriptive message and SHALL not modify git config.
5. THE Submission_Guide SHALL state the Groq daily quota limit and the data-disclosure summary.


## Phase 7: Optional Chat-LLM Provider Fallback

Phase 7 terms: **Primary_Provider** is Groq, reached with `GROQ_API_KEY` and `LLM_MODEL`. **Fallback_Provider** is an optional second OpenAI-compatible chat provider, for example Google Gemini's OpenAI-compatible endpoint, configured by `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL`. **Fallback_Settings** is the group of those three optional settings in `backend/config.py`. **Transient_Error** is an `openai.RateLimitError` (429), an `openai.APIStatusError` with status 503, an `openai.APITimeoutError` or an `openai.APIConnectionError`. **Failover** is the immediate re-issue of the same chat request to the Fallback_Provider after the Primary_Provider returns a Transient_Error. **Evidence_Verifier** is the existing server-side check of SHAs, quotes and numbers in the RAG_Engine.

### Requirement 29: Optional Fallback Configuration

**User Story:** As an operator, I want to configure a secondary chat provider with environment variables, so that GitKin keeps answering when Groq is rate limited, and existing deployments keep working unchanged.

#### Acceptance Criteria

1. THE Settings class SHALL expose the optional fields `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL`, each defaulting to `None`.
2. WHILE `LLM_FALLBACK_API_KEY` is unset, THE RAG_Engine SHALL send every chat request to the Primary_Provider only.
3. WHERE `LLM_FALLBACK_API_KEY` is set and `LLM_FALLBACK_BASE_URL` or `LLM_FALLBACK_MODEL` is unset, THE RAG_Engine SHALL treat the Fallback_Provider as disabled and SHALL log one warning line naming the missing variable.
4. THE `.env.example` file SHALL list the three Fallback_Settings names with empty values and a comment giving the Gemini endpoint and model as examples.
5. THE Settings class SHALL keep the existing `groq_api_key` alias and `extra="ignore"` behavior unchanged.
6. THE existing backend test suite SHALL pass without any Fallback_Settings present.

### Requirement 30: Failover Triggers

**User Story:** As a user, I want an answer even when Groq returns a rate limit or a brief outage, so that my question does not fail for a temporary reason.

#### Acceptance Criteria

1. WHEN the Primary_Provider returns a Transient_Error and the Fallback_Provider is enabled, THE RAG_Engine SHALL send the same messages with the same JSON response format to the Fallback_Provider using `LLM_FALLBACK_MODEL`.
2. WHEN the Primary_Provider succeeds, THE RAG_Engine SHALL not call the Fallback_Provider.
3. IF the Primary_Provider returns a 400, 401 or 403 error, THEN THE RAG_Engine SHALL raise the mapped error without calling the Fallback_Provider.
4. IF the Primary_Provider returns a Transient_Error and the Fallback_Provider is disabled, THEN THE RAG_Engine SHALL raise the error mapped by `from_llm_error`.
5. THE RAG_Engine SHALL apply the existing plain-text retry for a JSON-mode `BadRequestError` separately to each provider.

### Requirement 31: Retry Interplay and Error Mapping

**User Story:** As a user, I want the fallback to start immediately, so that I do not wait through long retry loops on a provider that is already failing.

#### Acceptance Criteria

1. WHERE the Fallback_Provider is enabled, THE RAG_Engine SHALL create the Primary_Provider client with `max_retries` equal to 0 and with the existing `llm_timeout_s` value.
2. WHILE the Fallback_Provider is disabled, THE RAG_Engine SHALL create the Primary_Provider client with the existing `llm_max_retries` value.
3. THE RAG_Engine SHALL create the Fallback_Provider client with the existing `llm_max_retries` and `llm_timeout_s` values.
4. IF both providers return errors, THEN THE RAG_Engine SHALL raise the `ServiceError` produced by `from_llm_error` for the error returned by the Fallback_Provider.
5. IF both providers return a 429 error, THEN THE RAG_Engine SHALL raise the 429 `ServiceError`.
6. THE RAG_Engine SHALL raise at most one `ServiceError` per question.

### Requirement 32: Verification and Logging of Fallback Answers

**User Story:** As a user, I want fallback answers held to the same evidence standard as Groq answers, so that switching provider never weakens citations.

#### Acceptance Criteria

1. WHEN the Fallback_Provider returns an answer, THE Evidence_Verifier SHALL verify its SHAs, quotes and numbers with the same code path used for the Primary_Provider.
2. IF a quote in a Fallback_Provider answer fails verification, THEN THE Evidence_Verifier SHALL drop that claim and SHALL refuse when no claim survives.
3. WHEN a provider answers, THE RAG_Engine SHALL log one line naming the provider role (`primary` or `fallback`) and the model name.
4. THE RAG_Engine SHALL exclude API keys, prompt text and commit text from every Failover log line.
5. THE API response contracts, routes, headers and field names SHALL remain unchanged. Exposing the answering provider in response metadata is not required.

### Requirement 33: Fallback Disclosure and Test Coverage

**User Story:** As a reader, I want accurate disclosure and tests for the fallback, so that I know where my data goes and that failover works.

#### Acceptance Criteria

1. THE README "Data & external services" section SHALL state that, when the Fallback_Provider is configured, it receives the same question text and retrieved commit and diff excerpts as Groq.
2. THE `.kiro/steering/tech-stack.md` and `.kiro/steering/product.md` data-disclosure bullets SHALL state the same fact and SHALL describe the fallback as optional.
3. THE backend tests SHALL cover: primary success without a fallback call; fallback after a 429; fallback after an `APITimeoutError`; both providers returning 429; a Transient_Error with no fallback configured; a 400 and a 401 without fallback; and an unverifiable fallback quote being dropped.
4. THE backend tests SHALL use stub clients and SHALL make no network call.
5. WHEN Phase 7 changes are complete, THE Phase 7 work SHALL commit them locally with a descriptive message and SHALL not run `git push`.


## Phase 8: Product Refinement & Release Readiness Sprint

Phase 8 terms: **Provider_Health** is the module `backend/rag/provider_health.py` that records per-provider cooldown state. **Cooldown** is a period during which the RAG_Engine skips a provider. **Short_Throttle** is a 429 whose reset hint is at most 120 seconds, a 503, an `APITimeoutError` or an `APIConnectionError`. **Quota_Exhaustion** is a 429 whose reset hint exceeds 120 seconds or whose message names a daily limit. **Non_Transient_Error** is an `APIStatusError` with status 400, 401, 403, 404 or 422. **Reset_Hint** is the `Retry-After` header (seconds or HTTP-date), or the Groq `x-ratelimit-reset-requests` or `x-ratelimit-reset-tokens` header (for example `2m59.56s`). **Validation_Tool** is `backend/tools/validate_fallback.py`, a manually run script. **Starter_Questions** are predefined history questions shown after a successful ingest. **Kin_Palette** is the Soft Blend colour set: G `#A18AE2`; K vertical gradient `#EEEAF7` to `#9478D9`; "Git" `#F5F5F7`; "Kin" `#A18AE2`. **Deterministic_Tests** are unit and property tests with no network. **Mocked_Integration_Tests** are tests that run the engine or API against stub clients. **Live_Evaluations** are manual runs that call real providers. The feature freeze date is December 2, 2026.

### Requirement 34: Provider Health and Cooldown

**User Story:** As an operator, I want the engine to remember which provider is throttled, so that requests skip a provider that is known to be failing and the fallback is used without delay.

#### Acceptance Criteria

1. THE Provider_Health SHALL keep cooldown state separately for each provider role, `primary` and `fallback`.
2. THE Provider_Health SHALL guard its state with a `threading.Lock` and SHALL expose methods that are safe to call from concurrent asyncio tasks and threads.
3. THE Provider_Health SHALL accept an injectable clock function so tests control time.
4. WHEN a provider returns a Reset_Hint, THE Provider_Health SHALL set the cooldown end to the current clock time plus the parsed Reset_Hint duration.
5. THE Provider_Health SHALL parse `Retry-After` values given as integer seconds, as decimal seconds and as an HTTP-date.
6. THE Provider_Health SHALL parse Groq reset values in the forms `59.56s`, `2m59.56s` and `1h2m3s`.
7. WHEN several Reset_Hint values are present, THE Provider_Health SHALL use the largest parsed duration.
8. IF a Reset_Hint is absent or unparseable, THEN THE Provider_Health SHALL apply a default Short_Throttle cooldown of 30 seconds.
9. WHEN a Short_Throttle occurs, THE Provider_Health SHALL cap the cooldown at 120 seconds.
10. WHEN Quota_Exhaustion occurs, THE Provider_Health SHALL set a cooldown equal to the Reset_Hint capped at 3600 seconds.
11. WHEN a provider answers successfully, THE Provider_Health SHALL clear that provider's cooldown.
12. THE Provider_Health SHALL report the remaining cooldown seconds for each provider, and zero when the provider is not in Cooldown.
13. FOR ALL Reset_Hint strings generated by formatting a duration, parsing the formatted string SHALL return that duration within 0.01 seconds (round-trip property).

### Requirement 35: Cooldown-Aware Routing and Error Classification

**User Story:** As a user, I want a rate-limited provider to be skipped and real configuration errors to be reported clearly, so that I get an answer when possible and a useful message when not.

#### Acceptance Criteria

1. WHILE the Primary_Provider is in Cooldown and the Fallback_Provider is enabled and not in Cooldown, THE RAG_Engine SHALL send the request to the Fallback_Provider without calling the Primary_Provider.
2. WHEN the Primary_Provider cooldown has ended according to the injected clock, THE RAG_Engine SHALL call the Primary_Provider again.
3. IF both providers are in Cooldown, THEN THE RAG_Engine SHALL raise a `ServiceError` with status 429 or 503 and a `Retry-After` value equal to the smallest remaining cooldown, rounded up to whole seconds.
4. IF a provider returns a Non_Transient_Error, THEN THE RAG_Engine SHALL raise the mapped `ServiceError` without a retry, without Failover and without setting a cooldown.
5. WHEN a Non_Transient_Error is raised, THE `ServiceError` SHALL carry a stable error code and a message that contains no API key, no base URL and no prompt text.
6. WHERE the existing `errors.py` mapping lacks a code for a 404 or 422 provider response, THE `errors.py` mapping SHALL add a code for it and SHALL keep every existing code unchanged.
7. WHEN the Primary_Provider returns a 429 that is Quota_Exhaustion, THE RAG_Engine SHALL record a long cooldown and SHALL fail over when the Fallback_Provider is enabled.
8. THE RAG_Engine SHALL raise at most one `ServiceError` per question.

### Requirement 36: SDK Timeout and Retry Settings

**User Story:** As an operator, I want explicit timeout and retry settings on both clients, so that SDK retries cannot delay failover.

#### Acceptance Criteria

1. WHERE the Fallback_Provider is enabled, THE RAG_Engine SHALL create the Primary_Provider client with `max_retries` equal to 0 and an explicit timeout equal to `llm_timeout_s`.
2. WHILE the Fallback_Provider is disabled, THE RAG_Engine SHALL create the Primary_Provider client with `max_retries` equal to `llm_max_retries` and an explicit timeout equal to `llm_timeout_s`.
3. THE RAG_Engine SHALL create the Fallback_Provider client with `max_retries` equal to 0 and an explicit timeout equal to `llm_timeout_s`.
4. THE RAG_Engine SHALL leave `LLM_FALLBACK_MODEL` without a code default, so that the Fallback_Provider stays disabled until all three Fallback_Settings are set.
5. THE README SHALL state the worst-case latency as twice `llm_timeout_s` when both providers time out.

### Requirement 37: Structured Provider Telemetry

**User Story:** As an operator, I want one sanitized log record for each provider call, so that I can see failover behaviour without reading prompts or keys.

#### Acceptance Criteria

1. WHEN the RAG_Engine finishes or skips a provider call, THE RAG_Engine SHALL emit one log record with the fields provider role, model, latency in milliseconds, fallback reason and outcome.
2. THE RAG_Engine SHALL limit the fallback reason to `rate_limited`, `quota_exhausted`, `unavailable`, `timeout`, `connection`, `cooldown` or `none`.
3. THE RAG_Engine SHALL limit the outcome to `answered`, `failed` or `skipped_cooldown`.
4. THE RAG_Engine SHALL exclude API keys, base URLs, prompt text and commit text from every telemetry record.
5. THE Phase 8 work SHALL add no user interface or response field for telemetry.

### Requirement 38: Fallback Model Validation Tool

**User Story:** As an operator, I want a manual check that my configured fallback model exists and works, so that a wrong model id is found before a rate limit makes it matter.

#### Acceptance Criteria

1. WHEN the Fallback_Settings are all set, THE Validation_Tool SHALL list the models of the configured endpoint.
2. IF the configured `LLM_FALLBACK_MODEL` is not in the listed models, THEN THE Validation_Tool SHALL print the listed model ids only and SHALL exit with a non-zero code.
3. WHEN the configured model is listed, THE Validation_Tool SHALL send one minimal chat request that uses the same `response_format`, temperature and `max_tokens` request shape as the RAG_Engine.
4. WHEN the smoke response arrives, THE Validation_Tool SHALL check that it parses into the evidence contract schema and passes the Evidence_Verifier on a fixture of at most three commits.
5. IF the Fallback_Settings are incomplete, THEN THE Validation_Tool SHALL print which variable names are missing and SHALL exit with a non-zero code.
6. THE Validation_Tool SHALL print no API key and no base URL query string.
7. THE pytest suite SHALL not import or run the Validation_Tool against a network.
8. THE Validation_Tool SHALL never write to or modify `backend/.env`.
9. WHERE the engine logs a one-time startup warning for an unlisted fallback model, THE RAG_Engine SHALL make no network call during tests.

### Requirement 39: Graceful Degradation

**User Story:** As a user, I want typed questions and text answers to keep working when speech services fail, so that a voice outage does not block me.

#### Acceptance Criteria

1. IF speech-to-text fails, THEN THE frontend SHALL keep the typed input enabled and SHALL submit a typed question through `askTyped`.
2. IF text-to-speech fails after an answer is available, THEN THE frontend SHALL display the answer text.
3. THE frontend tests SHALL cover both degradation cases with mocked `fetch`.

### Requirement 40: Brand Recolour

**User Story:** As a brand owner, I want the logo to use the Soft Blend colours everywhere, so that the product looks consistent.

#### Acceptance Criteria

1. THE Logo component SHALL render the G in `#A18AE2`, the K with a vertical gradient from `#EEEAF7` to `#9478D9`, "Git" in `#F5F5F7` and "Kin" in `#A18AE2`.
2. THE files `favicon.svg`, `apple-touch-icon.svg`, `gitkin-mark.svg`, `gk-monogram.svg` and `gitkin-wordmark.svg` in `frontend/public/` SHALL use the Kin_Palette.
3. THE Phase 8 work SHALL keep the existing Phase 5 G and K path geometry unchanged.
4. THE brand SVG files and the Logo component SHALL contain no `filter`, no drop shadow, no glow and no vertical divider.
5. THE Logo tests SHALL assert that the wordmark contains the G path and the K path, and that "Kin" is lavender.
6. THE final report and `SUBMISSION.md` SHALL state that the geometry was not verified against the approved artwork, because no approved Soft Blend source asset exists in the repository.

### Requirement 41: Build-Tool Attribution

**User Story:** As a maintainer, I want accurate wording about Kiro, so that the UI does not imply Kiro powers the product at runtime.

#### Acceptance Criteria

1. THE frontend SHALL display "Built with Kiro" wherever the Kiro badge appears, including the TopBar.
2. THE README, `SUBMISSION.md` and steering files SHALL use "Built with Kiro" wherever Kiro is described as a build tool.
3. THE frontend tests SHALL update only the assertions whose copy changed.

### Requirement 42: Starter Questions and Compact Repository Summary

**User Story:** As a user who just ingested a repository, I want suggested questions and a short summary, so that I know what to ask and see a clean screen.

#### Acceptance Criteria

1. WHEN an ingest succeeds, THE frontend SHALL display 3 or 4 Starter_Questions as buttons.
2. THE Starter_Questions SHALL be predefined text, optionally templated with the repository name, and SHALL cause no LLM call before the user clicks one.
3. WHEN the user clicks a Starter_Question, THE frontend SHALL submit it through `askTyped`.
4. WHEN an ingest succeeds, THE frontend SHALL show a summary line with the repository name and commit count.
5. THE frontend SHALL show the existing ingestion counters inside a "Details" toggle that sets `aria-expanded` to `true` or `false`.
6. WHILE the "Details" toggle is collapsed, THE frontend SHALL hide the counters from the accessibility tree.
7. THE frontend SHALL keep the existing API contracts, state shape and two-column layout.

### Requirement 43: Layout, Contrast and Motion

**User Story:** As a user, I want controls within reach, readable secondary text and subtle state feedback, so that the interface is easy to use.

#### Acceptance Criteria

1. THE voice card SHALL keep the Stop control and the core playback controls in a sticky control row.
2. THE frontend SHALL render every secondary text colour with a contrast ratio of at least 4.5:1 against `#0D0B14`.
3. THE frontend SHALL drive a status-indicator animation and a mic listening animation from the existing UI state, using CSS only.
4. WHILE the user's system setting is `prefers-reduced-motion: reduce`, THE frontend SHALL disable those animations.
5. THE frontend tests SHALL compute the contrast ratio of each token colour in the stylesheet and SHALL fail when any secondary text token falls below 4.5:1.
6. THE Phase 8 work SHALL add no animation library and no layout rewrite.

### Requirement 44: Live Provider Comparison

**User Story:** As a maintainer, I want measured Groq and Gemini results on the same questions, so that failover quality is known rather than assumed.

#### Acceptance Criteria

1. THE evaluation harness SHALL support forcing the provider to `primary` or `fallback` for a run.
2. THE evaluation harness SHALL run questions q01, q04, q07, q10, q13, q16, q19 and q22 against each provider with the same evidence context.
3. THE evaluation harness SHALL pass every Gemini answer through the same Evidence_Verifier.
4. THE evaluation harness SHALL include one forced-failover run in which a locally injected 429 fails the primary and the real Fallback_Provider answers.
5. THE evaluation harness SHALL respect `--tpm-budget`.
6. THE evaluation report SHALL contain only observed numbers and SHALL state quota constraints and any skipped questions.
7. THE Phase 8 work SHALL leave `questions.json` v2 and `scoring.py` unchanged.

### Requirement 45: Substantial Real Repository Evaluation

**User Story:** As a maintainer, I want a run against a real multi-commit project, so that results are not only from synthetic fixtures.

#### Acceptance Criteria

1. THE evaluation SHALL use a public Python library cloned into the system temporary directory with several hundred commits, and SHALL record the repository URL and commit SHA.
2. THE evaluation SHALL ingest the repository into a temporary persist directory and SHALL not read or write `backend/chroma_data/`.
3. THE evaluation SHALL record ingestion time, chunk count and errors.
4. THE evaluation SHALL ask about 5 history questions within quota and SHALL record each question, whether the answer passed the Evidence_Verifier and whether each cited SHA exists in the cloned repository.
5. IF live quota prevents a question, THEN THE evaluation SHALL record the question as skipped with the reason.

### Requirement 46: Documentation and Environment Variables

**User Story:** As a reader, I want accurate documentation of tests, fallback behaviour and variables, so that I can run and trust the project.

#### Acceptance Criteria

1. THE README SHALL separate Deterministic_Tests, Mocked_Integration_Tests and Live_Evaluations and SHALL state which of them need network access.
2. THE README SHALL describe the fallback, the Cooldown behaviour, the Validation_Tool and the external-service disclosure, and SHALL give test counts that match the last run.
3. THE README SHALL document `TTS_API_KEY` as unused by `config.py` and SHALL recommend its removal.
4. THE Phase 8 work SHALL not delete or edit any variable in `backend/.env` and SHALL not remove a documented variable that is still read by `config.py`.
5. THE `.env.example` file SHALL contain names only.
6. THE `SUBMISSION.md` file SHALL list the Phase 8 results, the unverified logo geometry and the limit that dev servers were not run for manual UI checks.

### Requirement 47: Release Verification

**User Story:** As a maintainer, I want a final verified state and report, so that I can decide whether to release.

#### Acceptance Criteria

1. WHEN Phase 8 changes are complete, THE Phase 8 work SHALL run the full `pytest` suite, `npm test -- --run` and `npm run build` and SHALL record the exact counts.
2. WHEN the checks pass, THE Phase 8 work SHALL commit locally with a descriptive message and SHALL not run `git push`.
3. THE final report SHALL contain these ten sections: implementation summary; files modified; provider failover test matrix with actual outcomes; before and after evaluation; regression counts; build status; manual UI and accessibility verification; remaining defects and risks; git status and commits; and a GO, CONDITIONAL GO or NO-GO verdict.
4. THE final report SHALL state that manual UI verification was limited because dev servers cannot run in the shell, and SHALL use automated DOM, accessibility and contrast checks in its place.
5. THE Phase 8 work SHALL leave `backend/chroma_data/` untouched.

## Phase 9: Critical Inference Reliability & Token Efficiency

### Phase 9 Glossary

- **Native_Gemini_API**: The Google Generative Language REST API at `https://generativelanguage.googleapis.com/v1beta`, using `models` discovery and `models/{model}:generateContent`.
- **Compat_Gemini_API**: The OpenAI-compatible Gemini endpoint configured by `LLM_FALLBACK_BASE_URL`.
- **Gemini_Diagnosis_Tool**: The manual script `backend/tools/diagnose_gemini.py`, never collected by pytest.
- **Native_Adapter**: A provider adapter that implements the engine's `_call_provider(client, model, messages)` interface against the Native_Gemini_API.
- **API_Style**: The optional setting `LLM_FALLBACK_API_STYLE` with values `openai` (default) and `gemini_native`.
- **Token_Profiler**: The manual script that measures the prompt-side and completion-side token breakdown for the eight Phase 8 questions.
- **Token_Approximation**: A deterministic token count using `tiktoken` `o200k_base` when installed, otherwise characters divided by 4, documented as an approximation.
- **Evidence_Budget**: The deterministic limit on retrieved commits and chunks placed in a prompt, chosen by question class.
- **Question_Class**: A deterministic label (`simple` or `multi_commit`) computed without an LLM call from history-question detection, identifier hits and retrieval score spread.
- **Token_Window**: The Groq tokens-per-minute window described by the `x-ratelimit-limit-tokens`, `x-ratelimit-remaining-tokens` and `x-ratelimit-reset-tokens` headers.
- **Quota_Tracker**: The thread-safe estimate of the Token_Window held in `ProviderHealth`.
- **Preflight_Check**: The estimate of prompt plus expected completion tokens compared with the Quota_Tracker before a provider call.
- **Sustained_Session**: A live run of at least 20 questions through the FastAPI application with one persistent `shared_health()` instance and no cooldown resets.
- **Phase8_Baseline**: 308 backend tests and 179 frontend tests in 18 files, with a passing build.

### Requirement 48: Precise Gemini Diagnosis

**User Story:** As a maintainer, I want the Gemini failures traced to a specific cause, so that I know whether a working fallback configuration exists.

#### Acceptance Criteria

1. THE Gemini_Diagnosis_Tool SHALL run five checks in order: Compat_Gemini_API model discovery, minimal Compat_Gemini_API generation, Native_Gemini_API model discovery, minimal Native_Gemini_API generation, and Native_Gemini_API structured output with `responseMimeType` set to `application/json`.
2. THE Gemini_Diagnosis_Tool SHALL send the API key only in the `x-goog-api-key` header for native calls and the `Authorization` header for compatible calls, and SHALL never place the key in a URL, a log line, an exception text or a result file.
3. THE Gemini_Diagnosis_Tool SHALL select generation model ids only from native discovery results whose `supportedGenerationMethods` contain `generateContent`.
4. THE Gemini_Diagnosis_Tool SHALL classify each failure from the HTTP status and the sanitized `error.status` into exactly one of: model unavailable, unsupported endpoint, invalid config, quota exhausted, account or billing restriction, provider overload, parameter incompatibility, network timeout.
5. THE Gemini_Diagnosis_Tool SHALL limit itself to at most 15 provider calls in total and SHALL wait with exponential backoff between repeated attempts.
6. THE Gemini_Diagnosis_Tool SHALL make only free-tier calls and SHALL not change any billing or account setting.
7. WHEN the diagnosis finishes, THE Gemini_Diagnosis_Tool SHALL write the sanitized results to `backend/tests/eval/results/phase9_gemini_diagnosis.md`.
8. THE test suite SHALL not collect or import the Gemini_Diagnosis_Tool as a test module, and SHALL contain mocked tests for the status classifier, key redaction and call-budget enforcement.

### Requirement 49: Native Gemini Adapter or Documented Blocker

**User Story:** As a maintainer, I want either a working Gemini fallback or an honest statement that none exists, so that the product never claims resilience it lacks.

#### Acceptance Criteria

1. WHERE the diagnosis shows the Native_Gemini_API generates a reply and the Compat_Gemini_API does not, THE Native_Adapter SHALL convert the engine messages into `systemInstruction` and `contents` and SHALL return the same JSON text the engine parses.
2. WHERE API_Style is `gemini_native`, THE engine SHALL call the Native_Adapter for the fallback provider.
3. THE engine SHALL treat an unset API_Style as `openai`, so that existing deployments behave unchanged.
4. THE Native_Adapter SHALL send the key only in the `x-goog-api-key` header.
5. THE Native_Adapter SHALL map native HTTP statuses and `error.status` values to the same error kinds that `ProviderHealth.classify` uses for the OpenAI SDK errors.
6. THE engine SHALL pass every Native_Adapter answer through the same Evidence_Verifier as every other answer.
7. IF the diagnosis shows no working Gemini path, THEN THE Phase 9 work SHALL record the blocker, SHALL stop Gemini retries and SHALL leave the fallback disabled unless the owner configures it otherwise.
8. IF the diagnosis shows no working Gemini path, THEN THE README and `SUBMISSION.md` SHALL state that the fallback is unverified and SHALL not claim that it works.
9. THE Phase 9 work SHALL not edit `backend/.env`.

### Requirement 50: Token Profiling Before Prompt Changes

**User Story:** As a maintainer, I want to see where tokens go, so that optimisation targets measured contributors.

#### Acceptance Criteria

1. THE Token_Profiler SHALL build the exact prompts for q01, q04, q07, q10, q13, q16, q19 and q22 deterministically from the fixtures and SHALL count them with the Token_Approximation.
2. THE Token_Profiler SHALL report per question the tokens for the system instruction, the commit metadata, the diff and evidence text, and the duplicate evidence text where chunks overlap or repeat commit text.
3. THE Token_Profiler SHALL report per question the live `usage.prompt_tokens`, `usage.completion_tokens` and, where the provider returns it, `usage.completion_tokens_details.reasoning_tokens`.
4. WHERE `phase8_provider_primary.json` records usage, THE Token_Profiler SHALL reuse that usage and SHALL state that it did so.
5. THE Token_Profiler SHALL report the JSON formatting overhead and every plain-text retry or repair call.
6. THE Token_Profiler SHALL rank the contributors by share of total tokens.
7. THE Token_Profiler SHALL write `backend/tests/eval/results/phase9_token_profile.md` and `phase9_token_profile.json`.
8. THE Token_Profiler SHALL document that offline counts are approximations and that provider `usage` is authoritative for totals.

### Requirement 51: Measured Token Optimisation

**User Story:** As a user, I want answers that cost fewer tokens without losing evidence, so that the product stays inside the Groq quota.

#### Acceptance Criteria

1. THE Phase 9 work SHALL implement only optimisations that the Token_Profiler results support.
2. WHEN two retrieved chunks overlap or one contains text already present in a retrieved commit, THE prompt builder SHALL include the shared text once.
3. THE prompt builder SHALL keep every EVIDENCE_CONTRACT rule semantically present after any wording reduction.
4. THE prompt builder SHALL keep the verbatim diff excerpts and commit messages that the verifier needs to check quotes, SHAs and numbers.
5. THE engine SHALL compute the Question_Class and Evidence_Budget deterministically and SHALL make no additional LLM call to do so.
6. WHERE `LLM_MAX_OUTPUT_TOKENS` is set to a positive integer, THE engine SHALL pass it as the completion limit on every provider call.
7. WHEN `LLM_MAX_OUTPUT_TOKENS` is unset, THE engine SHALL send no completion limit, as before.
8. WHERE `LLM_REASONING_EFFORT` is set to `low`, `medium` or `high`, THE engine SHALL pass `reasoning_effort` on Groq calls only.
9. IF `LLM_REASONING_EFFORT` holds any other value, THEN THE Settings SHALL fail validation with a message that names the variable and no secret.
10. THE Phase 9 work SHALL change the default of `LLM_REASONING_EFFORT` or `LLM_MAX_OUTPUT_TOKENS` only when the before and after measurement shows no loss in citation precision, citation recall, fact recall or refusal accuracy.
11. THE Phase 9 work SHALL target a 35 to 50 percent reduction in prompt tokens on simple questions and SHALL report the actual figure, including a smaller one.
12. THE Phase 9 work SHALL leave the retrieval architecture, the Documented, Inferred and Unknown distinctions, per-repo isolation, redaction, `questions.json` and `scoring.py` unchanged.

### Requirement 52: Quota-Aware Handling

**User Story:** As a user, I want the app to avoid calls that are known to fail on the token quota, so that I get an answer or a clear retry time.

#### Acceptance Criteria

1. THE engine SHALL read the Groq `x-ratelimit-limit-tokens`, `x-ratelimit-remaining-tokens` and `x-ratelimit-reset-tokens` headers from successful responses, using the SDK raw-response interface.
2. THE Quota_Tracker SHALL store the latest remaining tokens and reset time per provider under the `ProviderHealth` lock.
3. WHEN the Quota_Tracker holds a window that has not reset, THE Preflight_Check SHALL compare the Token_Approximation of the prompt plus the expected completion with the remaining tokens.
4. IF the estimate exceeds the remaining tokens and the reset is at most 10 seconds away, THEN THE engine SHALL wait until the reset, bounded at 10 seconds, and SHALL then call the provider.
5. IF the estimate exceeds the remaining tokens and the reset is more than 10 seconds away, THEN THE engine SHALL route to the fallback when it is ready, and otherwise SHALL return a 429 with `Retry-After` set to the remaining reset time.
6. WHEN a provider returns a 429 with a reset hint of 0, THE ProviderHealth SHALL record a cooldown of 1 second with kind `rate_limited`.
7. WHEN both providers fail and the last recorded failure kind of either is `rate_limited` or `quota_exhausted`, THE engine SHALL return status 429 with `Retry-After`.
8. WHEN both providers fail and no recorded failure is a rate limit, THE engine SHALL return status 503 with `Retry-After`.
9. IF both providers are unavailable, THEN THE engine SHALL return a recoverable error and SHALL not produce a fabricated answer.
10. WHERE a header is missing or unparseable, THE Quota_Tracker SHALL leave its previous state unchanged and THE Preflight_Check SHALL allow the call.
11. THE engine SHALL keep the bounded retry behaviour and the worst-case latency of about 2 x `LLM_TIMEOUT_S`, plus at most one wait of 10 seconds.
12. THE Phase 9 work SHALL measure total latency for a primary failure followed by a fallback answer and SHALL report it.
13. THE Phase 9 work SHALL make no frontend change for this requirement.

### Requirement 53: Before and After Live Measurement

**User Story:** As a maintainer, I want the same questions measured before and after, so that savings and quality are shown with evidence.

#### Acceptance Criteria

1. THE comparison SHALL run q01, q04, q07, q10, q13, q16, q19 and q22 with the Phase 9 engine and compare them with the Phase 8 results.
2. THE comparison SHALL report prompt tokens per question, completion tokens per question and the total reduction.
3. THE comparison SHALL report prompt tokens separately from completion tokens, because prompt tokens are deterministic and completion tokens are stochastic.
4. THE comparison SHALL report citation precision, citation recall, fact recall, refusal accuracy, verified claims, dropped claims, p50 and p95 latency, and provider errors.
5. WHERE quota allows, THE comparison SHALL repeat the run once and SHALL report the spread.
6. WHERE quota allows, THE comparison SHALL ask three representative questions about the `pallets/itsdangerous` repository at `672971d` using a store cached outside `backend/chroma_data/`.
7. THE comparison SHALL record skipped questions with the reason and SHALL report only observed numbers.
8. THE comparison SHALL write results under `backend/tests/eval/results/phase9_*`.

### Requirement 54: Sustained Live Session

**User Story:** As a maintainer, I want a long live run through the real application, so that rate limits and failover are tested under realistic use.

#### Acceptance Criteria

1. THE Sustained_Session SHALL send at least 20 questions through the FastAPI application at `/rag/answer`, with one persistent `shared_health()` instance and no cooldown reset.
2. THE Sustained_Session SHALL include typed simple questions, multi-commit questions and evidence-insufficient questions.
3. THE Sustained_Session SHALL space most questions 10 to 30 seconds apart and SHALL include one burst of 5 consecutive questions.
4. WHERE ffmpeg or an equivalent converter is available, THE Sustained_Session SHALL synthesise question audio with edge-tts, convert it to a format `/audio/stt` accepts and SHALL send at least 3 voice questions.
5. IF no converter is available or the audio is rejected, THEN THE Sustained_Session SHALL document that voice input was limited and SHALL not claim voice coverage.
6. WHERE the diagnosis established a working fallback, THE Sustained_Session SHALL force a primary 429 with local fault injection and SHALL verify that the real fallback returns an answer that passes the Evidence_Verifier.
7. IF no working fallback exists, THEN THE Sustained_Session SHALL report the forced failover as blocked.
8. THE Sustained_Session SHALL plan a token budget before it starts and SHALL stop rather than exhaust the quota.
9. THE Sustained_Session SHALL report success rate, tokens, routing per provider, latency, recovery after errors and every error.
10. THE Sustained_Session SHALL write `backend/tests/eval/results/phase9_sustained_session.md` and `phase9_sustained_session.json`, and SHALL not read or write `backend/chroma_data/`.

### Requirement 55: Documentation and Release Verification

**User Story:** As a maintainer, I want accurate documentation and a verified final state, so that I can decide whether to release on measured evidence.

#### Acceptance Criteria

1. THE README SHALL document `LLM_FALLBACK_API_STYLE`, `LLM_MAX_OUTPUT_TOKENS` and `LLM_REASONING_EFFORT`, the quota-aware behaviour and the measured results, and SHALL state which Phase 9 checks need network access.
2. THE `.env.example` file SHALL list the new variable names without values.
3. THE steering files and `SUBMISSION.md` SHALL record the Phase 9 results, the Gemini outcome and the limits of the live runs.
4. WHEN Phase 9 changes are complete, THE Phase 9 work SHALL run the full `pytest` suite, `npm test -- --run` and `npm run build`, and SHALL record exact counts against the Phase8_Baseline.
5. IF a test that passed in the Phase8_Baseline fails, THEN THE Phase 9 work SHALL investigate it and SHALL fix every regression it reproduces.
6. THE Phase 9 work SHALL make no unrelated frontend change.
7. WHEN the checks pass, THE Phase 9 work SHALL commit locally with a descriptive message and SHALL not run `git push`.
8. THE final report SHALL contain these ten sections: Gemini and Groq causes; native versus OpenAI-compatible results; a working configuration; the token breakdown; the optimisations with code references; before and after metrics; the sustained session; live forced failover; limitations and regression results; and a release recommendation based on measured evidence.
9. THE Phase 9 work SHALL leave `backend/chroma_data/` untouched and SHALL not change any route, response field, header, env var name or `repo_id` logic.

### Requirement 56: Preflight and Fallback-Health Correctness

**User Story:** As a maintainer, I want the quota preflight to estimate the token window correctly and to route only to a healthy fallback, so that answerable questions are not rejected or sent to a failing provider.

The task 58 sustained session showed three defects: a stale token window, routing to a fallback that was failing, and rejection on an approximate estimate. In this requirement, Refilled_Remaining is the estimated token count available at time t, Shortfall_Margin is 15 percent of Refilled_Remaining, and Failure_Streak is the count of consecutive transient failures of one provider since its last success. The Preflight_Check, Provider_Health and Engine are the existing components.

#### Acceptance Criteria

1. WHEN Provider_Health holds a token limit, a remaining count, a reset duration and an update time for a provider, THE Provider_Health SHALL compute Refilled_Remaining as `min(limit, remaining + (limit - remaining) * elapsed / reset_total)` using the injectable clock.
2. IF the token limit of a provider is unknown, THEN THE Provider_Health SHALL return the last observed remaining count as Refilled_Remaining.
3. WHILE the primary provider is not in a 429 cooldown, WHEN the estimated request tokens exceed Refilled_Remaining by no more than the Shortfall_Margin, THE Preflight_Check SHALL decide `call`.
4. IF the primary provider is in a 429 cooldown, THEN THE Preflight_Check SHALL skip the primary provider.
5. WHILE the primary provider is not in a 429 cooldown, IF the estimated request tokens exceed Refilled_Remaining by more than the Shortfall_Margin, THEN THE Preflight_Check SHALL skip or reject the primary provider.
6. WHEN the Preflight_Check decides `call`, THE Engine SHALL call the primary provider and SHALL let a provider 429 set the cooldown.
7. THE Preflight_Check SHALL treat the fallback provider as ready only WHILE the fallback is configured, is not in cooldown and has a Failure_Streak of zero.
8. WHEN a provider has a transient failure, THE Provider_Health SHALL increment the Failure_Streak of that provider and SHALL set its cooldown to the escalated value of 30, 60, 120, 240 and then 600 seconds, capped at 600 seconds.
9. IF a provider sends a Retry-After value longer than the escalated cooldown, THEN THE Provider_Health SHALL use the Retry-After value.
10. WHEN a provider call succeeds, THE Provider_Health SHALL reset the Failure_Streak of that provider to zero.
11. WHEN several threads record failures and successes, THE Provider_Health SHALL keep each provider's Failure_Streak and cooldown equal to the result of that provider's own calls in order.
12. WHILE the primary provider is not in a 429 cooldown and the fallback provider is not ready, WHEN the Preflight_Check would skip the primary provider and the refilled reset time is 20 seconds or less, THE Engine SHALL wait once for that time using a non-blocking sleep and SHALL then call the primary provider.
13. IF the refilled reset time is more than 20 seconds and the fallback provider is not ready, THEN THE Engine SHALL call the primary provider without waiting.
14. WHEN the Preflight_Check decides, THE Engine SHALL log one sanitized telemetry line with the decision (`call`, `wait`, `fallback` or `reject`), the reason and the fallback Failure_Streak, and SHALL omit keys, URLs, prompts and commit text.
15. THE Phase 9 work SHALL keep every existing test passing and SHALL change a task 56 test only where the old behaviour was the defect, with each change documented in the test file.
16. THE Phase 9 work SHALL cover refill math, the margin rule, unhealthy-fallback exclusion, breaker escalation with its cap and reset, the bounded wait and a mocked replay of the task 58 failure sequence with deterministic tests that use no network.
17. FOR ALL elapsed times t1 less than or equal to t2, THE Provider_Health SHALL return a Refilled_Remaining at t2 greater than or equal to the value at t1, and no greater than the limit.
18. WHEN the mocked task 58 failure sequence is replayed against the corrected Preflight_Check, THE Engine SHALL call the primary provider and SHALL return an answer for the questions that failed through the stale window, the unhealthy fallback or the approximate rejection.
19. WHEN the sustained session is re-run after the fix, THE session SHALL record results in `phase9_sustained_session_after.md` and `.json`, SHALL keep the earlier result files and SHALL compare success rate, errors by cause, routing, tokens, latency, burst behaviour and recovery.
20. IF a daily-limit 429 occurs during the re-run, THEN THE session SHALL stop and SHALL report the partial results.
21. WHERE quota allows, THE session SHALL also run once with the fallback disabled in a process-local settings copy, and IF quota does not allow, THEN THE session SHALL record that this run was skipped and why.

### Requirement 57: Rate-Limit Hints Override Breaker Escalation

**User Story:** As a maintainer, I want a provider's explicit rate-limit reset hint to set the cooldown, so that a healthy primary provider is not refused because of breaker escalation.

The task 61 re-run showed a 429 with an injected Retry-After of 1 s on the second consecutive primary failure becoming a 60 s primary cooldown. With the fallback failing at the same time (streak 4, 240 s), 4 answerable questions were refused locally in about 0.55 s while Groq was healthy. A provider-sent reset hint on a rate limit is authoritative. In this requirement, Reset_Hint is a `Retry-After` or `x-ratelimit-reset-*` value sent by a provider, and Provider_Health is the existing component in `backend/rag/provider_health.py`.

#### Acceptance Criteria

1. WHEN a provider failure is a rate limit (429 `rate_limited`) with a Reset_Hint, THE Provider_Health SHALL set the cooldown equal to the Reset_Hint within the existing short-throttle and quota caps, SHALL apply no Failure_Streak escalation to that cooldown, and SHALL still record the Failure_Streak for telemetry.
2. WHEN a provider failure is `unavailable` (503), `timeout` or `connection`, or is a 429 without a usable Reset_Hint, THE Provider_Health SHALL apply the Failure_Streak escalation.
3. THE Provider_Health SHALL keep the quota-exhausted classification and caps unchanged.
4. THE Phase 9 work SHALL keep every existing test passing and SHALL change a task 60 test only where that test encoded escalation over an explicit 429 Reset_Hint, with each change and its reason documented in the test file.
5. THE Phase 9 work SHALL cover the following with deterministic tests that use no network: a 429 with Retry-After 1 on a streak of 2 or more gives a 1 s cooldown; a 503 streak still escalates; and a mocked replay of the task 61 sequence (an injected 429 with a 1 s hint, then the next question after 2 s) calls Groq and returns an answer while the fallback is in a long cooldown.
6. FOR ALL rate-limited failures with Reset_Hint h and any Failure_Streak, THE Provider_Health SHALL set a cooldown equal to clamp(h) (a hypothesis property test).
7. WHEN the Groq-only sustained session runs, THE session SHALL use `run_sustained_session.py` with `--no-fallback`, seed 20240601 and the same 21-question plan, with one persistent `shared_health()` and no resets, SHALL keep the injected 429 on the 2 forced-failover questions, SHALL expect a clean 429 with Retry-After on each of them and recovery on the next question, and SHALL tag the run `phase9_sustained_session_nofallback`.
8. IF a daily-limit 429 (TPD) occurs during the Groq-only session, THEN THE session SHALL stop immediately and report the partial results, and THE session SHALL not intentionally exhaust the quota.
9. IF the remaining token budget is uncertain, THEN THE session SHALL apply the existing budget stop of the runner.
10. WHEN the Groq-only session finishes, THE session SHALL append to `results/phase9_sustained_compare.md` a comparison of the three sessions (before the fix, after task 60, and Groq-only after task 62) covering success rate, errors by cause, routing, tokens, latency, burst behaviour and recovery.

### Requirement 58: Rate-Limit Hint Selection and Classification

**User Story:** As a maintainer, I want the cooldown for a 429 to come from the limit that was actually hit, so that a short throttle does not block a healthy provider for many minutes.

The task 63 live run (`results/phase9_sustained_session_nofallback.md`) received a tokens-per-minute 429 ("Limit 8000, Used 3481, Requested 6144, retry in 12.2s") with no daily-limit text. `extract_hint()` in `backend/rag/provider_health.py` returned the largest of `retry-after`, `x-ratelimit-reset-requests` and `x-ratelimit-reset-tokens`, and `classify()` labelled the 429 `quota_exhausted` because that hint exceeded 120 s. The result was a 1,296 s cooldown for a 12 s throttle. In this requirement, Short_Throttle_Cap is the existing 120 s cap, and Selected_Hint is the value chosen under criterion 1.

#### Acceptance Criteria

1. WHEN a provider returns a 429, THE Provider_Health SHALL choose the Selected_Hint in this order: (a) `retry-after`, when present and parseable; (b) otherwise the reset header of the exhausted dimension, which is the tokens dimension when `x-ratelimit-remaining-tokens` is 0, is below the request's need, or the error message names tokens, and the requests dimension when `x-ratelimit-remaining-requests` is 0 or the message names requests; (c) otherwise a "try again in Xs" duration parsed from the error message; (d) otherwise the smallest available reset header.
2. THE Provider_Health SHALL NOT take the maximum across unrelated rate-limit buckets when choosing the Selected_Hint.
3. THE Provider_Health SHALL classify a 429 as `quota_exhausted` only WHEN the error message names a daily limit (TPD, RPD, "per day" or daily) or the Selected_Hint exceeds the Short_Throttle_Cap, and SHALL otherwise classify it as `rate_limited`.
4. WHEN `extract_hint` is used for a non-429 failure, THE Provider_Health SHALL keep the existing Retry-After behaviour, and THE Phase 9 work SHALL keep every existing test passing and SHALL change a test only where it encoded the maximum across buckets, with each change and its reason documented in the test file.
5. THE Phase 9 work SHALL cover the following with deterministic tests that use no network: a replay of the q20 headers and message (a tokens-per-minute 429 with a `retry-after` of about 12 to 13 s and a long `x-ratelimit-reset-requests`) classifies as `rate_limited` with a cooldown of about 12 to 13 s; a TPD message gives `quota_exhausted`; a case with only a long `x-ratelimit-reset-requests` and `x-ratelimit-remaining-requests` 0 gives the quota classification or the long hint, as designed; and message parsing of "try again in 12.2s" and "try again in 1m30.5s".
6. FOR ALL 429 responses with a parseable `retry-after` r, THE Provider_Health SHALL choose a Selected_Hint no larger than r (a hypothesis property test).
7. WHEN the sustained-session runner evaluates a 429, THE runner SHALL stop only WHEN the error message names a daily limit, and SHALL treat a tokens-per-minute 429 as a recoverable throttle, with an offline test covering both cases.
8. THE Phase 9 work SHALL investigate offline, using only the existing recorded data and no new live call, why Groq's "Requested 6144" exceeds the engine's estimate of about 3.4K prompt tokens plus 1,200 expected completion tokens, and SHALL document the finding.
9. IF the recorded data supports the finding that Groq reserves the model's default maximum completion when `max_completion_tokens` is unset, THEN THE Phase 9 work SHALL recommend setting `LLM_MAX_OUTPUT_TOKENS` so the TPM reservation matches real usage, and SHALL change no default without that evidence.

## Phase 10: Final Release Checkpoint (feature freeze)

### Requirement 59: Release Configuration, Final Live Check and Repository Verification

**User Story:** As a maintainer, I want a safe release configuration, one last live reliability check and a verified repository, so that the project can be submitted and pushed with accurate claims.

This phase is a feature freeze. It adds no feature and no UI polish. Code changes are allowed only for a reproducible release-blocking defect. In this requirement, Release_Config is `backend/.env`, Release_Check is the live run through the app pipeline, and Injected_Failure is a fault the check creates on purpose, as opposed to a genuine provider failure. The Phase 9 commit is `6a5667e`, with 453 backend tests, 179 frontend tests in 18 files and a passing build.

#### Acceptance Criteria

1. WHEN the Release_Config is prepared, THE Release_Tool SHALL rename the `OPENAI_API_KEY` key to `GROQ_API_KEY` in `backend/.env` and keep the value byte-identical.
2. WHEN the Release_Config is prepared, THE Release_Tool SHALL remove the `TTS_API_KEY` line from `backend/.env`.
3. WHEN the Release_Config is prepared, THE Release_Tool SHALL comment out the three `LLM_FALLBACK_*` lines in `backend/.env` and SHALL create no backup file.
4. THE Release_Config SHALL leave `LLM_REASONING_EFFORT` and `LLM_MAX_OUTPUT_TOKENS` unset.
5. THE Release_Tool SHALL edit `backend/.env` with a script that never prints file contents or values.
6. WHEN the Release_Config edit finishes, THE Release_Tool SHALL verify through `config.Settings()` that `groq_api_key` is set (reported as a boolean only), `fallback_enabled` is False, the reasoning and output settings are None, and the model is `openai/gpt-oss-120b`.
7. THE Release_Tool SHALL leave `backend/chroma_data/` unchanged, and SHALL NOT stop or restart the user's running dev servers.
8. WHEN the Release_Check starts, THE Release_Check SHALL read the Groq quota first, using one minimal call that reads the `x-ratelimit-*` headers or the recorded usage.
9. THE Release_Check SHALL run 8 to 10 questions through the FastAPI `TestClient` on `main.app`, with a temporary Chroma store, a persistent `shared_health()` with no resets and Groq only, covering basic questions, history questions, evidence-insufficient questions and at least 1 voice question through `/audio/stt`.
10. THE Release_Check SHALL verify that consecutive questions work in one app instance; that an Injected_Failure TPM-style 429 (`retry-after` of about 12 s, a long `x-ratelimit-reset-requests` and a tokens-per-minute message) gives a cooldown equal to the `retry-after` and not a quota cooldown; that the next eligible request after the Retry-After recovers; that no fabricated answer or unsupported citation reaches the user, using the verifier's dropped-claims accounting and a SHA-in-repository check; and that earlier turns survive a recoverable error, using the existing frontend error-handling tests without changing the frontend, with the covering tests named in the report.
11. THE Release_Check SHALL report Injected_Failures separately from genuine provider failures.
12. IF a daily-limit 429 occurs, THEN THE Release_Check SHALL stop without repeated retries, and THE Release_Check SHALL use about 30K tokens or fewer.
13. WHEN the Release_Check finishes, THE Release_Check SHALL write its results to `backend/tests/eval/results/release_check.md` and `release_check.json`, recording only observed numbers.
14. WHEN repository verification runs, THE Release_Tool SHALL re-run the full backend pytest suite, `npm test` and `npm run build`, and SHALL confirm 453 backend tests, 179 frontend tests and a successful build.
15. WHEN repository verification runs, THE Release_Tool SHALL check `git status` and the completion state in `tasks.md` and `tasks.meta.json`.
16. WHEN repository verification runs, THE Release_Tool SHALL confirm the MIT `LICENSE`, the tracked `.kiro` artifacts, the README install instructions and `SUBMISSION.md`.
17. WHEN repository verification runs, THE Release_Tool SHALL confirm that `.env`, `chroma_data`, `node_modules` and `dist` are excluded from git.
18. THE documentation SHALL describe the Gemini fallback as experimental and not verified live, and SHALL make no claim of universal accuracy, unlimited capacity or successful live failover.
19. THE Release_Tool SHALL update `README.md` and `SUBMISSION.md` only for the release-check results and the final configuration notes.
20. WHEN verification passes, THE Release_Tool SHALL create one local git commit and SHALL NOT push.
21. WHEN the commit exists, THE Release_Tool SHALL print the exact push commands for a repository with no remote and the branch `main`.


## Phase 11: Multi-Provider Free Inference Reliability

This phase keeps GitKin free and reliable for repeated demo and judging sessions. It adds no unrelated feature and does not redesign the frontend. In this phase, Provider_Chain is the ordered list of providers that the Engine tries one at a time, Provider_Id is the short name of one entry (for example `groq_120b`), and Provider_Definition is a built-in record of the model, base URL, credential variable and supported parameters for one Provider_Id. Request_Deadline is the total time one question may spend across all attempts, Chain_Mode is the behaviour when `LLM_PROVIDERS` is set, and Legacy_Mode is the behaviour when it is unset. Validation_Tool is `backend/tools/validate_providers.py`, Answer_Cache is the optional verified-answer cache, and Injected_Failure is a fault created on purpose, as opposed to a genuine provider failure. The Phase 10 release commit is `fae6234`, with 455 backend tests, 179 frontend tests in 18 files and a passing build. Credentials live only in the git-ignored `backend/.env` and are never printed or logged.

### Requirement 60: Provider Candidates and Validation Before Integration

**User Story:** As a maintainer, I want every free provider proven with live verified answers before it enters the chain, so that no provider is trusted on a catalog listing alone.

The candidates are: Groq `openai/gpt-oss-120b` at `https://api.groq.com/openai/v1` (primary); Groq `openai/gpt-oss-20b` on the same key with its own per-model limits; Cloudflare Workers AI `@cf/openai/gpt-oss-120b` at `https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1`; SambaNova `gpt-oss-120b` at `https://api.sambanova.ai/v1`; and OpenRouter `openai/gpt-oss-120b:free` at `https://openrouter.ai/api/v1`. Other Groq reasoning models are candidates only when live validation and account quota justify them. Gemini stays disabled unless it produces verified live answers.

#### Acceptance Criteria

1. THE Validation_Tool SHALL exist at `backend/tools/validate_providers.py` and SHALL NOT be collected by pytest.
2. WHEN a candidate is validated, THE Validation_Tool SHALL check account eligibility and the free quota through rate-limit headers or account endpoints, including OpenRouter `GET /api/v1/key` for limits and `is_free_tier`, and the Cloudflare neuron allowance where visible.
3. WHEN a candidate is validated, THE Validation_Tool SHALL make one minimal live generation call and one structured JSON generation call.
4. WHEN a candidate passes the minimal and JSON calls, THE Validation_Tool SHALL run 2 to 3 representative GitKin questions through the actual evidence contract and the deterministic verifier.
5. WHEN a candidate is validated, THE Validation_Tool SHALL record latency, prompt and completion tokens, schema validity and citation quality for each call.
6. IF the OpenRouter model `openai/gpt-oss-120b:free` is unavailable, THEN THE Validation_Tool SHALL select a zero-price replacement that supports JSON output, verified through the `/models` pricing fields where `prompt` and `completion` are both "0".
7. THE Validation_Tool SHALL treat a catalog listing as insufficient proof of availability.
8. IF a candidate returns no valid live answer within its call budget, THEN THE Validation_Tool SHALL mark the candidate rejected and SHALL NOT re-test it in the same run.
9. THE Validation_Tool SHALL enforce a bounded total call budget per candidate and per run.
10. THE Validation_Tool SHALL use no billing, no paid credits, no second account and no key rotation to get around limits.
11. WHEN validation finishes, THE Validation_Tool SHALL write sanitized results to `backend/tests/eval/results/phase11_provider_validation.md` and `phase11_provider_validation.json`, with no keys, account identifiers, full URLs containing account identifiers, prompts or commit text.
12. THE final Provider_Chain SHALL prefer GPT-OSS-120B on independent providers and SHALL contain only candidates with valid live answers.

### Requirement 61: Ordered Provider Chain

**User Story:** As a judge using GitKin repeatedly, I want the app to move to another free provider when one is rate-limited, so that questions keep being answered.

#### Acceptance Criteria

1. WHERE `LLM_PROVIDERS` is set to a comma-separated list of Provider_Ids, THE Engine SHALL try those providers in the listed order, using built-in Provider_Definitions and credentials from the environment.
2. WHEN `LLM_PROVIDERS` is unset, THE Engine SHALL behave as in Legacy_Mode, using `GROQ_API_KEY` as primary and the optional `LLM_FALLBACK_*` settings as fallback.
3. THE Provider_Definition SHALL hold, for each provider, the Provider_Id, model, base URL, credential variable name, timeout, supported generation parameters (JSON response format, reasoning effort, maximum output tokens) and validation status.
4. THE ProviderHealth SHALL key cooldown, circuit breaker and token-window state by Provider_Id, and SHALL keep "primary" and "fallback" as aliases for the Legacy_Mode providers.
5. THE ProviderHealth SHALL scope Groq rate-limit state per model, so that `groq_120b` and `groq_20b` hold separate windows and cooldowns on the same account.
6. WHEN selecting the next provider, THE Engine SHALL skip providers that are unconfigured, in cooldown, quota-exhausted or marked rejected.
7. THE Engine SHALL call providers sequentially and SHALL NOT call two providers for one question at the same time.
8. THE Engine SHALL make at most `LLM_MAX_PROVIDER_ATTEMPTS` attempts for one question, with a default equal to the number of configured providers.
9. THE Engine SHALL cap the total time for one question at `LLM_REQUEST_DEADLINE_S`, with a default of 45 seconds.
10. WHEN an attempt starts, THE Engine SHALL set its timeout to the smaller of the provider timeout and the remaining Request_Deadline.
11. IF the remaining Request_Deadline is below 1 second, THEN THE Engine SHALL stop attempting providers and return the accurate error.
12. WHILE in Chain_Mode, THE Engine SHALL create each provider client with SDK `max_retries=0` and SHALL NOT retry an exhausted provider within the same question.
13. IF every provider is unavailable, THEN THE Engine SHALL return one 429 or 503 with the soonest Retry-After across providers, and SHALL NOT fabricate an answer.
14. WHEN a provider attempt finishes, THE Engine SHALL log one `llm_call` line with the Provider_Id, model, latency in milliseconds, reason and outcome, and SHALL log no key, URL, prompt or commit text.
15. IF a Provider_Definition names a model that is not free, THEN THE Config_Loader SHALL reject the provider at config load.
16. THE Config_Loader SHALL accept an OpenRouter model only when its name ends in `:free` or when a recorded zero-price check from the Validation_Tool names it.
17. IF `LLM_PROVIDERS` names an unknown Provider_Id or a provider without a credential, THEN THE Config_Loader SHALL skip that provider, log a warning that names the Provider_Id only, and keep the remaining providers.
18. THE existing backend tests SHALL pass with no change, or with minimal changes that the task records.

### Requirement 62: Evidence Integrity Across Providers

**User Story:** As a user, I want every provider held to the same evidence rules, so that switching provider never weakens an answer.

Design decision: when a provider returns structured output that cannot be parsed or fails the schema after the existing plain-text retry, the Engine treats it as that provider's failure and moves to the next healthy provider within the Request_Deadline. A verifier that drops unsupported claims is not a provider failure, so an honest refusal after dropped claims is final and does not trigger failover.

#### Acceptance Criteria

1. THE Engine SHALL use the same retrieval, prompt, evidence contract, verifier, Documented/Inferred/Unknown distinctions, injection handling and credential redaction for every provider.
2. THE Engine SHALL NOT weaken the prompt, the verifier or the acceptance threshold for any provider or model.
3. IF a provider returns output that is not valid structured output, THEN THE Engine SHALL record that provider as failed with reason `invalid_output` and try the next eligible provider within the Request_Deadline.
4. WHEN a provider records `invalid_output`, THE ProviderHealth SHALL apply a short cooldown to that provider that grows with repeated consecutive invalid outputs.
5. IF every eligible provider returns invalid output or the Request_Deadline ends, THEN THE Engine SHALL return a refusal and SHALL NOT show any unverified claim.
6. WHEN the verifier drops every claim from a valid structured answer, THE Engine SHALL return the refusal and SHALL NOT call another provider.
7. THE Engine SHALL show a claim only when its SHA, quote and numbers pass the verifier, regardless of which provider produced it.
8. WHEN an answer is returned, THE Engine SHALL keep the response fields and headers unchanged and SHALL NOT add a provider field to the response or UI.

### Requirement 63: Optional Verified-Answer Cache (Lower Priority)

**User Story:** As a judge repeating a question, I want an instant verified answer without spending free quota, so that sessions stay within provider limits.

This requirement is lower priority and is implemented after the chain. The task may close with a documented deferral if the cache is judged risky.

#### Acceptance Criteria

1. WHERE the Answer_Cache is enabled, THE Engine SHALL look up a stored answer before calling any provider.
2. THE Answer_Cache SHALL be bounded by a maximum entry count and a time-to-live, and SHALL evict the least recently used entry first.
3. THE Answer_Cache SHALL build its key from the `repo_id`, the indexed repository revision, the normalized question, a hash of the selected retrieval SHAs and a contract version hash covering `EVIDENCE_CONTRACT` and the verifier version.
4. THE Answer_Cache SHALL be scoped by `repo_id` and SHALL NOT return an entry stored for another repository.
5. THE Answer_Cache SHALL store only responses with status answered or partial whose claims all passed the verifier.
6. THE Answer_Cache SHALL NOT store refusals, provider errors, rate-limit errors or unverified answers.
7. WHEN a repository is re-ingested, THE Answer_Cache SHALL stop returning entries stored under the earlier revision.
8. THE Answer_Cache SHALL store no audio, no user identifier and no session identifier.
9. WHEN a cache hit occurs, THE Engine SHALL log a `cache hit` telemetry line and SHALL count the hit separately in evaluation output.
10. THE Answer_Cache SHALL be disabled by default and SHALL be disabled in evaluation runs unless the run measures the cache.

### Requirement 64: Live Reliability Acceptance

**User Story:** As a maintainer, I want live proof of failover and sustained success, so that reliability claims rest on observed numbers.

#### Acceptance Criteria

1. THE final Provider_Chain SHALL have at least 2, and preferably 3, independent providers that produced live verified answers during validation.
2. WHEN the acceptance runs, THE test harness SHALL cover primary success, a real secondary answer after an injected primary 429, failover to a third provider after injected failures on the first two, cooldown and recovery, injected invalid structured output, injected all-providers-unavailable and repository isolation across providers.
3. WHEN the acceptance runs the voice path, THE test harness SHALL send audio produced by edge-tts and converted by ffmpeg through `/audio/stt`, check the answer, and call `POST /tts/stream` and check that audio bytes are returned.
4. THE test harness SHALL run one sustained session of at least 20 consecutive questions in a single app instance with no artificial pacing.
5. THE test harness SHALL run three further sessions of about 6 to 8 questions each, each on a fresh app instance, to approximate separate judges.
6. THE question sets SHALL include simple fact questions, multi-commit questions and evidence-insufficient questions.
7. THE test harness SHALL report Injected_Failures separately from genuine provider failures.
8. THE test harness SHALL count verified answers and correct refusals as success, and SHALL NOT count an HTTP 200 alone, a mocked response or a cache hit as success.
9. THE test harness SHALL report the success rate, p50 and p95 latency, number of failovers by provider and any genuine failure, as observed numbers only.
10. IF a daily-limit 429 occurs on a provider, THEN THE test harness SHALL stop using that provider for the run without repeated retries.
11. THE test harness SHALL write results to `backend/tests/eval/results/phase11_acceptance.md` and `phase11_acceptance.json`.

### Requirement 65: Preserve the Release, Documentation and Local Commit

**User Story:** As a maintainer, I want the release preserved and the docs accurate, so that the project can be submitted with honest claims.

#### Acceptance Criteria

1. THE phase SHALL leave the frontend, `backend/chroma_data/`, the API routes, response fields, headers, the verifier and the frozen evaluation artifacts (`scoring.py` and `questions.json`) unchanged.
2. WHEN the phase completes, THE Release_Tool SHALL run the full backend pytest suite, `npm test` and `npm run build`, and SHALL report the counts as observed.
3. THE `README.md` and `.env.example` SHALL describe free-provider setup steps, including the variable names for Cloudflare, SambaNova and OpenRouter, with no values.
4. THE `README.md` SHALL disclose that Cloudflare, SambaNova and OpenRouter, when configured, receive the same system prompt, question text and retrieved commit or diff excerpts as Groq, and never receive audio.
5. THE `README.md` SHALL state that each free provider has its own limits, that free availability can change, and that live results are single samples from one machine and day.
6. THE phase SHALL add no paid dependency.
7. THE phase SHALL commit no secret and SHALL leave `backend/.env` untracked.
8. WHEN verification passes, THE Release_Tool SHALL create one local git commit and SHALL NOT push.


---

## Phase 12: P0 Browser Audio Playback Fix (SourceBuffer race)

This phase fixes a release-blocking defect found in real localhost browser testing. Chrome throws "Failed to execute 'appendBuffer' on 'SourceBuffer': This SourceBuffer is still processing an 'appendBuffer' or 'remove' operation." The scope is frontend audio playback only. The phase makes no change to inference routing, providers, credentials, retrieval, the verifier, `backend/chroma_data/` or any backend code, and it uses the existing `POST /tts/stream` endpoint read-only. It does not redesign the frontend and makes no live LLM call. In this phase, Audio_Player is `frontend/src/components/AudioPlayer.tsx`, Session is one `play()` call with its own AbortController, MediaSource and object URL on the shared `<audio>` element, Operation_Queue is the per-Session queue that runs one SourceBuffer operation at a time, Stale_Session is a Session that Stop, Replay, a new question or unmount has superseded, Blob_Fallback is playback of the complete audio from a `blob:` URL in the same `<audio>` element, Voice_Chat_Hook is `frontend/src/hooks/useVoiceChat.ts`, and release tooling is the test and build commands plus git that the maintainer runs for this phase.

### Requirement 66: Serialized, Session-Safe MediaSource Playback

**User Story:** As a user, I want Kin's voice to play reliably through Stop, Replay and consecutive answers, so that the signature voice feature works in the browser.

#### Acceptance Criteria

1. THE Audio_Player SHALL route every SourceBuffer `appendBuffer`, `remove` and `endOfStream` call of a Session through one Operation_Queue that runs one operation at a time, and SHALL call `appendBuffer` only while `sourceBuffer.updating` is false.
2. THE Operation_Queue SHALL append audio chunks in the order the stream delivered them.
3. WHEN a queued operation starts, THE Operation_Queue SHALL complete the operation on `updateend`, fail it on `error`, stop processing on `abort`, and remove every listener it added once the operation settles.
4. WHEN the stream has ended, the Operation_Queue is empty, `updating` is false and `MediaSource.readyState` is `open`, THE Audio_Player SHALL call `endOfStream()` once.
5. WHEN a Session becomes a Stale_Session, THE Audio_Player SHALL perform no operation on that Session's SourceBuffer, MediaSource or the audio element, SHALL remove that Session's event listeners and SHALL cancel that Session's stream reader.
6. WHEN a Session ends or is stopped, THE Audio_Player SHALL revoke that Session's object URL exactly once, detach its listeners and reset the audio element without throwing.
7. THE Audio_Player SHALL synchronize SourceBuffer operations through events and promises only, with no arbitrary delay and no polling loop.
8. IF MediaSource or `audio/mpeg` is unsupported, `addSourceBuffer` throws, or a SourceBuffer error occurs mid-stream, THEN THE Audio_Player SHALL play the complete audio through Blob_Fallback, either from the remaining buffered stream or from one re-fetch of the existing `POST /tts/stream` with the same text, SHALL revoke the `blob:` URL after playback, and SHALL NOT call `/rag/answer` again.
9. IF audio playback fails after Blob_Fallback, THEN THE Voice_Chat_Hook SHALL keep the verified answer text, citations and previous turns, SHALL keep typed input, the microphone and Replay usable, SHALL show one audio-specific notice without raw browser exception text, and SHALL NOT regenerate the answer from the LLM.
10. THE Voice_Chat_Hook SHALL keep its existing `notice` and `audioState` behaviour consistent with the audio-failure handling in criterion 9.

### Requirement 67: Regression Tests and Verification

**User Story:** As a maintainer, I want a reproduction and regression tests for the playback race, so that the fix is proven and cannot return unnoticed.

#### Acceptance Criteria

1. THE test suite SHALL provide an asynchronous MockMediaSource and MockSourceBuffer in which `appendBuffer` sets `updating` to true and completes on a later macrotask with an `updateend` event, throws the Chrome-equivalent `InvalidStateError` when `appendBuffer` is called while `updating` is true, supports `error` and `abort` events, models `readyState` transitions and validates `endOfStream`.
2. THE test suite SHALL cover multiple chunks arriving before `updateend`, appends in order, the stream ending while updating, Stop during an active update, Replay after an interrupted playback, consecutive answers with playback, ignored stale events from a previous Session, Blob_Fallback for unsupported MediaSource, Blob_Fallback after a mid-stream SourceBuffer error, preserved answer text with the audio notice on failure, and a reproduction of the original error against the pre-fix behaviour.
3. WHEN the phase completes, THE release tooling SHALL run the full frontend `npm test`, `npm run build` and the full backend `pytest` with no backend change, and SHALL report the counts as observed against the baselines of 179 frontend tests in 18 files and 565 backend tests.
4. WHERE Playwright or Chromium can be used locally without heavy setup, THE release tooling SHALL run a real Chromium test with a static fixture MP3 or the existing `POST /tts/stream`, and SHALL verify the `ended` event, `currentTime` greater than 0 and no console errors for consecutive plays, Stop mid-play and Replay.
5. IF browser automation is not feasible, THEN THE release tooling SHALL state that clearly and SHALL NOT claim browser verification. WHERE the README limitations are inaccurate after the fix, THE release tooling SHALL update them.
6. WHEN verification passes, THE release tooling SHALL create one local git commit, SHALL NOT push, and SHALL leave `backend/.env` untracked.


## Phase 13: Final UI/UX Product Polish (surgical, frontend only)

This phase polishes the GitKin frontend from the frozen state at commit `c86cc41` (565 backend tests, 220 frontend tests in 22 files, passing build, six passing Chromium audio e2e scenarios). The scope is `frontend/` only. The phase makes no change to the backend, provider routing, RAG, the verifier, the AudioPlayer internals, API contracts, routes, response fields, headers, env var names, `repo_id` logic, `backend/chroma_data/` or credentials. It adds no paid dependency, no architecture rewrite and no live inference. In this phase, Workspace is `frontend/src/App.tsx` and its components, Ingest_Panel is the repository connection panel, Repo_Summary is the compact display of the repository name and commit count, Change_Action is the "Change repository" control, Composer is the persistent typed-question input beneath the conversation panel, Conversation_Panel is the scrolling list of turns, Voice_Card is the card holding the microphone and status indicator, Starter_Cards are the categorized starter question buttons, Screenshot_Harness is the Playwright script that captures screenshots of the real app with every `/api/*` route mocked through `page.route` and with fixture audio, Mocked_Chromium is a Chromium run against the Vite dev server on a free port other than 5173 and 8000 with all `/api/*` routes mocked, and release tooling is the test, build and git commands that the maintainer runs for this phase.

### Requirement 68: Workspace Consistency After Restore

**User Story:** As a user, I want a restored repository to look the same as a freshly ingested one, so that the workspace never contradicts itself after a reload.

#### Acceptance Criteria

1. THE Screenshot_Harness SHALL reproduce each inconsistent restored-repository state, using a test or a Chromium screenshot, before any fix is made. The states to check are an Ingest_Panel that still shows onboarding or "Step 1" for a restored repository, a repository status pill that disagrees with the Repo_Summary, and missing Starter_Cards for a restored repository with no turns.
2. WHEN a repository is connected, whether freshly ingested or restored from `gitkin.activeRepo` and validated against `GET /repos`, THE Workspace SHALL show the Repo_Summary with the repository name and commit count and SHALL show the Change_Action.
3. WHEN the user activates the Change_Action, THE Workspace SHALL reveal the repository path input, SHALL keep every stored repository, collection and turn, and SHALL send no `DELETE` request.
4. WHILE a repository is connected, THE Ingest_Panel SHALL show no onboarding text and no "Step 1" label.
5. THE repository status pill, the Repo_Summary and the Ingest_Panel SHALL derive their content from one repository state value, so that the three never disagree.
6. WHILE no repository is connected and no ingest is running, THE Workspace SHALL show empty-state instructions that ask the user to connect a repository.
7. WHILE an ingest is running, THE Workspace SHALL show empty-state instructions that describe the running ingest.
8. WHILE a repository is connected and the active repository has no turns, THE Workspace SHALL show the Starter_Cards in the empty state.
9. WHILE a repository is connected and the active repository has at least one turn, THE Workspace SHALL show the turns and no onboarding text.

### Requirement 69: Conversation Experience

**User Story:** As a user, I want a persistent composer and a conversation that scrolls on its own, so that I can keep asking questions as the history grows.

#### Acceptance Criteria

1. THE Workspace SHALL render the existing TypedInput as the Composer beneath the Conversation_Panel and SHALL submit through the existing `askTyped` handler.
2. THE Composer SHALL keep every existing aria-label that a test asserts.
3. WHILE the conversation grows, THE Conversation_Panel SHALL scroll independently of the page, and THE Composer, the microphone and the Stop control SHALL stay visible and operable.
4. WHILE the viewport width is below 899px, THE Workspace SHALL keep the existing fixed dock usable, with the Composer, the microphone and the Stop control reachable and not covered by other content.
5. IF moving the TypedInput into the Composer would change state management or the `askTyped` call path, THEN THE Workspace SHALL keep the TypedInput in its current position and SHALL record the reason in the task report.

### Requirement 70: Voice Identity

**User Story:** As a user, I want a prominent microphone whose appearance follows the real voice state, so that I always know what Kin is doing.

#### Acceptance Criteria

1. THE Voice_Card SHALL show the microphone larger than today and centered.
2. THE Voice_Card SHALL style the ready, listening, processing (transcribing and investigating), speaking and error states using the existing `data-status` attribute and existing class names only.
3. THE Voice_Card SHALL animate with `transform` and `opacity` only, with no glow, neon, drop shadow or `filter`.
4. WHILE `prefers-reduced-motion: reduce` applies, THE Voice_Card SHALL show every state without animation.
5. THE Voice_Card SHALL change no state logic in `useVoiceChat.ts`, and SHALL derive no state from timers or from anything other than the existing status value.

### Requirement 71: Categorized Starter Questions

**User Story:** As a user, I want a few neutral starter cards, so that I can begin exploring a repository without writing the first question.

#### Acceptance Criteria

1. THE Starter_Cards SHALL show three categories labelled "Technology Stack", "Project Evolution" and "Architecture and Key Commits".
2. THE Starter_Cards SHALL offer neutral prompts that assume no undocumented event, including "What languages and frameworks does this repository use?", "How has this project changed over time?", "How is the code organized, and what are its main components?" and "Which commits introduced the most significant changes?".
3. THE Starter_Cards SHALL render as buttons inside a group that has an accessible name.
4. WHEN the user clicks a Starter_Card, THE Workspace SHALL submit its prompt through the existing `askTyped` handler.
5. WHEN the Starter_Cards render and before any click, THE Workspace SHALL make no LLM call, no `/rag/answer` call and no `/tts/stream` call.

### Requirement 72: Visual Refinement

**User Story:** As a user, I want a calmer, more readable interface, so that the product feels finished.

#### Acceptance Criteria

1. THE stylesheet SHALL set the secondary text color to a contrast ratio of at least 4.5:1 against its background, and the existing contrast test SHALL pass.
2. THE stylesheet SHALL improve typography, spacing, borders and alignment, changing design tokens in `src/style.css` where a token can carry the change.
3. WHILE a repository is connected, THE Workspace SHALL show less onboarding language than before ingestion.
4. THE Timeline SHALL scroll horizontally with scroll-snap, SHALL show an edge fade without glow, and SHALL scroll with the keyboard.
5. THE CitationBadge list SHALL align badges consistently and SHALL wrap onto further lines instead of overflowing.
6. THE Workspace SHALL use the Logo component assets consistently in the header wordmark, the empty-state mark and the favicon, with the Soft Blend palette unchanged.
7. THE brand elements SHALL have no glow, neon, drop shadow, metallic effect, `filter` or vertical divider.

### Requirement 73: Responsive and Accessible Layout

**User Story:** As a user on any device or input method, I want the interface to work at desktop and phone sizes with a keyboard, so that nobody is blocked.

#### Acceptance Criteria

1. THE Workspace SHALL render without horizontal page overflow or covered controls at about 1440×900 and at about 390×844.
2. THE Workspace SHALL keep keyboard navigation, visible focus indicators, accessible names, the skip link and reduced-motion handling.
3. THE Workspace SHALL keep every aria-label that an existing test asserts.

### Requirement 74: Verification

**User Story:** As a maintainer, I want before and after evidence and a full regression run, so that the polish is shown to work and to break nothing.

#### Acceptance Criteria

1. THE release tooling SHALL run the full `npm test`, `npm run build` and `npm run test:e2e` (six audio scenarios), and the backend `pytest` once with no backend change, and SHALL report counts against the baselines of 220 frontend tests in 22 files and 565 backend tests.
2. THE Screenshot_Harness SHALL run Playwright against the real app served by Vite on a free port other than 5173 and 8000, SHALL mock every `/api/*` route through `page.route` with fixture audio, and SHALL need no backend and no LLM.
3. THE Screenshot_Harness SHALL capture BEFORE screenshots, taken before any UI change, and AFTER screenshots for these states: no repository, ingesting, restored repository with no turns, a conversation with an answer, timeline and citations, the commit drawer open, an audio error notice, and a narrow viewport. It SHALL save them under `frontend/e2e/screenshots/before/` and `frontend/e2e/screenshots/after/`.
4. WHERE the screenshot files are small, THE release tooling SHALL commit them, and OTHERWISE SHALL add them to `.gitignore` and report their paths.
5. THE release tooling SHALL verify in Mocked_Chromium: a typed question producing an answer, Stop, Replay, a citation opening the drawer and Esc closing it, the Change_Action, and a reload that restores state.
6. IF verification finds a regression, THEN THE release tooling SHALL fix the regression before the phase completes.
7. WHEN verification passes, THE release tooling SHALL create one local git commit, SHALL NOT push, and SHALL leave `backend/.env` untracked.


## Phase 14: Premium Product Experience, Repository-Scoped History and Release Polish (final before feature freeze)

This phase changes `frontend/` only, starting from commit `fe85dd1` (565 backend tests, 244 frontend tests in 25 files, passing build, 6 passing Chromium audio e2e scenarios, 30 passing Chromium UI checks). The scope is design tokens, motion, Kin's voice presence, repository-scoped conversation history, a Voice Replies preference, answer actions, onboarding states, accessibility, performance and verification. The phase makes no change to the backend, the provider chain (`groq_120b` to `cf_120b` to `groq_20b`), routing, RAG, the verifier, repository isolation, `AudioPlayer.tsx` internals (the MediaSource queue, the watchdog or the Blob fallback), API contracts, routes, response fields, headers, env var names, `repo_id` logic, `backend/chroma_data/` or credentials. It adds no new LLM, TTS or inference call for history, titles or UI, no paid dependency and no architecture rewrite. In this phase, Design_Tokens are the reusable CSS custom properties for spacing, type scale, surface, border, radius, focus and motion; Motion_System is the set of entrance, reveal and micro-interaction animations and their tokens; Voice_Card keeps its Phase 13 meaning; History_Store is the versioned persistence layer for repository-scoped conversations; Conversation is one saved sequence of turns for one `repo_id`; History_Panel is the discoverable UI that lists, opens, renames and deletes Conversations for the active repository; Voice_Replies_Toggle is the accessible switch controlling automatic speech playback; Evidence_Summary is the short count of unique verified citations shown with an answer; and release tooling keeps its Phase 13 meaning.

### Requirement 75: Design Tokens and Surgical Layout Cleanup

**User Story:** As a user, I want a calmer and more compact layout with consistent visual tokens, so that the product feels deliberate and finished.

#### Acceptance Criteria

1. THE stylesheet SHALL define Design_Tokens for spacing, type scale, surface, border, radius and focus, and SHALL apply them in place of the equivalent literal values they replace.
2. THE transcript scroll region, the workspace sidebar, the History_Panel and the Timeline SHALL show a thin, muted, themed scrollbar using `scrollbar-width`, `scrollbar-color` and the `::-webkit-scrollbar` family of selectors.
3. THE Workspace SHALL reduce desktop sidebar overflow relative to the Phase 13 layout.
4. WHEN the repository Details section expands, THE Workspace SHALL keep the voice controls visible.
5. WHILE a repository is connected, THE Workspace SHALL show no "02" badge on the voice card.
6. THE StatusIndicator SHALL show no idle microphone icon, and SHALL keep its listening, processing, speaking and error indicators.
7. THE empty state SHALL fit within a 1440x900 viewport and within a 1280x720 viewport with no page scroll.
8. THE Workspace SHALL label the voice card "Voice companion" in place of "Ask out loud".
9. THE Workspace SHALL show no horizontal overflow and no clipped content at the viewports in Requirement 82.1.
10. THE Workspace SHALL keep the Composer and the independent scrolling of the Conversation_Panel established in Phase 13.

### Requirement 76: Motion System

**User Story:** As a user, I want purposeful, restrained motion, so that the interface feels alive without being distracting.

#### Acceptance Criteria

1. THE Motion_System SHALL define tokens for a fast duration between 100ms and 150ms, a standard duration between 180ms and 250ms, an entrance duration between 250ms and 400ms, and a workspace duration between 350ms and 500ms, each with a named easing.
2. WHEN the Workspace mounts for the first time, THE Motion_System SHALL run one staggered fade-and-rise entrance across the header, the headline, the repository card, the Voice_Card and the Conversation_Panel, and SHALL NOT repeat this entrance on a rerender of the same mount.
3. WHEN a new turn is appended to the active Conversation, THE Motion_System SHALL run a one-time reveal for that turn, and SHALL NOT run this reveal for a turn restored from History_Store or sessionStorage.
4. THE Motion_System SHALL NOT hide again any content that has already been revealed.
5. WHILE the Conversation_Panel, the Timeline or the History_Panel has overflow content, THE Motion_System SHALL show a scroll-linked edge fade.
6. THE Motion_System SHALL animate the starter-card hover and focus state, the button press state, the citation reveal, the Details expand and collapse, the History_Panel open and close, a conversation selection, toggle changes, the copy confirmation and the drawer enter and exit.
7. THE Motion_System SHALL animate only `transform` and `opacity` properties, and SHALL implement no scroll hijacking, no parallax effect and no artificial delay.
8. WHILE `prefers-reduced-motion: reduce` applies, THE Motion_System SHALL disable every animation it defines.
9. THE Motion_System SHALL run no continuous animation inside a hidden or unmounted component.

### Requirement 77: Kin's Voice Presence

**User Story:** As a user, I want the voice indicator to clearly and honestly reflect what Kin is doing, so that I trust the state I see.

#### Acceptance Criteria

1. THE Voice_Card SHALL show a calm appearance WHILE its status is ready.
2. THE Voice_Card SHALL show a restrained recording visualization WHILE its status is listening.
3. THE Voice_Card SHALL show a subtle transcribing appearance WHILE its status is transcribing.
4. THE Voice_Card SHALL show concentric rings or a rotation appearance WHILE its status is investigating.
5. THE Voice_Card SHALL show a state-driven waveform appearance WHILE its status is speaking, and SHALL NOT claim or imply that the waveform reacts to the actual audio signal.
6. THE Voice_Card SHALL show a concise appearance WHILE its status is error.
7. THE Voice_Card SHALL derive every state in this requirement from the existing status value only, and SHALL show no invented progress indication.
8. THE Voice_Card SHALL change no state logic in `useVoiceChat.ts` and no `AudioPlayer.tsx` internals.

### Requirement 78: Repository-Scoped Conversation History

**User Story:** As a user, I want my past conversations saved per repository and easy to find again, so that I can return to earlier answers without re-asking questions.

#### Acceptance Criteria

1. THE History_Store SHALL persist Conversations in a versioned localStorage model keyed so that two repositories with the same display name never share Conversations, keyed instead by `repo_id`.
2. THE History_Store SHALL give each Conversation the fields `id`, `repoId`, `title`, `createdAt`, `updatedAt`, `turns` and an optional `repoRevision`, where `turns` reuses the existing `StoredTurn` shape and contains no audio data.
3. THE History_Store SHALL keep at most 30 Conversations per `repo_id`, and WHEN a 31st Conversation would be created for a `repo_id`, THE History_Store SHALL evict that `repo_id`'s least-recently-updated Conversation first.
4. THE History_Store SHALL keep at most 50 turns per Conversation, and WHEN a 51st turn would be added to a Conversation, THE History_Store SHALL evict that Conversation's oldest turn first.
5. IF a write to the History_Store raises `QuotaExceededError`, THEN THE History_Store SHALL evict the least-recently-updated Conversation across all repositories and retry the write exactly once, and IF the retry also fails, THEN THE History_Store SHALL discard the write and show one notice without throwing.
6. IF data read from the History_Store fails shape validation, THEN THE History_Store SHALL discard that record and SHALL continue loading the remaining valid records.
7. WHEN the History_Store loads and an existing `gitkin.turns.<repoId>` sessionStorage record is present for a `repo_id` with no migrated Conversation yet, THE History_Store SHALL migrate that record into one Conversation for that `repo_id`.
8. THE History_Store SHALL persist which Conversation is the active Conversation for each `repo_id`.
9. WHEN a Conversation's title is generated, THE History_Store SHALL derive it from the first user question in that Conversation by trimming the question, collapsing internal whitespace, and truncating to about 60 characters with an ellipsis when longer, and SHALL use "New conversation" WHEN no user question exists yet, and SHALL make no LLM call to generate a title.
10. THE Workspace SHALL show a discoverable History_Panel control, and WHEN activated, THE Workspace SHALL open a panel or drawer listing the active repository's Conversations.
11. THE History_Panel SHALL list the active repository's Conversations newest-first, grouped into Today, Yesterday and Earlier, each showing a timestamp, and SHALL highlight the active Conversation.
12. WHILE the active repository has no Conversations, THE History_Panel SHALL show an empty state.
13. THE History_Panel SHALL offer a New Chat action that starts a new, empty Conversation for the active repository.
14. THE History_Panel SHALL offer a rename action that edits a Conversation's title inline.
15. THE History_Panel SHALL offer a delete action that requires confirmation or offers undo, and WHEN a Conversation is deleted, THE History_Store SHALL send no `DELETE` request to the backend and SHALL make no change to the repository or its ChromaDB collection.
16. THE History_Panel SHALL support keyboard navigation, SHALL manage focus when it opens and closes, and SHALL close WHEN the user presses Escape.
17. WHEN the Workspace reloads, THE Workspace SHALL restore the active repository's active Conversation from the History_Store.
18. WHEN the user opens a past Conversation, THE Workspace SHALL render its stored turns with no new inference call.
19. WHEN the user activates a citation inside a restored turn, THE Workspace SHALL open the Commit Drawer using the existing `getCommit` call, and IF the cited commit is not found, THEN THE Workspace SHALL show a graceful "evidence unavailable" message in the drawer.
20. THE Workspace SHALL show a "Saved answer" marker with a date on every turn rendered from a restored Conversation, so that a restored answer is never presented as newly generated.
21. WHEN a restored Conversation's `repoRevision` differs from the active repository's current commit count, THE Workspace SHALL show a "Repository has changed since this answer" notice on that Conversation.
22. WHEN the active repository changes, THE Workspace SHALL show the History_Panel contents for the newly active repository only.
23. WHEN the user switches the active Conversation or the active repository, THE Workspace SHALL stop audio playback, SHALL abort every in-flight request for the previous Conversation, and SHALL discard any response that arrives for a Conversation that is no longer active.
24. THE Workspace SHALL append a completed answer to the Conversation that was active WHEN its request started, even IF a different Conversation becomes active before the answer arrives.
25. THE History_Store SHALL show no cross-repository Conversation data, and SHALL produce no duplicate turn WHEN the user switches Conversations or repositories in rapid succession.
26. THE Workspace SHALL send no Conversation history to any inference call, and SHALL keep the existing prompt contract unchanged.
27. IF the Workspace reloads WHILE a request is in flight, THEN THE History_Store SHALL NOT save a partial turn for that request.
28. THE History_Store SHALL store no credential.

### Requirement 79: Voice Replies Preference

**User Story:** As a user, I want to turn off automatic spoken replies while keeping manual replay available, so that I can use the product quietly when I choose to.

#### Acceptance Criteria

1. THE Workspace SHALL show a Voice_Replies_Toggle with switch semantics and an `aria-checked` attribute, defaulting to on, and SHALL persist its state under the key `gitkin.prefs.voiceReplies`.
2. WHILE the Voice_Replies_Toggle is off, THE Workspace SHALL generate answers normally and SHALL make no automatic `/tts/stream` call.
3. WHILE the Voice_Replies_Toggle is off, THE Workspace SHALL keep the manual Replay action and the microphone input fully usable.
4. WHEN the user turns the Voice_Replies_Toggle off during audio playback, THE Workspace SHALL stop that playback.
5. THE Workspace SHALL keep the answer text and its citations visible regardless of the Voice_Replies_Toggle state.
6. THE Workspace SHALL implement the Voice_Replies_Toggle through an `autoSpeak` option on the existing voice chat hook, and SHALL change no `AudioPlayer.tsx` internals.

### Requirement 80: Answer Actions and Evidence Presentation

**User Story:** As a user, I want to copy an answer with its evidence and see how many commits support it, so that I can reuse and trust the answer quickly.

#### Acceptance Criteria

1. THE Workspace SHALL show a Copy Answer action next to the existing Replay action.
2. WHEN the user activates Copy Answer, THE Workspace SHALL copy the answer text, the cited commits' short SHAs and subjects where available, each claim's documented-or-inferred basis, and the listed unknowns, as plain text, and SHALL make no API call.
3. WHEN the copy completes, THE Workspace SHALL show an accessible confirmation through `aria-live`.
4. THE Workspace SHALL show an Evidence_Summary stating the count of unique verified citations for an answer, and SHALL show no confidence score.
5. THE Workspace SHALL present the question, the answer, the citations, the Timeline, the unknowns and the answer actions in a clear visual hierarchy.
6. THE Timeline SHALL make each commit subject available to assistive technology, either through `aria-describedby` or by including the subject in the accessible name, and SHALL keep every aria-label or accessible name that an existing test asserts, or SHALL update such an assertion to match an intentional, documented change.

### Requirement 81: Onboarding and Conversation States

**User Story:** As a user, I want every stage of connecting a repository and starting a conversation to look and behave correctly, so that the product never seems confused about its own state.

#### Acceptance Criteria

1. THE Workspace SHALL show a distinct, correct appearance for the no-repository state, the checking state, the ingesting state, the connected-with-no-Conversation state, a New Chat state showing the Starter_Cards, a restored historical Conversation state, an active investigation state, and a recoverable error state.
2. WHILE the Workspace is in the New Chat state, THE Workspace SHALL show the four existing neutral starter prompts from Requirement 71.
3. WHILE a repository is connected, THE Workspace SHALL show no onboarding instruction left over from before ingestion.

### Requirement 82: Accessibility and Responsive Layout

**User Story:** As a user on any device, input method or assistive technology, I want the interface to remain usable and navigable, so that nobody is blocked by the new features.

#### Acceptance Criteria

1. THE Workspace SHALL render without horizontal page overflow and without clipped or covered controls at 1920x1080, 1440x900, 1280x720, 768x1024 and 390x844.
2. THE Workspace SHALL keep keyboard navigation and visible focus indicators across the Workspace, including the History_Panel and its items.
3. WHEN a drawer or the History_Panel opens, THE Workspace SHALL trap focus inside it, and WHEN it closes, THE Workspace SHALL return focus to the control that opened it.
4. THE Workspace SHALL show every confirmation message, including the copy confirmation and the delete confirmation, in an accessible manner.
5. AN automated accessibility scan of the Workspace SHALL report no serious or critical issue.
6. THE Motion_System SHALL cause no layout shift, and THE Workspace SHALL show no competing fixed element, at the viewports in criterion 1.

### Requirement 83: Performance

**User Story:** As a user, I want the new features to stay fast and light, so that the product does not feel heavier than before.

#### Acceptance Criteria

1. THE Workspace SHALL make no additional LLM call and no additional TTS call, and SHALL send no additional token to any provider, as a result of the features in this phase.
2. THE History_Store SHALL write to persistent storage WHEN a turn completes and WHEN a Conversation is renamed or deleted, and SHALL NOT write on every render.
3. THE Workspace SHALL remove every observer, event listener and timer it adds WHEN the owning component unmounts or the owning effect reruns.
4. THE release tooling SHALL report the production JavaScript bundle size before and after this phase, and SHALL target growth of less than about 15%.

### Requirement 84: Verification and Documentation

**User Story:** As a maintainer, I want evidence that the premium experience works, performs and documents itself correctly, so that the release is trustworthy before feature freeze.

#### Acceptance Criteria

1. THE test suite SHALL add vitest tests, using property-based tests where the logic under test is pure, covering the History_Store bounds, migration, malformed-data handling, quota-failure handling, per-`repo_id` isolation including repositories that share a display name, and title generation.
2. THE test suite SHALL add vitest tests covering the History_Panel's listing, grouping, New Chat, rename, delete and keyboard navigation.
3. THE test suite SHALL add vitest tests covering stale-response discarding, rapid Conversation and repository switching, and playback behaviour during a switch.
4. THE test suite SHALL add vitest tests covering the Voice_Replies_Toggle, Copy Answer, the Evidence_Summary, reduced-motion behaviour and the entrance-once behaviour from Requirement 76.2 and 76.3.
5. THE release tooling SHALL extend the Chromium UI check harness with History_Panel, Voice_Replies_Toggle, motion and responsive checks across the five viewports in Requirement 82.1, together with an automated accessibility scan.
6. THE release tooling SHALL capture BEFORE screenshots before any Phase 14 change and AFTER screenshots after this phase, for the initial workspace, a connected repository, the Voice_Card states, the History_Panel, an active Conversation, a multi-commit answer, the Commit Forensics drawer, and a mobile viewport.
7. WHERE a short recording of the Motion_System is practical, THE release tooling SHALL capture one, and SHALL keep it out of version control unless it is small.
8. THE release tooling SHALL run `npm test`, `npm run build`, `npm run test:e2e`, `npm run test:ui` and the backend `pytest` once, and SHALL report counts against the baselines of 565 backend tests, 244 frontend tests in 25 files, 6 Chromium audio e2e scenarios and 30 Chromium UI checks.
9. THE release tooling SHALL update the README, `SUBMISSION.md` and the steering files to match the implementation delivered in this phase, and SHALL create one local git commit with no push.
10. THE release tooling's final report SHALL distinguish mocked tests, real-browser tests and live inference, and SHALL state that no live inference was performed for this phase.

## Phase 15: GitKin marketing site, The Living Memory of Code

This phase adds a new, separate static package `site/` at the repository root, starting from commit `1b17245` (565 backend tests, 362 frontend tests in 36 files, 6 Chromium audio e2e scenarios, 110 Chromium UI checks, passing build). The app is feature-frozen. The phase makes no change to `frontend/`, `backend/`, the provider chain, audio, history, the verifier, `backend/chroma_data/` or credentials, and makes no backend call, no inference call and no use of a paid service. In this phase, Site is the `site/` package and its built `dist/` output; Chapter is one numbered narrative section of the Site (01 The Memory, 02 The Forgotten Context, 03 The Conversation, 04 The Evidence, 05 Meet Kin); Particle_Engine is the single fixed background canvas renderer that draws and morphs the particle field; Formation is a named, deterministic array of particle target positions (constellation, git graph, waveform, branches and nodes, product frame); Morph_Progress is the scroll-derived number from 0 to 1 that interpolates between two Formations; Device_Tier is the particle-count class (high, medium, low, minimal) chosen from `hardwareConcurrency`, `deviceMemory` and viewport size; Reveal is a scroll-progress word-level change of opacity and colour from dim to pearl; Reduced_Motion_Mode is the Site state active while `prefers-reduced-motion: reduce` matches; App_URL is the value of `VITE_APP_URL`, defaulting to `http://localhost:5173`; Showcase is the scroll-linked framing of real product screenshots; Voice_Companion_Visual is the decorative animated visualization of the ready, listening, investigating and speaking states; and Site_Checks is the Vitest unit suite and the Playwright browser suite for the Site. The Site states only capabilities listed in the Phase 15 design fact sheet. Creative references (brik.space, byotone.com, corentinbernadou.com) are for ambition only, and the Site copies none of their assets, code or layouts.

### Requirement 85: Isolation and Deployability

**User Story:** As a maintainer, I want the marketing site to be an independent package, so that it deploys on free static hosting and cannot affect the frozen app.

#### Acceptance Criteria

1. THE Site SHALL live in `site/` at the repository root with its own `package.json`, Vite configuration, `tsconfig`, stylesheets, tests and Playwright configuration.
2. THE Site SHALL leave every file under `frontend/`, `backend/` and `backend/chroma_data/` unchanged, and SHALL contain no credential.
3. THE Site SHALL make no network request to the GitKin backend or to any inference provider, and SHALL use no paid service.
4. WHEN `vite build` runs in `site/`, THE Site SHALL produce a static `dist/` directory that needs no server runtime.
5. THE Site SHALL use a relative base path by default and SHALL accept a configurable base path for project-page hosting.
6. THE Site SHALL provide deployment notes for GitHub Pages, Netlify and Vercel.
7. THE Site SHALL read App_URL from `VITE_APP_URL` and SHALL use `http://localhost:5173` WHERE `VITE_APP_URL` is unset.
8. THE Site SHALL link to `https://github.com/Tuxhar01/gitkin` from the navigation and the footer.
9. THE Site SHALL copy the existing logo SVG assets from `frontend/public/` into `site/public/` with no geometry change.
10. THE root README SHALL contain a "Marketing site" section describing the package, its commands and its deployment.
11. THE Site SHALL record the license and version of GSAP and three.js in its documentation, and SHALL use only features available without a paid plan.

### Requirement 86: Hero and Commit Constellation

**User Story:** As a visitor, I want a striking, readable first screen, so that I understand GitKin at once and can open the app immediately.

#### Acceptance Criteria

1. THE Site SHALL render a hero that fills the viewport height and shows the tagline "Your codebase. Your companion." and the concept "The Living Memory of Code".
2. THE Particle_Engine SHALL draw an original commit constellation of thousands of particles using three.js points, or Canvas2D WHERE WebGL is unavailable.
3. WHILE the hero is visible and Reduced_Motion_Mode is inactive, THE Particle_Engine SHALL apply slow orbital drift, depth and parallax to the particles.
4. WHEN the pointer moves over the hero, THE Particle_Engine SHALL displace nearby particles in response to the pointer position.
5. THE constellation SHALL arrange particles into a spatial git graph with branches and merge nodes.
6. THE hero SHALL use oversized editorial typography and SHALL run a line-and-word entrance on load.
7. THE hero SHALL keep a contrast ratio of at least 4.5:1 for all text against the particle field.
8. THE hero SHALL show a "Launch GitKin" link to App_URL and a "View on GitHub" link, both usable before any animation completes.
9. THE hero SHALL use neither a generic glowing orb nor a card grid as its main visual.

### Requirement 87: Kinetic Typography

**User Story:** As a visitor, I want text that responds to my scrolling, so that reading feels cinematic without hiding the content.

#### Acceptance Criteria

1. WHILE a Chapter heading or statement scrolls through the viewport, THE Site SHALL drive each word's Reveal from the scroll progress, moving opacity and colour from dim to pearl.
2. WHERE blur-to-focus performs within the frame budget, THE Site SHALL add a blur-to-focus transition to the Reveal.
3. WHEN a scene leaves the viewport, THE Site SHALL fade its text out as a function of scroll progress.
4. THE Site SHALL keep every semantic text node in the DOM, readable and in reading order, WHILE animation is inactive or fails.
5. IF JavaScript is disabled, THEN THE Site SHALL show all text fully visible at pearl colour.
6. THE Site SHALL split text into words without removing the original text from the accessibility tree.

### Requirement 88: Chapters and Particle Morphing

**User Story:** As a visitor, I want one connected story, so that the page explains GitKin as a single idea.

#### Acceptance Criteria

1. THE Site SHALL present five Chapters in order: 01 The Memory, 02 The Forgotten Context, 03 The Conversation, 04 The Evidence, 05 Meet Kin.
2. THE Chapter 01 SHALL show the constellation Formation.
3. THE Chapter 02 SHALL show large editorial type about years of engineering decisions held in a repository's history.
4. WHEN Chapter 03 scrolls into view, THE Particle_Engine SHALL morph the particles into a voice waveform Formation.
5. WHEN Chapter 04 scrolls into view, THE Particle_Engine SHALL morph the particles into a branches-and-commit-nodes Formation.
6. THE Chapter 04 SHALL draw branch lines with SVG path drawing driven by scroll progress.
7. THE Chapter 04 SHALL show inspectable evidence relationships in the order quote, then SHA, then verified tick.
8. WHEN Chapter 05 scrolls into view, THE Site SHALL transition from the particle field into the product Showcase.
9. THE Particle_Engine SHALL use one canvas, fixed in the background, and SHALL interpolate between adjacent Formations by Morph_Progress.
10. FOR ALL Morph_Progress values from 0 to 1, THE Particle_Engine SHALL produce a particle position array of constant length with finite values.

### Requirement 89: Scroll-Driven Scenes

**User Story:** As a visitor, I want scenes that follow my scroll naturally, so that the page feels directed but stays under my control.

#### Acceptance Criteria

1. THE Site SHALL use GSAP with ScrollTrigger for pinned or sticky sections, scrubbed timelines, controlled parallax, perspective movement, particle morphing and SVG drawing.
2. THE Site SHALL use only GSAP features that are free of charge under the license current for the installed version, and SHALL record that check.
3. THE Site SHALL use native browser scrolling and SHALL NOT intercept the wheel, touch or keyboard scroll events.
4. THE Site SHALL NOT depend on a smooth-scroll library.
5. WHEN the user presses a navigation link, THE Site SHALL scroll to the target section and SHALL move keyboard focus to that section.

### Requirement 90: Product Showcase

**User Story:** As a visitor, I want to see the real product, so that I trust what GitKin does.

#### Acceptance Criteria

1. THE Showcase SHALL display real product screenshots copied and optimized from `docs/screenshots/phase14/after-*.jpg` and `frontend/e2e/screenshots/phase14-after/*.png` into `site/public/shots/`.
2. WHILE the Showcase scrolls, THE Site SHALL scale or tilt the device frame in proportion to scroll progress.
3. THE Showcase SHALL show sequential captions for voice, historical reasoning with the timeline, repository history, and Commit Forensics.
4. THE Voice_Companion_Visual SHALL animate the ready, listening, investigating and speaking states.
5. THE Voice_Companion_Visual SHALL be marked decorative and hidden from assistive technology, and SHALL NOT request microphone permission or play sound.
6. THE Showcase SHALL provide a text alternative for every screenshot.

### Requirement 91: Remaining Sections, Navigation and Footer

**User Story:** As a visitor, I want to learn how GitKin works and who built it, so that I can decide to try it.

#### Acceptance Criteria

1. THE Site SHALL include a How It Works section with the steps ingest, ask, verified answer and inspect evidence.
2. THE Site SHALL include interactive feature sections, not a card grid, covering voice or typed questions, cited and verified answers, documented, inferred and unknown distinctions, chronological timelines with stage badges, Commit Forensics with highlighted diff lines, per-repository isolation, local MiniLM embeddings, the free provider chain, Whisper speech-to-text with an edge-tts voice, repository-scoped history in browser localStorage, the Voice replies toggle, Copy answer and the evidence summary.
3. THE Site SHALL describe the free provider chain as Groq gpt-oss-120b, then Cloudflare Workers AI gpt-oss-120b, then Groq gpt-oss-20b, with quota-aware cooldowns and a clean 429 or 503 instead of a fabricated answer.
4. THE Site SHALL present engineering credibility using only these measured figures: 565 backend tests, 362 frontend tests, 6 Chromium audio tests, 110 Chromium UI checks, a sustained run of 22 of 22 and judge sessions of 16 of 18.
5. THE Site SHALL label the sustained run and judge-session figures as single-sample results and not guarantees.
6. THE Site SHALL include a "Built with Kiro" section naming spec-driven development, steering files and hooks.
7. THE Site SHALL provide a sticky navigation with links to its sections and a "Launch GitKin" link to App_URL.
8. THE Site SHALL provide a footer with the GitHub link, the MIT license and a data disclosure summary stating that Groq and Cloudflare receive the question plus retrieved excerpts, that edge-tts receives answer text, and that embeddings run locally.
9. THE Site SHALL state no capability beyond those listed in this requirement and the Phase 15 design fact sheet.

### Requirement 92: Performance and Accessibility

**User Story:** As a visitor on any device, I want the site fast and usable, so that nothing blocks me.

#### Acceptance Criteria

1. THE Site SHALL choose a Device_Tier from `hardwareConcurrency`, `deviceMemory` and viewport size, with 1,500 to 6,000 particles on desktop tiers and about 800 particles on the minimal mobile tier.
2. THE Particle_Engine SHALL cap the device pixel ratio at 2, and at 1.5 on the low and minimal tiers.
3. WHILE the canvas is offscreen or the document is hidden, THE Particle_Engine SHALL pause its render loop.
4. IF WebGL initialisation fails, THEN THE Site SHALL fall back to Canvas2D, and IF Canvas2D fails, THEN THE Site SHALL show a static SVG composition.
5. WHILE Reduced_Motion_Mode is active, THE Site SHALL show a static composition, run no scrubbed motion and show all text.
6. THE Site SHALL provide an intentional mobile layout at 390x844.
7. THE Site SHALL show no splash gate, play no sound and request no microphone permission.
8. THE Site SHALL load three.js through a dynamic import.
9. THE Site SHALL keep the initial JavaScript at or below about 250 kB gzip including three.js, and SHALL report the measured size.
10. THE Site SHALL provide semantic landmarks, a skip link, visible focus indicators and a contrast ratio of at least 4.5:1 for secondary text.
11. AN automated accessibility scan of the Site SHALL report no serious or critical issue.
12. THE Site SHALL provide a valid title, description, Open Graph tags and favicon.
13. THE logo SHALL use G `#A18AE2`, K gradient `#EEEAF7` to `#9478D9`, "Git" `#F5F5F7` and "Kin" `#A18AE2`, with no glow, neon, drop shadow or filter applied to it.

### Requirement 93: Verification

**User Story:** As a maintainer, I want evidence that the site works, looks right and leaves the app untouched, so that I can publish it with confidence.

#### Acceptance Criteria

1. THE Site_Checks SHALL include Vitest tests for the Formation generators, the Device_Tier selector and the Reduced_Motion_Mode handling, using property-based tests where the logic is pure.
2. THE Site_Checks SHALL include Playwright runs at 1440x900, 1920x1080 and 390x844.
3. THE Playwright suite SHALL assert no console error, a canvas with non-blank pixels, visible text with JavaScript disabled and with reduced motion, a Launch link equal to App_URL, no horizontal overflow and an accessibility scan with no serious or critical issue.
4. THE Playwright suite SHALL capture full-page screenshots, per-Chapter screenshots and a video recording of a scripted scroll through the whole page on desktop.
5. THE release tooling SHALL inspect the captured screenshots and video, refine the design from the findings and record an honest self-review without inflated scores.
6. THE release tooling SHALL run the frontend `npm test` and `npm run build` once and SHALL confirm that the results match the baselines of 362 frontend tests in 36 files and a passing build.
7. THE release tooling SHALL create one local git commit with no push.

## Phase 16: Marketing site defect correction (targeted, site/ only)

### Introduction

Phase 16 corrects defects found in the Phase 15 site in a real Chrome browser. Site baseline is commit `19403e7`; the app stays frozen at `1b17245`. Only `site/`, docs and this spec may change. `frontend/`, `backend/` and credentials are untouched, no new library is added unless strictly needed, and there is no redesign.

### Glossary (Phase 16)

- **Stage**: the fixed `#stage` element that holds the particle canvas.
- **Stage_Visibility**: the pure function `stageVisibility(scrollY, viewport, boxes)` that returns the Stage opacity and an active flag from the scroll position and the section boxes.
- **Narrative**: the scroll range from the hero top to the end of Chapter 05.
- **Post_Narrative_Section**: any section after Chapter 05, including How It Works, Features, Engineering, the closing call to action and the footer.
- **Header_Height**: the rendered height of the fixed header.

### Requirement 94: Deterministic Stage Visibility

**User Story:** As a visitor, I want the particle field to appear only in the narrative, so that later sections stay readable whatever way I scroll.

#### Acceptance Criteria

1. THE Site SHALL provide `stageVisibility(scrollY, viewport, boxes)` as a pure function that returns the Stage opacity and an active flag.
2. THE Site SHALL recompute Stage visibility from the current scroll position on each scroll, ScrollTrigger refresh, resize, load, hashchange and `pageshow` event.
3. WHILE the scroll position is in a Post_Narrative_Section, THE Stage SHALL have opacity 0 or `visibility: hidden`.
4. WHEN How It Works content has not yet become readable, THE Stage SHALL be fully invisible.
5. WHILE the Stage is hidden, THE Particle_Engine SHALL pause its render loop, and WHEN the Stage becomes visible again, THE Particle_Engine SHALL resume it.
6. WHEN the visitor scrolls back into Chapter 05 or Chapter 04, THE Site SHALL show the Formation that matches the scroll progress.
7. THE Site SHALL apply criteria 1 to 6 identically for the WebGL and Canvas2D renderers.
8. WHILE Reduced_Motion_Mode is active, JavaScript is disabled or the static composition is shown, THE Site SHALL keep the existing static fallbacks unchanged.
9. FOR ALL scroll positions, `stageVisibility` SHALL return an opacity between 0 and 1, and SHALL return the same result for the same inputs.

### Requirement 95: Meet Kin Showcase Readability

**User Story:** As a visitor, I want every Meet Kin step to be fully readable, so that I can follow the product story.

#### Acceptance Criteria

1. WHILE a showcase step is at rest, THE Site SHALL show its heading fully inside its clip container.
2. THE Site SHALL apply a clipping mask only during a step transition.
3. THE Site SHALL give each showcase step enough scroll distance to reach its rest state.
4. THE Site SHALL align the particle frame with the step screenshot.
5. THE Site SHALL render each screenshot larger, with its aspect ratio kept, no important cropping and fewer dark overlays than Phase 15.

### Requirement 96: Evidence Connector and Anchor Navigation

**User Story:** As a visitor, I want a clean evidence diagram and anchor links that land correctly, so that nothing is hidden or crossed.

#### Acceptance Criteria

1. THE Site SHALL start the evidence connector at the quote-highlight boundary or the card edge, route it through negative space and end it on the target node.
2. THE evidence connector SHALL stay clear of claim text rectangles and SHALL stay aligned after resize and scroll.
3. WHILE the viewport is mobile width, THE Site SHALL use a smaller gap between evidence cards.
4. THE Site SHALL set `scroll-margin-top` on anchor targets to match Header_Height.
5. WHEN an anchor link is activated, THE Site SHALL keep native scrolling and compute the landing position from the pin start for pinned sections.
6. WHEN the page loads with a URL fragment, THE Site SHALL land on the target with its heading top at or below Header_Height.
7. WHILE the viewport is mobile width, THE Site SHALL provide a working navigation menu.

### Requirement 97: Calls to Action, Footer and Claim Accuracy

**User Story:** As a visitor, I want clear actions and honest claims, so that I know what GitKin is and what it needs.

#### Acceptance Criteria

1. THE header SHALL show the brand, Experience (to the narrative), Features, Built with Kiro, a concise GitHub link and Launch GitKin.
2. THE hero SHALL show Launch GitKin and "Discover the experience" linking to `#memory`.
3. THE closing section SHALL show one prominent Get started action and a concise explanation that GitKin runs from a local install with the user's own free API keys.
4. THE footer SHALL link to GitHub, a Setup Guide (the README install section on GitHub), the MIT License and Built with Kiro.
5. THE Site SHALL remove duplicate secondary calls to action and keep How It Works and Engineering reachable by page structure.
6. THE footer SHALL include a Data & Privacy `<details>` element that states: Groq receives audio for speech-to-text and the question plus excerpts for the LLM; Cloudflare Workers AI receives the question plus excerpts when the chain falls back; edge-tts sends answer text to Microsoft; embeddings run locally; history stays in browser `localStorage`; and users supply their own free API keys.
7. THE Site SHALL state "16 of 18 questions handled correctly across three simulated judge sessions" in place of "judge sessions 16/18".
8. THE Site SHALL describe 22/22 as 22 consecutive questions in one session, without pacing, on the Groq 120B plus Cloudflare 120B chain.
9. THE Site SHALL label live results as single samples on one machine and day, not guarantees.
10. THE Site SHALL use "evidence-grounded answers", "inspectable commit references", "supporting excerpts checked against retrieved evidence" and "what changed, and why when documented" in place of claims that every answer cites commits, and SHALL NOT use "now" in the illustrative claim.
11. WHERE app test counts are shown, THE Site SHALL label 565 backend, 362 frontend, 6 Chromium audio and 110 Chromium UI as app regression results from earlier phases, and SHALL label any site test counts separately.

### Requirement 98: Visual Finishing

**User Story:** As a visitor, I want a tidy page, so that text is readable and spacing feels deliberate.

#### Acceptance Criteria

1. THE Site SHALL reduce the brightness of particle clusters that lower text readability.
2. THE Site SHALL shorten pinned scroll distances and empty vertical space.
3. THE Site SHALL tighten spacing and type hierarchy without adding new effects.

### Requirement 99: Phase 16 Verification

**User Story:** As a maintainer, I want evidence that each defect is fixed, so that I can publish with confidence.

#### Acceptance Criteria

1. THE Site_Checks SHALL include unit tests for `stageVisibility`, including the range and determinism property.
2. THE Playwright suite SHALL cover a fast scroll to the footer, `window.scrollTo` beyond the end, anchor navigation to `#how`, `#features` and `#engineering`, a reload at `#features`, reverse scroll into Chapter 05 and Chapter 04, and a resize in a Post_Narrative_Section.
3. IN each Post_Narrative_Section case, THE Playwright suite SHALL assert Stage opacity 0 or `visibility: hidden` and a paused render loop, and IN the Narrative it SHALL assert the correct Formation progress.
4. THE Playwright suite SHALL assert that each showcase heading box lies inside its clip container at each rest step, that the connector path box does not intersect claim text rectangles, and that each anchor target heading top is at or below Header_Height.
5. THE Site_Checks SHALL capture screenshots at 1920x1080, 1536x864, 1440x900, 1280x720, 768x1024 and 390x844 for every section, every showcase step and the Chapter 05 exit, and the release tooling SHALL inspect them visually, including zoom checks where practical.
6. THE release tooling SHALL report the software-rendering limitation of the capture environment.
7. THE Playwright suite SHALL run an axe scan, including intermediate states, with no serious or critical issue, and SHALL record one desktop video.
8. THE release tooling SHALL confirm that `frontend/` and `backend/` are unchanged against `1b17245` and SHALL create one local git commit with no push.

## Phase 17: Secure hosted demo (single Render Free Docker service)

### Introduction

Phase 17 packages GitKin as one password-protected Docker web service on Render Free for judges. The service bundles a pinned, pre-ingested public repository, serves the built frontend and the API from one origin, and limits cost and abuse. The local edition is unchanged when `DEMO_MODE` is off. The app baseline is `1b17245`; HEAD at the start of the phase is `1261a2f`. No code is written in this spec step.

### Glossary (Phase 17)

- **Demo_Service**: the FastAPI process started by `backend/serve.py` with `DEMO_MODE` on.
- **Root_App**: the FastAPI app in `serve.py` that owns `/api/healthz`, mounts the existing app at `/api` and serves static files.
- **Demo_Store**: the ChromaDB directory named by `DEMO_STORE_DIR`, distinct from `CHROMA_PERSIST_DIR` and `chroma_data`.
- **Demo_Repo**: `pallets/itsdangerous` at `672971d66a2ef9f85151e53283113f33d642dabd` (BSD-3-Clause, 677 commits, 2004 chunks). The license and SHA are confirmed during task 103.
- **Manifest**: the JSON file in the Demo_Store holding repo URL, SHA, license, commit count, chunk count, `repo_id` and embedding model id.
- **Judge_Session**: a browser session identified by the signed session cookie.
- **Session_Cookie**: the HMAC-signed cookie set after a successful login.
- **Protected_Route**: any `/api/*` route except `/api/healthz`, `/api/demo/login` and `/api/demo/status`.
- **Limiter**: the in-memory rate, budget and concurrency component of the Demo_Service.
- **Client_Key**: the client IP derived under `DEMO_TRUST_PROXY`.
- **Gate_A to Gate_D**: the security, regression, resource and hosted verification gates of Requirement 108.

### Requirement 100: Demo Mode and Fail-Closed Configuration

**User Story:** As a maintainer, I want a demo mode that exposes only the bundled repository, so that a public service cannot read or change anything else.

#### Acceptance Criteria

1. WHILE `DEMO_MODE` is unset or false, THE Backend SHALL behave exactly as at baseline `1b17245`.
2. WHILE `DEMO_MODE` is on, THE Demo_Service SHALL open only the Demo_Store and SHALL NOT open `CHROMA_PERSIST_DIR` or `chroma_data`.
3. WHILE `DEMO_MODE` is on, THE Demo_Service SHALL return 403 for `/ingest` and for `DELETE /repos/{id}`.
4. WHILE `DEMO_MODE` is on, THE Demo_Service SHALL return 404 for any `repo_id` other than the Demo_Repo `repo_id`, including commit lookups.
5. WHILE `DEMO_MODE` is on, THE Demo_Service SHALL omit filesystem paths from every response.
6. IF the Demo_Store, its collection, the Manifest or a required setting is missing or invalid at startup, THEN THE Demo_Service SHALL refuse to serve the API and SHALL report not-ready from `/api/healthz`.
7. THE Demo_Service SHALL read all demo settings from environment variables and SHALL NOT accept any setting from a client.

### Requirement 101: Judge Authentication

**User Story:** As a maintainer, I want a shared password gate, so that only invited judges can spend the provider quota.

#### Acceptance Criteria

1. IF `DEMO_PASSWORD` is missing or shorter than 16 characters in demo mode, THEN THE Demo_Service SHALL fail closed at startup.
2. IF `DEMO_SESSION_SECRET` is missing or shorter than 32 bytes in demo mode, THEN THE Demo_Service SHALL fail closed at startup.
3. WHEN `POST /api/demo/login` receives a password, THE Demo_Service SHALL compare it with `hmac.compare_digest`.
4. WHEN the password matches, THE Demo_Service SHALL set a Session_Cookie signed with HMAC and `DEMO_SESSION_SECRET`, with `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/` and an expiry of 12 hours.
5. WHEN `POST /api/demo/logout` is called, THE Demo_Service SHALL clear the Session_Cookie.
6. WHEN `GET /api/demo/status` is called without authentication, THE Demo_Service SHALL return `demo`, `authenticated` and, only when authenticated, the Demo_Repo summary.
7. IF a request to a Protected_Route has no valid Session_Cookie, THEN THE Demo_Service SHALL return a 401 JSON response.
8. IF a state-changing request has an `Origin` or `Referer` that differs from `DEMO_PUBLIC_ORIGIN`, THEN THE Demo_Service SHALL return 403.
9. IF a Client_Key has 5 failed logins within 15 minutes, THEN THE Demo_Service SHALL return 429 with Retry-After for further logins from that Client_Key.
10. IF the global failed-login count exceeds its configured limit, THEN THE Demo_Service SHALL return 429 with Retry-After for all logins.
11. THE Demo_Service SHALL keep the password out of URLs, logs, responses and the frontend bundle.

### Requirement 102: Quotas and Resource Limits

**User Story:** As a maintainer, I want hard limits, so that the free provider tiers and the 512 MB instance survive public traffic.

#### Acceptance Criteria

1. WHILE `DEMO_MODE` is on, THE Limiter SHALL enforce per-session and per-Client_Key limits on questions, STT and TTS.
2. WHILE `DEMO_MODE` is on, THE Limiter SHALL enforce global daily budgets for questions, STT and TTS, with defaults of 110 questions, set by environment variables.
3. WHEN a quota or rate limit is exceeded, THE Demo_Service SHALL return 429 with a Retry-After header.
4. WHILE `DEMO_MODE` is on, THE Limiter SHALL allow 2 concurrent LLM calls and 2 concurrent STT or TTS calls.
5. IF a concurrency slot is not free, THEN THE Demo_Service SHALL return 503 immediately with a Retry-After header.
6. IF a question is longer than 500 characters, THEN THE Demo_Service SHALL return 413.
7. IF a request body exceeds the configured cap by Content-Length or while streaming, THEN THE Demo_Service SHALL return 413 before buffering the remainder.
8. IF an uploaded audio body exceeds 2 MB, THEN THE Demo_Service SHALL return 413.
9. IF TTS text is longer than 1500 characters, THEN THE Demo_Service SHALL return 413.
10. WHERE `DEMO_TRUST_PROXY` is on, THE Demo_Service SHALL derive the Client_Key from the `X-Forwarded-For` position that the Render documentation specifies, and the position SHALL be verified against that documentation in task 102.
11. WHEN a request is authenticated, THE Limiter SHALL key its limits on the Judge_Session id first, so that header spoofing alone does not bypass them.
12. THE Demo_Service SHALL run one uvicorn worker, and the README SHALL state that counters live in memory and reset on restart.

### Requirement 103: Session Isolation

**User Story:** As a judge, I want my turn data private from other judges, so that evidence views belong to my session only.

#### Acceptance Criteria

1. WHILE `DEMO_MODE` is on, THE TurnStore SHALL record the Judge_Session id on every turn.
2. IF `/turns/{id}` or a commit lookup `?turn_id` names a turn owned by another Judge_Session, THEN THE Demo_Service SHALL return 404.
3. THE Answer_Cache SHALL remain scoped by repository, revision, question, retrieval and contract, and SHALL store no per-user data.
4. WHEN the Answer_Cache serves a hit in demo mode, THE Demo_Service SHALL log the hit in the sanitized `llm_cache` telemetry.
5. THE documentation SHALL state that sharing verified repository-level answers across judges is accepted and that browser history stays per browser.

### Requirement 104: Bundled Demo Repository and Build

**User Story:** As a maintainer, I want a reproducible pre-ingested store, so that the service starts without ingestion or secrets.

#### Acceptance Criteria

1. THE `backend/tools/build_demo_store.py` script SHALL clone the Demo_Repo, verify that HEAD equals the pinned SHA, and ingest it with the existing pipeline into `DEMO_STORE_DIR`.
2. WHEN ingestion finishes, THE script SHALL write the Manifest and SHALL verify it against the store.
3. WHEN the Demo_Service starts, THE Demo_Service SHALL validate the Manifest against the Demo_Store and SHALL fail closed on any mismatch.
4. THE build SHALL pre-download the ONNX embedding model into a controlled cache directory, and the runtime SHALL read the model from it.
5. THE build SHALL use no API key.

### Requirement 105: Container and Same-Origin Serving

**User Story:** As a maintainer, I want one container serving UI and API, so that cookies and relative fetches work unchanged.

#### Acceptance Criteria

1. THE `Dockerfile` SHALL build in three stages: a node:22 frontend build with `npm ci && npm run build`, a python:3.12-slim stage with git, pinned runtime requirements, the model download and `build_demo_store`, and a runtime stage with a non-root user and explicit writable directories.
2. THE `backend/requirements-runtime.txt` file SHALL pin the installed versions and SHALL contain no test dependency.
3. THE `.dockerignore` file SHALL exclude `.env*`, `backend/.env`, `chroma_data`, `node_modules`, `.venv`, `site/`, scratch, recordings, results, `.hypothesis`, `.pytest_cache`, `dist` and test artifacts.
4. THE container start command SHALL run `uvicorn serve:app --host 0.0.0.0 --port ${PORT} --workers 1`.
5. THE Root_App SHALL provide `GET /api/healthz` that returns ready or not-ready and no secret.
6. THE Root_App SHALL mount the existing app at `/api` and SHALL keep its startup behaviour with no lifespan lost.
7. THE Root_App SHALL serve `frontend/dist` with an SPA fallback for non-`/api` GET paths only.
8. IF a request path under `/api` matches no route, THEN THE Root_App SHALL return a JSON 404 and not HTML.
9. THE local development workflow with `main:app` and the Vite proxy SHALL remain unchanged.

### Requirement 106: Minimal Hosted UX

**User Story:** As a judge, I want a simple login and a ready repository, so that I can ask questions at once.

#### Acceptance Criteria

1. WHEN the frontend starts, THE Frontend SHALL call `/api/demo/status`.
2. WHILE the status reports demo mode and no authentication, THE Frontend SHALL show a password screen in GitKin style.
3. WHILE the status reports an authenticated demo session, THE Frontend SHALL select the Demo_Repo, show the note "Preloaded demo repository: pallets/itsdangerous", hide the ingest, change-repository and delete controls, and link to the local edition README.
4. WHILE the service is starting or a request is pending, THE Frontend SHALL show cold-start and loading messages.
5. WHEN the API returns 429 or 503, THE Frontend SHALL show a quota message or a busy message respectively.
6. IF the status call returns 404 or `demo:false`, THEN THE Frontend SHALL behave as at baseline and the existing frontend tests SHALL pass.

### Requirement 107: Render Configuration and Documentation

**User Story:** As a maintainer, I want exact deployment steps, so that I can deploy without guessing.

#### Acceptance Criteria

1. THE `render.yaml` file SHALL declare plan free, runtime docker, `healthCheckPath /api/healthz`, environment variable names only, `sync: false` for every secret, no disk and no paid add-on.
2. THE `DEPLOY_RENDER.md` file SHALL list the dashboard steps, the environment variable names, the Demo_Repo source, license and SHA, the security model, the limits and the cold-start note.
3. THE project SHALL NOT configure uptime pings.

### Requirement 108: Phase 17 Verification

**User Story:** As a maintainer, I want evidence for each guard, so that I can deploy with confidence.

#### Acceptance Criteria

1. THE Gate_A tests SHALL cover 401 on every Protected_Route, 403 for ingest and delete, 404 for a disallowed repo, 404 for a cross-session turn, 413 for oversize audio and body, 429 with Retry-After, spoofed headers not bypassing session limits, fail-closed on missing configuration, and a scan of the built frontend bundle for secrets and the password.
2. THE Gate_B run SHALL execute the full backend pytest (baseline 565), the frontend `npm test` (baseline 362) and build, and local-mode ingest and delete.
3. WHERE Docker is unavailable, THE Gate_C run SHALL run natively with a labelled mock provider and SHALL measure RSS with psutil for idle, the first query, 10 sequential queries, 3 concurrent queries, one mocked STT and one TTS.
4. THE Gate_C report SHALL state the measured values, SHALL state that no CPU cap applied and that the container gate is deferred to Render.
5. THE Gate_C run SHALL make at most 4 real questions and 1 real voice round trip, covering verified citations, one multi-commit question and one real STT.
6. THE `tools/verify_hosted.py <url>` script SHALL run the security probes and 2 real questions with the password read from an environment variable.
7. THE Gate_D SHALL stay pending until the maintainer deploys, and site integration SHALL NOT happen in this phase.
8. THE release tooling SHALL create one local git commit with no push.

### Requirement 109: Phase 17 Release Integration

**User Story:** As a maintainer, I want the deployed demo verified and the site and docs updated, so that judges reach a working, accurately described product.

#### Acceptance Criteria

1. WHEN the unauthenticated Gate_D probes run against https://gitkin-demo.onrender.com, THE verify_hosted script SHALL check healthz, `/demo/status`, 401 on every Protected_Route, one wrong-password 401, a 403 for a mismatched Origin, a JSON 404, security headers, and cold and warm latency.
2. THE Gate_D report SHALL separate hosted measurements, native Gate_C measurements and the maintainer's manual checks, and SHALL list the pending Render dashboard checks for memory, secret-free logs and restart count.
3. THE authenticated Gate_D probes SHALL run only in the maintainer's terminal with the password supplied through a process-scoped environment variable.
4. WHEN the marketing site is built, THE deploy-site workflow SHALL set `VITE_APP_URL` to https://gitkin-demo.onrender.com and `VITE_APP_HOSTED` to true.
5. THE marketing site copy SHALL describe the protected hosted demo, the preloaded pallets/itsdangerous repository, password access, the possible cold start and the local edition, with no local-install-only claim.
6. WHEN the site is built with the hosted values, every Launch link SHALL resolve to the hosted URL.
7. THE release documents SHALL state the deployed URLs, the verified state, the test counts and the limitations, including that a hosting question identified Azure Pipelines as CI without distinguishing CI from application hosting.
8. THE gallery script SHALL read the password from the environment and SHALL save 7 PNG files at a 3:2 ratio, each under 5 MB, to a git-ignored folder outside the source tree.
9. THE release documents SHALL include a manual capture checklist as a fallback to the gallery script.
10. THE release tooling SHALL run a staged secret scan and create local git commits with no push.

## Phase 18: Mobile responsiveness of the marketing site (site/ only)

### Introduction

Phase 18 improves how the marketing site looks and behaves on phones. The desktop experience is approved and stays unchanged. Only `site/`, its tests and this spec may change. `frontend/`, `backend/`, dependencies and build or deploy configuration are untouched. Mobile already has its own path: `site/src/lib/tier.ts` gives a width under 768 px the mobile tier (900 particles, `pointer: false`, so the cursor field and tilt are off on touch screens), `site/src/scenes/plan.ts` uses `WIDE_QUERY = "(min-width: 901px)"` so narrow screens get unpinned scrubbed reveals and no Chapter 04 overlay, and mobile CSS sits in the existing `@media (max-width: 900px)` and `(max-width: 520px)` blocks of `site/src/styles/{base,scenes,sections}.css`. An earlier audit found a likely defect in the narrow branch of `groupLayout` in `site/src/engine/viewLayout.ts`: for an aspect under 1.15 the vertical scale is about 1.7 times the horizontal scale on a portrait phone, so formations are stretched and sit directly behind the text. The implementing task verifies this before changing anything. The target device is a Motorola Edge 50 Fusion (about 412x915 CSS px, high DPR).

### Glossary (Phase 18)

- **Site**: the marketing site in `site/`.
- **Group_Layout**: the function `groupLayout(aspect)` in `site/src/engine/viewLayout.ts` that returns the formation scale (`sx`, `sy`, `sz`) and the horizontal offset `ox`.
- **Narrow_Branch**: the code path of Group_Layout taken when `aspect < 1.15`.
- **Wide_Branch**: the code path of Group_Layout taken when `aspect >= 1.15`, used by the 1366x768 and 1920x1080 desktop viewports.
- **Formation_Box**: the screen rectangle returned by `formationScreenBox(width, height)`.
- **Mobile_Viewport**: one of 360x800, 393x873, 412x915 and 430x932 CSS px.
- **Desktop_Viewport**: one of 1366x768 and 1920x1080 CSS px.
- **Tap_Target**: an interactive element a visitor presses with a finger: the nav toggle, nav links, the Launch GitKin links, Discover the experience, the footer links and the Data & Privacy summary.

### Requirement 110: Mobile Responsiveness of the Marketing Site

**User Story:** As a visitor on a phone, I want the Site to frame its particle formations, fit the screen and respond to touch, so that I can read and use every section without zooming or sideways scrolling.

#### Acceptance Criteria

1. WHILE the viewport aspect is under 1.15, THE Group_Layout SHALL return a uniform scale (`sy / sx` equal to 1) derived from the smaller of the horizontal and vertical half-extents, so that no formation is stretched vertically.
2. WHILE the viewport aspect is under 1.15, THE Formation_Box SHALL lie fully inside the viewport and SHALL be horizontally centred.
3. WHILE the viewport aspect is under 1.15, THE Site SHALL compose the formations so that chapter text remains readable over them, judged from the screenshots at each Mobile_Viewport.
4. WHILE the viewport aspect is 1.15 or greater, THE Group_Layout SHALL return exactly the values it returned before Phase 18, and all Desktop_Viewport numbers SHALL stay unchanged.
5. WHEN the Site is loaded at a Mobile_Viewport, THE document `scrollWidth` SHALL equal the viewport width.
6. THE Site SHALL show no overlapping text or controls at any Mobile_Viewport.
7. THE Site SHALL give each Tap_Target that is at least 44 by 44 CSS px on desktop, or whose existing design specifies that size, at least 44 by 44 CSS px at each Mobile_Viewport.
8. THE Site SHALL keep the five cinematic chapters, Meet Kin, How it works, Features, the engineering section, Built with Kiro, the final call to action and the footer present and reachable at each Mobile_Viewport.
9. WHERE the device tier renders WebGL, THE Site SHALL keep the particle formations morphing between chapters at each Mobile_Viewport.
10. THE Site SHALL rely on no cursor-dependent effect for touch devices and SHALL keep the existing mobile tier with `pointer: false`.
11. THE Site SHALL show no content that is reachable only by hover.
12. THE Site SHALL keep the existing hosted URL on every Launch GitKin link, and every navigation and anchor link SHALL keep working at each Mobile_Viewport.
13. THE Phase 18 changes SHALL be confined to the Narrow_Branch of `site/src/engine/viewLayout.ts`, the existing `max-width: 900px` and `max-width: 520px` CSS blocks, and new CSS rules scoped strictly to those widths.
14. THE Phase 18 changes SHALL leave desktop CSS rules, desktop animation code, dependencies, `frontend/`, `backend/` and build or deploy configuration unchanged.
15. THE verification SHALL include before and after screenshots at the four Mobile_Viewports and the two Desktop_Viewports, the existing `npm test` in `site/`, the existing `npm run test:e2e` in `site/`, and `npm run build` in `site/` (which includes `tsc --noEmit`).
16. THE verification SHALL include a pixel comparison of the Desktop_Viewport screenshots before and after, and the comparison SHALL show no difference.
17. THE verification report SHALL state that browser emulation is not equivalent to testing on a physical device.
18. IF a meaningful mobile improvement requires an architectural change or any change to a desktop code path, THEN THE implementer SHALL leave that change unmade and SHALL report it.