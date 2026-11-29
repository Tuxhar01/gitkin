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
