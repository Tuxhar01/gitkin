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
