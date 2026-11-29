# Phase 6 Audit: Git hygiene and secret scan (task 33)

No secret values appear in this file. Locations are `file:line` or `commit:path`; values are redacted.
Repo state audited: branch `main`, 9 commits, 162 tracked files, no remotes configured.

## 1. Ignored and untracked paths

| Path | Ignored by | Tracked? | Result |
|---|---|---|---|
| `backend/.env`, root `.env` | `.gitignore:2` (`.env`) | no | OK |
| `.env.example` | un-ignored by `!.env.example` | yes | OK: `GROQ_API_KEY=` and `REPO_ALLOWED_ROOTS=` are empty, no key-like values |
| `backend/chroma_data/` | `.gitignore:14` | no | OK (not touched) |
| `frontend/node_modules/` | `frontend/.gitignore:10`, `.gitignore:node_modules/` | no | OK |
| `frontend/dist/` | `frontend/.gitignore:11`, `.gitignore:dist/` | no | OK |
| `.hypothesis/`, `backend/.hypothesis/` | `.gitignore:13` | no | OK |
| `.pytest_cache/`, `backend/.pytest_cache/` | `.gitignore:12` | no | OK |
| every `__pycache__/` | `.gitignore:7` | no | OK |
| `.vscode/` | `.gitignore:25` | no | OK, see decision below |
| eval cache / temp stores | none exist; only `backend/tests/eval/__pycache__/` (ignored) | no | OK |

`git ls-files` matched no `.env*` (except `.env.example`), `chroma_data`, `node_modules`, `dist`, `.hypothesis`, `.pytest_cache`, `__pycache__`, `.vscode`, `*.pyc`, `*.sqlite` or `*.bin` paths.

**`.vscode` decision:** ignored. It holds per-user editor settings, no project build depends on it, and ignoring it avoids committing local paths. No `git rm --cached` was needed because it was never tracked.

**Large or binary tracked files:** no tracked file exceeds 200 KB. The only binary is `frontend/src/assets/hero.png` (13,057 bytes). `frontend/package-lock.json` is text.

**`backend/.env` (existence and key state only):** exists, git-ignored. Keys present and non-blank: `OPENAI_API_KEY`, `TTS_API_KEY`, `CHROMA_PERSIST_DIR`, `PERSONA_PROMPT_PATH`, `TOP_K`. `GROQ_API_KEY` is not present under that name. `backend/config.py:17-19` accepts `OPENAI_API_KEY` as an alias for `groq_api_key`, and `extra="ignore"` (line 32) tolerates the stale `TTS_API_KEY`. This works, but the local file uses legacy names. Optional follow-up for the owner: rename to `GROQ_API_KEY` and drop `TTS_API_KEY`.

## 2. Tracked and intact files

- `.kiro/hooks/` (`secret_scan.py`, `security-check.json`), `.kiro/steering/` (`product.md`, `tech-stack.md`) and `.kiro/specs/necrocommit/` (`.config.kiro`, `design.md`, `requirements.md`, `tasks.md`, `tasks.meta.json`) are tracked.
- `LICENSE` is tracked. It reads "MIT License, Copyright (c) 2026 Tushar Kumar".
- `git diff HEAD --stat`: 4 files changed, 271 insertions, 2 deletions. All four are spec files (`design.md`, `requirements.md`, `tasks.md`, `tasks.meta.json`) with the Phase 6 additions. No steering, hook or LICENSE changes.
- Git warns that LF will become CRLF in those four files. This is a line-ending note, not a content change.

No `.gitignore` edit or `git rm --cached` was needed. `.gitignore` was not modified.

## 3. Secret scan of tracked files

`.kiro/hooks/secret_scan.py` takes one file path in `argv[1]`, and checks `sk-[A-Za-z0-9]`, `Bearer\s+\S` and hex strings of 32 or more characters. It exits 2 on a hit. It prints the whole matching line, so it was not run directly. Its `PATTERNS` list was imported and applied to all 162 tracked files with only file:line output. Extra patterns were added: `gsk_`, long `sk-`, `AKIA[0-9A-Z]{16}`, private key headers, `api_key=` assignments, `GROQ/OPENAI/TTS_API_KEY=<value>`, base64 runs of 40+ characters and 40-char hex.

Real secrets: **0**. Private key headers: **0**. AWS `AKIA` keys: **0**. Hits by triage class:

| Location | Pattern | Class | Reason |
|---|---|---|---|
| `backend/security/redaction.py:18` | `gsk_` | regex definition | `\bgsk_[A-Za-z0-9]{20,}` redaction rule, no literal key |
| `backend/security/redaction.py:19` | `sk-` | regex definition | `sk-ant-` redaction rule |
| `.kiro/hooks/secret_scan.py:7,19` | `Bearer` | regex definition | scanner docstring and pattern |
| `backend/tests/test_phase2_security.py:43` | `Bearer` | test fixture | token assembled at runtime from parts (`_k(...)`, `"E" * 30`), so no literal secret |
| `backend/tests/test_unit_audio.py:134` | `sk-`, long `sk-` | test fixture | `raw_error = "sk-secr****"`, an obviously fake 47-char string used to test error redaction |
| `backend/tests/test_citation_props.py:90` | `api_key=` | test fixture / placeholder | `"test-key"` |
| `backend/tests/test_unit_rag.py:24` | `api_key=` | test fixture | argument forwarded to a mock settings object |
| `backend/audio/transcription.py:32`, `backend/rag/engine.py:197` | `api_key=` | code reference | `api_key=settings.groq_api_key`, no literal |
| `backend/tests/test_unit_ingestion.py:96` | base64-like | test fixture | 61-char bogus path string |
| `.kiro/specs/necrocommit/design.md:400,621`, `requirements.md:121`, `tasks.md:16` | `Bearer` | documentation | spec text about redaction rules |
| `.kiro/specs/necrocommit/design.md:1012`, `requirements.md:390`, `tasks.md:402` | `gsk_` | documentation | spec text naming the prefix |
| `.kiro/specs/necrocommit/requirements.md:217`, `tasks.md:431` | `sk-` | documentation | substring in prose, no key |
| `.kiro/specs/necrocommit/design.md:695`, `tasks.md:255` | base64-like | false positive | long component/file names in prose |
| `frontend/package-lock.json` (about 150 lines) | base64-like | placeholder / non-secret | npm `integrity` sha512 hashes |
| `frontend/src/assets/vite.svg:1` | `sk-` | false positive | SVG path data |
| `backend/tests/eval/results/*.json` (13 files) and `backend/tests/test_phase3_quotes.py` | 40-char hex | SHA | git commit SHAs, expected in eval results and quote tests |

## 4. History scan

Command: `git log -p --all` over all 9 commits (`d08480b` to `a3f9ba1`), checking added and removed lines with the same patterns.

- `gsk_` followed by 10 or more alphanumerics: **0 occurrences** in any commit.
- Lines assigning a value to any `*KEY*`, `*TOKEN*` or `*SECRET*` variable (`GROQ_API_KEY=`, `OPENAI_API_KEY=`, etc.): **0 occurrences**.
- `.env.example` was committed in `d08480b` and `1298d91`. At both commits `GROQ_API_KEY` is blank. The keys once placed in `.env.example` before initialization are not in history.
- No `.env` file other than `.env.example` appears in any commit.
- Pattern hits in history are the same classes as in section 3 (redaction regexes, test fixtures, spec prose, `package-lock.json` integrity hashes, SVG path data), introduced in `d08480b`, `7d0ab4c`, `7171871` and `a3f9ba1`. None is a real secret.

No history rewrite is needed. If a key is ever found later, rotate it first, then remove it with `git filter-repo`.

## 5. Conclusion

- Ignore rules and tracking: pass. No `.gitignore` change required.
- Tracked files: no secrets. History: no secrets.
- Observations for the owner (no action taken): `backend/.env` uses legacy `OPENAI_API_KEY` and a stale `TTS_API_KEY`; `.vscode/` is ignored by decision.
- Not modified: remotes, `backend/chroma_data/`, `backend/.env`, git config.
