# GitKin submission guide

Nothing here has been run for you. No remote is configured yet (`git remote -v` is empty) and the branch is `main`.

## Pre-push checklist (verified in Phase 6)

Evidence files are in `backend/tests/eval/results/`.

- [x] Backend tests: 221 passed, 0 failed, 0 warnings in 224 s on the dev machine. A clean clone at `a3f9ba1` also passed 206 (214.55 s, one pytest-asyncio deprecation warning).
- [x] Frontend tests: 105 passed in 15 files. `npm run build` passes (JS bundle 184.70 kB, 58.72 kB gzip).
- [x] Clean install: `pip install -r requirements.txt` (about 283 s, Python 3.12.4) and `npm ci` (Node 22.17.0, 0 vulnerabilities) both work.
- [x] Missing key: with no `GROQ_API_KEY`, startup exits 1 with "Missing or invalid configuration field: GROQ_API_KEY: Field required".
- [x] No secrets in tracked files or git history. `.env`, `chroma_data`, `node_modules`, `dist`, `.hypothesis` and `.vscode` are ignored. `.kiro` and `LICENSE` are tracked. Evidence: `phase6_audit.md`.
- [x] Local evaluation against the baseline: `phase6_local_comparison.md`.
- [x] Live evaluation: PARTIAL, 8 of 24 questions. Evidence: `phase6_live_comparison.md`. The other 16 were not re-run.
- [x] README results, setup notes and the "Data & external services" disclosure updated (task 35).

## Before you push: local key hygiene

These touch only your local `backend/.env`, which is never committed.

- Consider rotating your Groq key (and any other key that has been in that file) at https://console.groq.com/keys.
- If `backend/.env` still names the Groq key `OPENAI_API_KEY`, rename it to `GROQ_API_KEY`. The old name still works, but `GROQ_API_KEY` is the documented one.
- Remove the stale `TTS_API_KEY` line. edge-tts needs no key.
- `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL` are optional. Set them only in `backend/.env`, and keep them out of git. `.env.example` holds blank names only.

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
