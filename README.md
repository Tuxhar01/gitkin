<div align="center">

# GitKin
### The Living Memory of Code

**Your codebase has a memory. Talk to it.**

[![License: MIT](https://img.shields.io/badge/license-MIT-A18AE2)](LICENSE)
[![Built with Kiro](https://img.shields.io/badge/built%20with-Kiro-A18AE2)](https://kiro.dev)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688)
![React 18](https://img.shields.io/badge/React%2018-TypeScript-61DAFB)

[Watch Demo](https://youtu.be/dV5XRQmoYYg) · [Website](https://tuxhar01.github.io/gitkin/) · [Hosted demo](https://gitkin-demo.onrender.com/) · [Devpost](https://devpost.com/software/gitkin)

<img src="docs/screenshots/readme/site-hero.jpg" alt="The GitKin website hero: The Living Memory of Code" width="900">

</div>

## 👋 Meet GitKin

Every repository is a record of decisions. The code tells you what it does today; the reasons live in thousands of commit messages and diffs that nobody has time to read. That is why an unfamiliar codebase is slow to learn, and why "why is this here?" so often ends with a shrug and a `git blame` that points at someone who left two years ago.

GitKin makes that history conversational. You ask a question by voice or by typing, and Kin, the voice of GitKin, answers from the commits themselves. Every claim that reaches you carries a commit reference and a verbatim quote, and the server checks those quotes before the answer is shown or spoken. When the history doesn't say, Kin says that too.

It is built for engineers who inherit legacy code, maintainers onboarding contributors, and reviewers who want to know how a feature got to where it is.

Editors and assistants such as GitLens and GitHub Copilot already explain commits, and several open-source projects search Git history with AI. Among the tools I reviewed, GitKin is the one that documents checking every generated claim's quote, SHA and numbers against the cited commit before showing it, and it pairs that with spoken answers. The others have real advantages too: deeper editor integration, pull-request and issue context, and fully offline operation. The [competitive analysis](docs/COMPETITIVE_ANALYSIS.md) compares them side by side, with sources.

## ✨ Capabilities

<img src="docs/screenshots/readme/voice-investigation.jpg" alt="A voice question answered by Kin, citing three commits, with the historical timeline below" width="900">

- **Voice and text investigations.** Press the mic or type. Speech is transcribed by Whisper, and Kin can read its answer back in a natural voice, with Stop, Replay and a Voice replies switch.
- **Multi-commit historical reasoning.** Questions like "how did X evolve?" pull in related commits, so one answer can connect an introduction, a later change and a removal, as in the screenshot above.
- **Historical timelines.** The commits behind an answer appear in date order with stage badges (`introduced`, `modified`, `removed` and others) and a standing note that order alone does not mean one change caused another.
- **Commit Forensics.** Any citation opens the full commit: SHA, author, date, message and diff, with the exact lines Kin quoted highlighted.
- **Deterministic evidence verification.** The model must return structured claims. The server then checks every cited SHA, quote and number against the retrieved commits, drops what fails, and refuses when nothing survives.
- **Documented, Inferred and Unknown.** Each claim says whether the commit states it outright or whether it was reasoned from the evidence. Gaps are listed as unknowns instead of being filled in.
- **Repository-specific conversation history.** Conversations are saved per repository in your browser, with rename, delete and a "Repository has changed" notice when an old answer may be out of date.
- **Provider resilience.** An ordered chain of free model providers with per-provider health, cooldowns and a request deadline. When every provider is busy you get one clear 429 or 503 with `Retry-After`, never a made-up answer.

<table>
<tr>
<td width="56%"><img src="docs/screenshots/readme/commit-forensics.jpg" alt="Commit Forensics drawer for d79c74a with the quoted diff line highlighted"></td>
<td width="44%"><img src="docs/screenshots/readme/typed-investigation.jpg" alt="A typed question about JSONWebSignatureSerializer answered with two documented citations"><br><br><img src="docs/screenshots/readme/history-panel.jpg" alt="Saved conversations panel for the active repository"></td>
</tr>
<tr>
<td><sub>Commit Forensics on <code>d79c74a</code>: the quoted line is highlighted in the diff.</sub></td>
<td><sub>A typed investigation, and saved conversations for the repository.</sub></td>
</tr>
</table>

<sub>All screenshots are from a real session with the hosted demo, not mocked fixtures.</sub>

## 🎬 Try GitKin

**Hosted demo:** [gitkin-demo.onrender.com](https://gitkin-demo.onrender.com/) runs one preloaded repository, [pallets/itsdangerous](https://github.com/pallets/itsdangerous) (677 commits, BSD-3-Clause, pinned at `672971d`).

- **Password protected.** The judge password is shared in the Devpost testing instructions, never in this repository.
- **Cold start.** It runs on Render's free tier, so the first visit after a quiet spell takes about a minute while the instance wakes ("Waking up the demo…").
- **Hosted restrictions.** Visitors can't ingest their own repositories, turns belong to the session that created them, and per-session and daily quotas keep the free provider allowances alive. Counters reset when the instance restarts.

Two questions that show it at its best:

> **How did fallback signer support evolve over time?**
> Asked by voice, the answer draws on three relevant commits: the fallback loop, the SHA-512 default and its later removal. It is not an exhaustive history; the [benchmark](backend/tests/eval/results/benchmark_git_vs_gitkin.md) found a fourth relevant commit that GitKin missed.

> **Why was JSONWebSignatureSerializer deprecated and removed?**
> Typed, this finds the deprecation that points to a dedicated library such as authlib, and the later commit that deleted the module. Both claims are documented.

Answers come from live models, so wording and the number of citations can vary between runs.

**Your own repositories:** the [local edition](#-getting-started) ingests any Git repository on your machine.

## 🧠 Architecture

```mermaid
flowchart LR
  Repo[("Local Git repository")] --> Ingest["Ingestion: GitPython, hunk chunks, credential redaction"]
  Ingest --> Emb["Local embeddings: all-MiniLM-L6-v2 (ONNX)"]
  Emb --> Store[("ChromaDB, one collection per repository")]

  Mic["Voice question (WebM)"] --> STT["Groq Whisper speech-to-text"]
  Typed["Typed question"] --> Retr
  STT --> Retr["Hybrid retrieval: vector + BM25, rank fusion"]
  Store --> Retr

  Retr --> Router["Provider router: health, cooldowns, deadline"]
  Router --> LLM["Structured JSON claims: Groq gpt-oss-120b, Cloudflare gpt-oss-120b, Groq gpt-oss-20b"]
  LLM --> Verify["Evidence verifier: SHAs, quotes, numbers"]

  Verify --> UI["Answer, citations, timeline, Forensics"]
  Verify --> TTS["edge-tts voice"] --> Player["Streamed audio in the browser"]
```

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, FastAPI, pydantic-settings, GitPython |
| Retrieval | ChromaDB (local persistent store), local MiniLM embeddings, BM25, reciprocal-rank fusion |
| Reasoning | `openai/gpt-oss-120b` through Groq's OpenAI-compatible API; optional free chain with Cloudflare Workers AI and Groq `gpt-oss-20b` |
| Speech | Groq Whisper `whisper-large-v3-turbo` in, edge-tts (`en-GB-RyanNeural`) out |
| Frontend | React 18, Vite 8, TypeScript, plain CSS |
| Website | Vanilla TypeScript, Vite, GSAP ScrollTrigger, three.js |
| Hosting | One Docker service on Render (UI and API on one origin); the website on GitHub Pages |

The full API, configuration reference and retrieval internals are in [docs/ENGINEERING.md](docs/ENGINEERING.md).

## 🔍 Evidence over assumptions

Language models are fluent. Fluent is not the same as right, so GitKin treats the model's output as a set of claims to check rather than an answer to trust.

- **The contract.** The model must return claims, each citing the retrieved commits it relies on, with a verbatim quote and a basis (`documented` or `inferred`).
- **The check.** The server drops any claim whose commit was not retrieved, whose quote does not appear in that commit, or whose numbers and identifiers are not in the evidence. Undocumented causes are downgraded to inferred. If nothing survives, Kin refuses, and that refusal is final; it never retries a different model until something agrees.
- **Inspectable citations.** Every citation opens Commit Forensics, so you can read the evidence yourself instead of taking Kin's word for it.
- **Honest uncertainty.** Asked why itsdangerous added a Redis-backed session store, Kin answers that the commits it was shown don't say. It doesn't invent a reason.

What the check does **not** do: quote verification proves the quoted text exists in the cited commit. It does not prove the answer is semantically right or fits the question's intent. A real, correctly quoted commit can still be the wrong evidence for a question, and the [known limitations](#known-limitations) include one such case.

**Order is not cause.** The timeline shows when commits happened. A later commit following an earlier one doesn't mean the first caused it, so a causal claim stays `inferred` unless the later commit's own message names the cause.

## 📊 Engineering validation

Each result below is a single run on one machine and day unless stated otherwise. They're evidence, not guarantees; follow the links for the full reports and caveats.

**Retrieval, before and after** (deterministic, no model calls, 20 questions with known gold commits; baseline `d08480b` vs `a3f9ba1`), from [phase6_local_comparison.md](backend/tests/eval/results/phase6_local_comparison.md):

| Metric | Baseline | After |
|---|---|---|
| Recall@k | 0.562 | 1.0 |
| Hit@k | 0.75 | 1.0 |
| Full gold coverage | 0.4 | 1.0 |
| Evolution-question recall | 0.25 | 1.0 |
| Retrieved share from another repository | 0.008 | 0.0 |
| MRR | 0.574 | 0.569 (flat) |

A partial live comparison on 8 of the 24 questions raised citation gold precision from 0.595 to 0.857 with no unsupported claims. With n = 8 one question moves a rate a lot, so read it as directional ([phase6_live_comparison.md](backend/tests/eval/results/phase6_live_comparison.md)).

**Free provider chain, live** (Phase 11, fixture repositories, fresh app per session):

| Run | Result | Evidence |
|---|---|---|
| Sustained session, no pacing | 22 of 22 handled: 18 verified answers, 4 correct refusals; latency p50 4.9 s, p95 23.4 s | [phase11_sustained_chain.md](backend/tests/eval/results/phase11_sustained_chain.md) |
| Judge-like sessions (three fresh sessions) | 16 of 18 (0.889); one wrong refusal and one 429 when all three providers were throttled | [phase11_judge_sessions.md](backend/tests/eval/results/phase11_judge_sessions.md), [b2b3](backend/tests/eval/results/phase11_judge_sessions_b2b3.md) |
| Failover acceptance scenarios | 10 of 10 after one re-run of a scenario that hit a genuine 429 | [phase11_chain_acceptance.md](backend/tests/eval/results/phase11_chain_acceptance.md) |

**Real repository** (pallets/itsdangerous, 677 commits, ingested in 468 s with local embeddings), from [phase8_real_repo.md](backend/tests/eval/results/phase8_real_repo.md): 4 of 4 answerable questions judged correct by hand, plus 1 correct refusal for a question the history can't answer. Every cited SHA resolved with `git cat-file`, and all 7 verified quotes appeared in `git show` of the cited commit.

**Hosted demo** (2026-12-04): 16 of 16 unauthenticated checks passed against the deployed service, covering health, 401 on every protected route, wrong-password 401, cross-origin 403, security headers and no key material in the bundle ([phase17_gate_d.md](backend/tests/eval/results/phase17_gate_d.md)). Native security and regression gates are in [phase17_gates.md](backend/tests/eval/results/phase17_gates.md). The scripted authenticated run is still pending; signed-in checks so far were done by hand.

**Git vs GitKin benchmark** (2026-12-04, one run), from [benchmark_git_vs_gitkin.md](backend/tests/eval/results/benchmark_git_vs_gitkin.md):
- **Questions:** six on the pinned 677-commit repository, covering evolution, introduction, removal, cross-commit reasoning, documented rationale and insufficient evidence.
- **Outcomes:** three fully correct, including one correct refusal; one mostly correct; two incomplete.
- **Coverage:** 7 of 11 reference commits retrieved across the five answerable questions.
- **Latency:** median response time 6.1 s, after a one-off 476 s index.
- **Failover:** one upstream Cloudflare timeout, recovered by the provider chain.
- **Claims:** no unsupported claims found in the review, and one imprecise claim, a code change attributed to a docs commit.

The conventional Git baseline was run by an AI agent with `git log`, `git show` and pickaxe search, not by people. It is not a human study and doesn't establish a productivity gain. It mostly shows what a manual investigation involves, including four false-positive "redis" matches that turned out to be the word "Redistribution" in license text. Reference answers, raw output and every git command are kept next to the report.

**Regression tests** (current):

| Suite | Result | Scope |
|---|---|---|
| Backend `pytest` (deterministic, mocked providers) | 699 passed | re-run 2026-12-04 |
| Frontend `vitest` | 372 passed in 37 files | re-run 2026-12-04 |
| Website unit tests (`vitest`) | 61 passed | 2026-12-04, includes the local Phase 18 mobile changes |
| Website Playwright | 111 passed | 2026-12-04, includes the local Phase 18 mobile changes |
| Frontend Chromium audio (`test:e2e`) and UI checks (`test:ui`) | 6 and 110 passed | Phase 17 release run |

## 🛠️ Built with Kiro

I built GitKin solo, and Kiro was the engineering environment from the first requirement to the release checklist. Not a code autocomplete: a spec-driven agent that worked from written requirements and had to prove its work.

- **Requirements first.** [`requirements.md`](.kiro/specs/necrocommit/requirements.md) holds the numbered EARS-style requirements, written before the code for each phase. The evidence contract, provider integrity rules and hosted security limits all started there. Requirement 62, for example, says a verifier refusal is final and must not trigger a call to another provider.
- **Design and correctness properties.** [`design.md`](.kiro/specs/necrocommit/design.md) turns the requirements into architecture and formal properties such as "every cited SHA exists in the store". Those properties became property-based tests.
- **Implementation tasks.** [`tasks.md`](.kiro/specs/necrocommit/tasks.md) is the dependency-ordered plan. Kiro executed it wave by wave, delegating tasks to sub-agents, and I reviewed and redirected between phases. The [task metadata](.kiro/specs/necrocommit/tasks.meta.json) keeps the execution record.
- **Steering.** [`tech-stack.md`](.kiro/steering/tech-stack.md) kept every session on the real stack and the measured provider facts. [`product.md`](.kiro/steering/product.md) kept the brand rules, the data disclosure and the non-negotiables (per-repository isolation, the evidence contract, no committed secrets) in front of the agent at all times.
- **Credential-scanning hook.** [`security-check.json`](.kiro/hooks/security-check.json) runs [`secret_scan.py`](.kiro/hooks/secret_scan.py) on every saved `.py`, `.ts`, `.tsx` or `.js` file and flags key-shaped strings before they get anywhere near a commit.
- **Property-based testing.** The design's properties are Hypothesis tests in [`backend/tests/*_props.py`](backend/tests), covering SHA round-trips, idempotent ingestion, citation grounding, prompt construction, audio passthrough and the secret scanner. The website has its own fast-check properties.
- **Iterate and verify.** Each phase ended with a measured checkpoint (evaluation runs, test counts, builds), and the documents record what failed as well as what passed. The Gemini fallback, for instance, never produced a verified answer, so it stays off and the docs say so.

**An experiment beyond code: the demo film.** I also used Kiro to produce the submission video. It wrote and ran:
- a headed-browser recorder for the interactive 3D website, with real pointer movement so the particle field reacts;
- a capture of Kin's genuine voice straight from the app's own TTS response;
- narration synthesis with word timings, used to sync the captions;
- an FFmpeg edit, followed by technical checks of the export (duration, frame rate, loudness and silence detection).

It took three versions and a lot of human creative direction on pacing, narration and framing before it was right. Kiro did the engineering; taste was still my job.

## 🚀 Getting started

**Prerequisites:** Python 3.11+ (tested on 3.12), Node.js 20.19+ or 22.12+ (required by Vite 8), Git, and a free Groq API key from [console.groq.com/keys](https://console.groq.com/keys). Embeddings run locally and edge-tts needs no key. The first ingestion downloads the small embedding model (about 80 MB) once.

**1. Clone and configure**

```powershell
git clone https://github.com/Tuxhar01/gitkin.git
cd gitkin
Copy-Item .env.example backend\.env      # macOS/Linux: cp .env.example backend/.env
```

Open `backend/.env` and set `GROQ_API_KEY`. The file is git-ignored; keep it that way.

**2. Start the backend**

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1               # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

**3. Start the frontend** (in a second terminal)

```powershell
cd frontend
npm ci
npm run dev
```

Open the URL Vite prints (usually http://localhost:5173).

**4. Ingest a repository and ask.** Enter the absolute path of a local Git repository and press **Ingest**, then press the mic or type a question. The API equivalent is `POST /api/ingest` with `{"repo_path": "<absolute path>"}`. Set `REPO_ALLOWED_ROOTS` in `backend/.env` to restrict which folders may be ingested.

**Optional: the free provider chain.** For more headroom than one provider's free tier, add to `backend/.env`:

```ini
LLM_PROVIDERS=groq_120b,cf_120b,groq_20b
CF_ACCOUNT_ID=<your Cloudflare account id>
CF_API_TOKEN=<a Workers AI token>
```

Check your keys with `python -m tools.validate_providers` from `backend/`; it prints no secrets. Leave the `LLM_FALLBACK_*` settings unset.

The commands above are the ones used on Windows (PowerShell) during development. The macOS and Linux equivalents shown are the standard ones but were not tested on those systems. Every setting is described in [`.env.example`](.env.example) and [docs/ENGINEERING.md](docs/ENGINEERING.md#1-configure-environment).

## 🔒 Privacy and security

GitKin is local-first, not offline. Know what leaves your machine before you ingest a private repository.

| Step | Where it runs | What is sent |
|---|---|---|
| Embeddings | Locally (all-MiniLM-L6-v2 ONNX through ChromaDB) | Nothing |
| Speech-to-text | Groq (Whisper) | Your recorded audio |
| Answers | Groq `gpt-oss-120b`; with the chain, Cloudflare Workers AI and Groq `gpt-oss-20b` only when an earlier provider is unavailable | The question and the retrieved commit and diff excerpts, after credential redaction. Never audio. |
| Voice | edge-tts (Microsoft's Edge online TTS service) | The answer text |

- **Repository isolation.** Each repository has its own ChromaDB collection. Retrieval, citation checks and commit lookups only ever see the active repository.
- **Credential redaction.** Keys, tokens and secret assignments found in commit text are redacted before anything is embedded, stored or sent to a provider, and again before an answer leaves the server. Instruction-like text in commits is stripped before prompting.
- **Browser-local history.** Saved conversations live in your browser's `localStorage`. They are never synced or sent to a provider.
- **Secrets.** Keys live in `backend/.env`, which is git-ignored, and logs never contain keys, provider URLs, prompts or commit text.
- **Hosted demo boundaries.** The demo uses a signed, expiring `HttpOnly` session cookie, a constant-time password check with a login throttle, an `Origin` check on state-changing requests and a fixed CSP. Only the demo repository resolves, turns are bound to their session, and quotas apply. It fails closed when misconfigured. See [DEPLOY_RENDER.md](DEPLOY_RENDER.md).

## Project structure

```text
gitkin/
├── backend/            FastAPI app: ingestion, retrieval, providers, verifier, audio, demo mode
│   ├── rag/            retrieval, prompt, evidence contract, provider chain and health
│   ├── tests/          pytest + Hypothesis suites; eval/ holds questions and result reports
│   └── tools/          provider validation and demo-store tooling
├── frontend/           React workspace (Vite, TypeScript), vitest and Playwright suites
├── site/               marketing website (three.js, GSAP), vitest and Playwright suites
├── docs/               engineering notes and screenshots
├── tools/              hosted verification script
├── .kiro/              specs, steering and hooks
├── Dockerfile, render.yaml   hosted demo build
└── .github/workflows/  website deployment to GitHub Pages
```

> **Contributor note.** GitKin started life as "NecroCommit". Some internal identifiers keep that name for continuity, such as the spec folder `.kiro/specs/necrocommit/` and property tags like `# Feature: necrocommit`. They're intentional, so please don't rename them.

## Development and testing

```powershell
cd backend;  pytest                     # 699 tests, no keys or network needed
cd frontend; npm test; npm run build    # vitest, then type-check and production build
             npm run test:e2e           # Chromium audio scenarios
             npm run test:ui            # Chromium UI checks, all API calls mocked
cd site;     npm test; npm run test:e2e; npm run build
```

More detail:
- [docs/ENGINEERING.md](docs/ENGINEERING.md): API endpoints, configuration, retrieval, provider resilience and phase reports.
- [DEPLOY_RENDER.md](DEPLOY_RENDER.md): hosted demo deployment and verification.
- [backend/tests/eval/](backend/tests/eval): the evaluation set, runners and every result report, including the [Git vs GitKin benchmark](backend/tests/eval/results/benchmark_git_vs_gitkin.md).
- [docs/COMPETITIVE_ANALYSIS.md](docs/COMPETITIVE_ANALYSIS.md): how GitKin compares with GitLens, Copilot and open-source alternatives.
- [site/README.md](site/README.md): the website.
- [SUBMISSION.md](SUBMISSION.md): the phase-by-phase submission checklist.

## Known limitations

- **Semantic grounding.** Verification checks that quotes and SHAs are real, not that they answer the question. In one hosted test, a question about hosting was answered by naming the CI system, with real citations but the wrong concept.
- **Provider quotas and latency.** Everything runs on free tiers. Groq's daily limits can be reached, Cloudflare is slower (around 9 s typical), and when every provider is throttled you get a 429 or 503 with `Retry-After` instead of an answer.
- **Hosted demo.** One fixed repository, in-memory quotas that reset on restart, a cold start after idle, and the scripted authenticated verification is still pending.
- **Retrieval coverage.** In the benchmark, introduction and cross-commit questions found only part of the relevant history (7 of 11 reference commits overall), and one answer cited a documentation commit for a code change.
- **Evaluation scope.** The results above are single samples on a small evaluation set, fixture repositories and one real repository. They are not a benchmark suite.
- **Browser audio.** Voice playback depends on the browser's MediaSource and autoplay behaviour; GitKin falls back to a buffered player, but behaviour can still vary by browser and device.
- **Website mobile update.** A mobile layout improvement (portrait particle framing) is complete and tested locally in browser emulation, but it is not deployed yet and hasn't been checked on a physical phone.
- **Fallback provider.** The optional Gemini fallback never produced a verified answer during testing and stays off.

## Roadmap

- A semantic relevance check alongside quote verification, so correct quotes from the wrong commit are caught.
- The scripted authenticated verification of the hosted demo.
- Ingesting a repository by URL in the local edition.
- A JSON turn endpoint for voice answers, replacing the size-limited metadata headers.
- A larger evaluation set across more real repositories.

## License

[MIT](LICENSE) © 2026 Tushar Kumar. The hosted demo's repository, pallets/itsdangerous, is BSD-3-Clause and ships with its license.