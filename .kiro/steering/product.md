## GitKin Product

GitKin lets a user question a Git repository's history by voice or text. Tagline: "Your codebase. Your companion." The first-person answerer is the Kin persona, the voice of GitKin. Never show the old name "NecroCommit" in user-visible copy.

### Brand palette
- Accent: lavender `#A18AE2`
- Background: obsidian `#0D0B14`
- Wordmark: "Git" filled `#F5F5F7`; "K" filled with a vertical linear gradient from `#EEEAF7` to `#9478D9`
- No glow, neon, drop shadow, metallic effect, `filter`, or vertical divider on brand elements
- Keep contrast high. The logo renders only on dark surfaces.

### Non-negotiables
- **Per-repo isolation.** Each repository has its own ChromaDB collection. Retrieval, citation checks and commit lookups see only the active repository.
- **Evidence contract.** Every claim cites retrieved commits with a verbatim quote. The server verifies SHAs, quotes and numbers, drops what fails, and refuses when nothing survives. Order never implies causation.
- **No committed secrets.** `GROQ_API_KEY` lives in `backend/.env`, which is git-ignored. Never print or commit keys. Credentials in commit text are redacted.
- **Never touch `backend/chroma_data/`.** Do not edit, delete or rename it, or any collection name.
- **Persistent identifiers stay.** Routes, response fields, headers (`X-Transcript` and the rest), env var names and `repo_id` logic do not change with branding.

### Data disclosure (keep the README accurate)
- Embeddings are local (ChromaDB all-MiniLM-L6-v2 ONNX). Nothing is sent for embeddings.
- Groq receives the recorded audio (Whisper), the question text and the retrieved commit or diff excerpts (LLM).
- If the optional LLM fallback is configured (`LLM_FALLBACK_*`), that provider receives the same system prompt, question text and retrieved commit or diff excerpts as Groq, only after a transient Groq error. It never receives audio. Its output goes through the same evidence verifier.
- edge-tts sends answer text to Microsoft's Edge online TTS service.
- `REPO_ALLOWED_ROOTS` optionally restricts which folders `/ingest` may read.
- Conversation history (Phase 14) lives only in this browser's `localStorage` under `gitkin.history.v1`. It holds repository-derived text (questions, answers, commit subjects and excerpts) and no credentials, does not sync across devices and is never sent to any provider. Deleting a conversation removes only that browser copy, never the repository or the index. The Voice replies preference is `gitkin.prefs.voiceReplies`.

### Wordmark colours (Phase 8)
- G lavender `#A18AE2`; K vertical gradient `#EEEAF7` to `#9478D9`; "Git" white `#F5F5F7`; "Kin" lavender `#A18AE2`. The Phase 5 G and K path geometry is unchanged and has not been checked against the approved artwork.
- Secondary text keeps at least 4.5:1 contrast. Animations are disabled under `prefers-reduced-motion`.

### Provider resilience disclosure
- A shared cooldown skips a provider after a transient failure. When both providers fail, the API returns one 429 or 503 with the soonest Retry-After. Telemetry logs contain no keys, prompts or commit text.

### Phase 9 disclosure
- The Gemini fallback has never produced a live verified answer. Keep it off by default and say so wherever it is described. The engine returns a clean 429 or 503 with Retry-After when providers fail, and never fabricates an answer.
- Provider resilience: the token-window preflight, circuit breaker and hinted cooldowns are described in the README. A hinted 429 uses exactly the provider's hint.
- Token results are measured on 8 questions: prompt tokens -25.9%. `LLM_REASONING_EFFORT=low` saves tokens but cost citation recall in one run, so it is not the default. The 35 to 50% simple-question target was not fully met.
- Phase 9 live runs are single samples on one machine and day. Do not present them as guarantees.

### Phase 11 disclosure (free provider chain)
- When `LLM_PROVIDERS` is set, Cloudflare Workers AI (and Groq `gpt-oss-20b`) receive the same system prompt, question text and retrieved commit or diff excerpts as Groq `gpt-oss-120b`, only when an earlier provider is throttled or unavailable. No provider other than Groq ever receives audio. All provider output goes through the same evidence verifier, and a verifier refusal is final.
- SambaNova (402 payment required) and OpenRouter (no free gpt-oss model) were rejected and are never part of the chain. Gemini stays off and has never produced a live verified answer. Free tiers only: no billing, no paid credits. Free limits differ per provider and can change.
- Results are single samples on one machine and day: acceptance 10 of 10 after one re-run, sustained 22/22, judge sessions 16/18 = 0.889. Cloudflare is slower (p50 about 9 s). Do not present these as guarantees.
- Logs never contain keys, base URLs, the Cloudflare account ID, prompts or commit text. The optional answer cache is off by default and stores only fully verified answers.

### Phase 17 disclosure (hosted demo mode)
- The hosted demo is opt-in (`DEMO_MODE=1`), password-protected and preloaded with one public repository (pallets/itsdangerous at the pinned SHA, BSD-3-Clause). It is deployed at https://gitkin-demo.onrender.com (Render Free, commit `002e48c`; marketing site https://tuxhar01.github.io/gitkin/, update `291d81d` local and not yet pushed or deployed). Gate D: unauthenticated probes 16/16 and maintainer manual checks passed; the authenticated verifier run and the Render dashboard checks (memory, logs, restarts, cold start) are pending. Known limitation: semantic grounding (a hosting question named Azure Pipelines as CI without separating CI from application hosting). Say so wherever it is described.
- It sends the same data to providers as the local edition: Groq gets audio (Whisper), question text and retrieved excerpts; Cloudflare Workers AI and Groq `gpt-oss-20b` get the same prompt and excerpts only when an earlier provider is throttled, never audio; edge-tts sends answer text to Microsoft. Embeddings stay local.
- Conversation history stays in the visitor's browser. The password never goes in the repository, the README or the public Devpost text; it goes only in the private Devpost testing instructions. The demo URL is public and appears in the README and SUBMISSION.md (maintainer decision at task 109).
- Limits and counters are in memory and reset on restart. Gates A to C and the hosted Gate D probes are single runs, not guarantees. Test counts at release: backend 699, frontend 372 in 37 files, e2e audio 6, site 59 unit and 111 Playwright.
