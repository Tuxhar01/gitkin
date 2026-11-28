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
