# GitKin submission guide

Nothing here has been pushed for you. The remote `origin` is `https://github.com/Tuxhar01/gitkin.git`, the branch is `main`, and before the Phase 11 commit it was ahead of `origin/main` by 4 commits (the Phase 11 commit makes it 5). Nothing is pushed until you run `git push`.

## Pre-push checklist

- [x] Phase 17 (tasks 100 to 106): secure hosted demo mode (judge password, session cookie, quotas, session-isolated turns, pinned preloaded `pallets/itsdangerous` store, same-origin serve, Render Docker config in `Dockerfile`, `render.yaml`, `DEPLOY_RENDER.md`). Backend 698 passed, frontend 372 passed in 37 files, e2e 6 passed. Gates A, B and C recorded in `backend/tests/eval/results/phase17_gates.md` (single runs, native process, no CPU cap). (Deployed afterwards at commit `002e48c`; see the release item below.)
- [x] Phase 17 release (tasks 107 to 109): hosted Gate D (unauthenticated 16/16 plus maintainer manual checks), release documents, gallery script (`GALLERY.md`). Backend 699 passed, frontend 372 passed in 37 files, e2e audio 6, site 59 unit and 111 Playwright tests. Evidence: `backend/tests/eval/results/phase17_gate_d.md`. Single runs on one machine and day.
- [ ] **Push and deploy the site update.** Commit `291d81d` (marketing site launching the hosted demo) and the release commit are local only. Push, then confirm the `deploy-site` workflow published https://tuxhar01.github.io/gitkin/ and that its Launch links open the demo URL. Run the gallery capture only after that (`GALLERY.md`).
- [ ] **Judge access.** Demo URL: https://gitkin-demo.onrender.com (password-protected, Render Free). **Put the password only in the private Testing instructions field of the Devpost submission.** Never put it in this repository, the README or the public Devpost description. Rotate it after judging (see `DEPLOY_RENDER.md`). Tell judges the first load can take about a minute.

### Judge test script (for the private Testing instructions)

1. Open the demo URL, wait for the login screen (up to about a minute after idle), enter the password. The pallets/itsdangerous repository (677 commits) is selected for you.
2. Click 2 or 3 starter question cards (for example "How has this project changed over time?").
3. Type "How did the fallback signer evolve over time?" and read the answer. Each claim carries a citation badge, and the timeline lists the cited commits oldest first with Documented or Inferred labels.
4. Click a citation badge to open Commit Forensics. The lines the answer relied on are highlighted, separate from the full commit.
5. Use the microphone and ask a short question out loud (allow microphone access). Kin answers in a spoken voice. Stop and Replay work on any answer.

Limits to expect: 5 questions per minute and 30 per day per session, 100 questions per day overall. Questions about topics the repository does not document should be refused.

### Release state and remaining limitations

- **Verified:** automated hosted unauthenticated probes 16/16; maintainer manual hosted checks passed (login, typed and voice questions, a 4-commit answer, Forensics, Stop and Replay).
- **Pending:** authenticated `tools/verify_hosted.py` run (maintainer: `--skip-quota-burst --real-questions 1`); Render dashboard checks (memory peak against 512 MB, secret-free logs, restarts, cold start); site push and deploy; gallery capture; password rotation after judging. HSTS is not sent (optional hardening).
- **Limitation, semantic grounding:** the verifier checks SHAs, quotes and numbers, not whether an answer fits the question's concept. One hosting question identified Azure Pipelines as CI without separating CI from application hosting.
- **Other:** one fixed repository, in-memory limits that reset on restart, cold start after idle, the Gemini fallback never verified live and off.
- [x] Phase 16 (tasks 94 to 99): marketing site defect corrections in `site/` only (stage lifecycle contract, Meet Kin readability, evidence connector, anchors, CTA and footer, claim accuracy): 57 unit tests, 111 Playwright tests, build OK; app unchanged (frontend 362 passed, no frontend or backend diff against `1b17245`). Before and after screenshots in `docs/screenshots/site/p16/`. Single run on one machine, software rendering.
- [x] Phase 15 (task 93): GitKin marketing site in `site/` (vanilla TypeScript, Vite, GSAP, three.js; no backend or inference call): 44 unit tests, 33 Playwright tests, build OK; app unchanged (frontend 362 passed in 36 files, no frontend or backend diff). Open it with `cd site; npm ci; npm run dev` then http://localhost:4300 (Launch links go to http://localhost:5173 by default). Screenshots in `docs/screenshots/site/`. Single run on one machine.
- [x] Phase 14 counts (task 87, single run on one machine): backend 565 passed (unchanged), frontend 362 passed in 36 files, `npm run build` passes (JS 211.48 kB, 66.88 kB gzip, +11.0% over the 190.5 kB Phase 13 baseline), Chromium audio e2e 6 of 6, Chromium UI checks 110 of 110 (all `/api/*` mocked, no live inference). Axe reports 0 serious or critical issues on the empty, connected, conversation, history-open, drawer-open and mobile states.
- [x] Phase 12 (browser audio fix, task 77): backend 565 passed, frontend 220 passed in 22 files, `npm run build` passes. Real Chromium (Playwright, headless, ffmpeg sine-wave MP3 fixtures, no LLM calls): 6 of 6 scenarios passed (single play, consecutive plays, stop then replay, rapid double play, slow chunked stream, MediaSource removed with Blob fallback), with no appendBuffer, SourceBuffer or InvalidStateError console errors. Single run on one machine. Only Chromium was tested (not Firefox or Safari), and the harness does not exercise the full app or the real `/tts/stream`.
- [x] Final counts (task 74, Phase 11): backend 565 passed, frontend 179 passed in 18 files, `npm run build` passes (JS 186.26 kB, 59.21 kB gzip).
- [ ] `git status` is clean and `git log origin/main..main` lists only the commits you intend to publish.
- [ ] `backend/.env`, `backend/chroma_data/`, `node_modules`, `dist`, `.hypothesis`, `.pytest_cache`, `__pycache__` and `*.partial.json` are not staged.
- [ ] Re-run the secret scan on the files in the push, including `gsk_`, `AIza`, `org_`, `sk-or-` and your Cloudflare Account ID and token. None may appear in a tracked file or result file.
- [ ] Check the OpenRouter billing page (https://openrouter.ai/settings/credits and the activity page). The first Phase 11 validation run called a zero-price-listed non-text model and the key's usage counter showed 0.04. The guard now prevents that, but confirm no charge appeared, or revoke the key.
- [ ] Rotate keys you are unsure about (Groq, Cloudflare token, SambaNova, OpenRouter, Gemini).
- [x] Earlier final counts (task 67, Phase 10): backend 455 passed, frontend 179 passed in 18 files, `npm run build` passes.
- [x] `LICENSE` (MIT, 2026) and `.kiro` are tracked. `backend/.env`, `backend/chroma_data`, `node_modules`, `dist`, `.hypothesis` and `.pytest_cache` are ignored and untracked.
- [x] Secret scan of the staged files clean (task 67).

Earlier checks (Phase 6):

Evidence files are in `backend/tests/eval/results/`.

- [x] Backend tests (Phase 6 figure, superseded by the Phase 8 counts above): 221 passed, 0 failed, 0 warnings in 224 s on the dev machine. A clean clone at `a3f9ba1` also passed 206 (214.55 s, one pytest-asyncio deprecation warning).
- [x] Frontend tests (Phase 6 figure): 105 passed in 15 files. `npm run build` passes (JS bundle 184.70 kB, 58.72 kB gzip).
- [x] Clean install: `pip install -r requirements.txt` (about 283 s, Python 3.12.4) and `npm ci` (Node 22.17.0, 0 vulnerabilities) both work.
- [x] Missing key: with no `GROQ_API_KEY`, startup exits 1 with "Missing or invalid configuration field: GROQ_API_KEY: Field required".
- [x] No secrets in tracked files or git history. `.env`, `chroma_data`, `node_modules`, `dist`, `.hypothesis` and `.vscode` are ignored. `.kiro` and `LICENSE` are tracked. Evidence: `phase6_audit.md`.
- [x] Local evaluation against the baseline: `phase6_local_comparison.md`.
- [x] Live evaluation: PARTIAL, 8 of 24 questions. Evidence: `phase6_live_comparison.md`. The other 16 were not re-run.
- [x] README results, setup notes and the "Data & external services" disclosure updated (task 35).

## Phase 8 results

- Groq, 8-question subset vs Phase 6: citation recall 0.679 to 0.75, fact recall 0.821 to 0.964, precision 0.857 and refusal accuracy 1.0 unchanged. Evidence: `phase8_provider_compare.md`.
- Real repository (pallets/itsdangerous `672971d`): 677 commits, 2,004 chunks, 468 s ingest, 5 questions, every cited SHA real, all 7 quotes found in `git show`. Evidence: `phase8_real_repo.md`.
- Gemini fallback: NOT verified live. `gemini-3.8-flash` returned 503 or timed out in every call. A sweep of `gemini-2.5-flash` (404), `gemini-flash-latest` (timeout) and `gemini-2.5-flash-lite` (404) found no working model. Failover is covered only by stubbed tests. Evidence: `phase8_fallback_validation.md`.
- Fallback-model recommendation: no tested model passed, so none is recommended yet. Re-run `python -m tools.validate_fallback --model <id>` when the provider recovers and set `LLM_FALLBACK_MODEL=<id>` in your own `backend/.env` only if it passes.
- Unverified logo geometry: the G and K paths are the Phase 5 drawing recoloured. They were not checked against the approved artwork.
- Dev servers were not run, so manual UI checks were replaced by automated DOM, accessibility and contrast tests.
- Counts (Phase 8 checkpoint, superseded by the Phase 9 counts below): backend 308 passed, frontend 179 passed in 18 files.

## Phase 9 results

Evidence: `backend/tests/eval/results/phase9_*`. All live numbers are single samples on one machine and one day.

- **Counts (final checkpoint):** backend 455 passed, frontend 179 passed in 18 files, `npm run build` passes (JS 186.26 kB, 59.21 kB gzip, CSS 33.48 kB, 7.50 kB gzip). The frontend was not changed.
- **Gemini:** still not verified live. Roughly 30 or more calls across Phase 8 and 9 returned 503 UNAVAILABLE ("high demand") or timed out. Two isolated minimal calls returned 200 (`phase9_gemini_diagnosis.md`). No native adapter was built. The engine fails safely: circuit breaker, no fabricated answer, clean 429 or 503 with Retry-After.
- **Tokens (8 questions, live Groq):** prompt tokens 30,567 to 22,648 (-25.9%). With `LLM_REASONING_EFFORT=low`, total tokens 35,797 to 24,733 (-30.9%). Quality, effort unset: precision 0.929, recall 0.929, fact recall 1.0. Low: 0.857, 0.75, 1.0. Phase 8: 0.857, 0.75, 0.964. The 35 to 50% simple-question target was not fully met on prompt tokens alone. Evidence: `phase9_before_after.md`.
- **Sustained sessions (21-question plan, three runs):** 12/21 success before the fixes, 10/18 after task 60 (with Gemini failing), 14/18 Groq-only after task 62. Defects found and fixed: stale token window and routing to a failing fallback (task 60), breaker overriding a 1 s Retry-After (task 62), a per-minute 429 treated as a daily limit with a 1,296 s cooldown (task 64). Task 64 was verified offline and then live by the injected 429 in the release check below. Evidence: `phase9_sustained_compare.md`.
- **Limits:** the forced failover has never succeeded live because Gemini never answered. The Groq-only run stopped at 18 of 21 questions because of the task 64 defect. One answerable question (q22) was refused by the verifier in two sessions and was not investigated. The "Requested 6144" token accounting is only partly explained (`phase9_quota_accounting.md`), so no `LLM_MAX_OUTPUT_TOKENS` value is recommended.

## Release check (task 66)

Evidence: `backend/tests/eval/results/release_check.md`. One Groq-only session on one machine and day, not a guarantee.

- 9 of 9 genuine questions returned HTTP 200 (including one voice question and one cross-repo isolation check). 2 correct refusals, 1 claim dropped by the verifier, 0 fabricated or cross-repo citations.
- Injected TPM 429: classified `rate_limited`, 12 s cooldown, an immediate local 429 with `Retry-After: 12` and no provider call, recovery 19.25 s later.
- 32,690 Groq tokens. The Groq SDK silently retried real TPM 429s on some questions and none reached the user.
- Limitation: no frontend test asserts that earlier turns persist after a failed `/rag/answer`.
- The Gemini fallback was disabled for this run and remains unverified live.

## Phase 11 results (free provider chain)

Evidence: `backend/tests/eval/results/phase11_*`. All live numbers are single samples on one machine and one day.

- **Providers:** `groq_120b` and `cf_120b` verified. `groq_20b` produced live verified answers in acceptance, but invalid structured output was seen once (judge session B2, q06) and it returned a genuine 429 in acceptance scenario 4a. SambaNova rejected (402 payment required). OpenRouter rejected (no free gpt-oss model). Gemini disabled and never verified live. Evidence: `phase11_provider_validation.md`.
- **Acceptance:** 10 of 10 scenarios passed after one re-run of 4a, which first failed on a genuine `groq_20b` 429. Every provider produced live verified answers. Evidence: `phase11_chain_acceptance.md` and `phase11_chain_acceptance_rerun_4a.md`.
- **Sustained session:** 22/22 with no pacing (`groq_120b` 9, `cf_120b` 13; p50 4.88 s, p95 23.4 s). Evidence: `phase11_sustained_chain.md`.
- **Judge-like sessions:** 16/18 = 0.889 across B1, B2 and B3. The 2 failures were in B2: q06 wrong refusal (`cf_120b` 35 s timeout, then `groq_20b` invalid output) and q02 HTTP 429 (all providers throttled or cooling down). Groq's daily limit was handled with one fast 429, then skipped. Evidence: `phase11_judge_sessions.md` and `phase11_judge_sessions_b2b3.md`.
- **Cloudflare:** latency p50 about 9 s, p95 about 28 s. About 130 neurons per answer against 10,000 per day.
- **Counts:** backend 565 passed (545 baseline + 9 acceptance runner tests + 10 sessions runner tests + 1 log-disclosure test), frontend 179 in 18 files, build passes. The frontend is unchanged.
- **Log fix:** httpx and httpcore request logging is set to WARNING at startup, because their INFO lines print the full request URL (the Cloudflare URL contains the account ID).
- **Limits:** results depend on that day's quota and traffic. Fresh-app sessions have no learned cooldowns. Cloudflare is slow. The Gemini fallback has still never produced a live verified answer.

## Final release configuration

- Chain enabled locally: `LLM_PROVIDERS=groq_120b,cf_120b,groq_20b` in `backend/.env` (never committed). Needs `GROQ_API_KEY`, `CF_ACCOUNT_ID` and `CF_API_TOKEN`. Restart uvicorn after changing it. Without `LLM_PROVIDERS` the app runs in legacy Groq-only mode, which has no per-minute failover.
- `LLM_ANSWER_CACHE` is unset (off). Turning it on for demos is optional.
- `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL` are commented out or blank in the local `backend/.env`. Gemini stays off.
- There is no `TTS_API_KEY`.
- `LLM_MAX_OUTPUT_TOKENS` and `LLM_REASONING_EFFORT` are unset.

## Before you push: local key hygiene

These touch only your local `backend/.env`, which is never committed.

- Consider rotating your Groq key (and any other key that has been in that file) at https://console.groq.com/keys.
- If `backend/.env` still names the Groq key `OPENAI_API_KEY`, rename it to `GROQ_API_KEY`. The old name still works, but `GROQ_API_KEY` is the documented one.
- Remove the stale `TTS_API_KEY` line. edge-tts needs no key.
- `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL` are optional. Set them only in `backend/.env`, and keep them out of git. `.env.example` holds blank names only.
- **Recommended for release: leave all three `LLM_FALLBACK_*` blank (fallback disabled)** until `python -m tools.validate_fallback` passes. Check `backend/.env` for leftover fallback values before you demo.
- Leave `LLM_MAX_OUTPUT_TOKENS` and `LLM_REASONING_EFFORT` blank unless you are short of Groq quota (see "Phase 9 results").
- Env cleanup: remove temporary or experimental lines from `backend/.env`, and do not copy it anywhere that is committed.

## Final commands (PowerShell)

Run from the repository root. Replace `<user>` and `<repo>` with your values.

```powershell
# 1. Confirm the tree is clean and see what will be pushed
git status
git log --oneline -5

# 2. Create the GitHub repository.
#    Option A: use the web UI (https://github.com/new), create an empty repo, no README or license.
#    Option B: use the GitHub CLI, which also adds the remote:
gh repo create gitkin --public --source . --remote origin

# 3. If you used the web UI (skip if you used gh above), add the remote
git remote add origin https://github.com/<user>/<repo>.git

# 4. Push
git push -u origin main

# 5. Optional: tag a release
git tag v1.0.0
git push origin v1.0.0
```

## Post-push verification

```powershell
$tmp = Join-Path $env:TEMP "gitkin-verify"
git clone https://github.com/<user>/<repo>.git $tmp
Test-Path "$tmp\backend\.env"            # expect False
Test-Path "$tmp\backend\chroma_data"     # expect False
Test-Path "$tmp\LICENSE"                 # expect True
Test-Path "$tmp\.kiro"                   # expect True
Remove-Item -Recurse -Force $tmp
```

- Phase 14 product experience (repository-scoped history, motion, voice replies toggle, Copy answer, evidence summary): frontend only. History is stored in this browser's `localStorage` (`gitkin.history.v1`), holds repository-derived text, does not sync across devices and is never sent to inference. See the README section "Product experience (Phase 14)". Mocked tests, real-browser tests and live inference are separate: vitest is mocked, the Chromium checks run the real app in a real browser with every `/api/*` call mocked, and no live inference was performed.
- Phase 13 UI polish: consistent repository states, persistent composer, centered mic, starter cards; verified by `npm run test:ui` (mocked Chromium, axe, before/after samples in `docs/screenshots/`).
