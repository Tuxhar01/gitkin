# Phase 17 Gate D: hosted verification (2026-12-04)

Target: https://gitkin-demo.onrender.com (commit `002e48c`, Render Free). Single runs on one machine and day, not guarantees. No password, cookie, key or account ID was used or recorded. No inference calls were made.

## (a) Automated hosted unauthenticated results (this task)

Run at 2026-12-04 00:32 to 00:33 (+05:30) with `python tools/verify_hosted.py https://gitkin-demo.onrender.com --unauthenticated-only`. Exit 0, 16/16 checks. Exactly one wrong-password login was sent. Raw output: `phase17_gate_d_hosted.json`.

| Check | Result |
|---|---|
| `GET /api/healthz` ready | PASS (200, `{"status":"ok","ready":true}`) |
| `/api/demo/status`: `demo:true`, `authenticated:false`, `ready:true`, no repo details | PASS |
| No cookie, correct Origin: GET /api/repos, POST /api/rag/answer, POST /api/audio/stt, POST /api/audio/transcribe, GET and POST /api/tts/stream, GET /api/turns/{id}, GET /api/repos/{id}/commits/{sha}, POST /api/ingest, DELETE /api/repos/{id} | PASS, all 401 |
| No cookie: GET /api/nope | 401 (see note 1) |
| One wrong-password login | PASS (401, no Set-Cookie) |
| POST with mismatched Origin (`https://evil.example`) | PASS (403) |
| SPA root `/` | PASS (200, text/html) |

Note 1: an unknown `/api` path without a cookie returns 401, because the session check runs before routing. The JSON 404 for `/api/nope` needs a session, so it is covered only by the authenticated run (pending) and by the native Gate A run (404 `application/json`).

### Latency (`GET /api/healthz`)
The service was already warm when measured, so this is not a true cold start.

| Request | Status | Total ms |
|---|---|---|
| 1 (first) | 200 | 823 |
| 2 | 200 | 325 |
| 3 | 200 | 320 |
| 4 | 200 | 358 |

Cold-start time (spun-down instance) is not measured; see pending items.

### Security headers (identical on `/` and `/api/healthz`)
- `Content-Security-Policy`: present (`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`).
- `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`: present.
- `Strict-Transport-Security`: not sent by the app on these responses. Not a blocker; optional hardening.
- HTTPS enforced: `http://gitkin-demo.onrender.com/` returns `301` with `Location: https://gitkin-demo.onrender.com/`.

### Bundle scan (assets referenced by `index.html`)
| File | `gsk_` | `AIza` | `cfut_` | `DEMO_PASSWORD` | `sk-` |
|---|---|---|---|---|---|
| `/assets/index-D_WzOr_L.js` (219,194 chars) | 0 | 0 | 0 | 0 | 0 |
| `/assets/index-CYhNtRGr.css` (50,804 chars) | 0 | 0 | 0 | 0 | 12 |

The 12 `sk-` hits in the CSS are substrings of `mask-image` / `-webkit-mask-image` (not key material).

## (b) Maintainer's manual hosted verification (reported by the maintainer, not re-run here)
- Login and session worked.
- The demo repository was auto-selected with 677 commits.
- Typed and voice questions worked.
- Live inference with TTS worked.
- The fallback-signer question cited 4 commits; evidence for `d79c74a` was inspected in Forensics.
- Citations and timelines rendered.
- Stop and Replay worked.

### Semantic grounding limitation (recorded, no engine change)
A hosting question was answered by identifying Azure Pipelines as the CI system, without distinguishing CI from application hosting. The citations were real, but the answer did not separate the two concepts. The evidence contract verifies SHAs, quotes and numbers, not this kind of conceptual match.

## (c) Earlier native Windows measurements (NOT hosted)
From `phase17_gates.md` (2026-12-03): native Windows process, no CPU cap, not a container, test-only fake LLM with 1.5 s simulated latency. Overall peak RSS **337.3 MB** against the 450 MB target; process start to healthz ready 7.6 s. These numbers say nothing about Render's 512 MB limit or its CPU share.

## PENDING (maintainer)

### 1. Authenticated verifier run
The password is read without echo and kept only in this process. `--skip-quota-burst` and `--real-questions` are real flags of the script (checked). `--real-questions 1` is optional and costs one inference.

```powershell
$s = Read-Host -AsSecureString "Demo password"
$env:GITKIN_DEMO_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
python tools/verify_hosted.py https://gitkin-demo.onrender.com --skip-quota-burst --real-questions 0
Remove-Item Env:GITKIN_DEMO_PASSWORD
```

This run sends one wrong-password login plus two correct logins and a few more in the same minute. Do not repeat it more than a couple of times per 15 minutes (the throttle allows 5 failures). It also covers the JSON 404 on `/api/nope`, size caps, the repo allow-list and cross-session turn isolation. Without `--real-questions 1` the cross-session turn probe reports FAIL ("no answered turn available"), so expect exit 1 for that one check, or use `--real-questions 1`.

### 2. Render dashboard checks
- Memory metric peak versus the 512 MB limit while a question is answered.
- Logs contain no API keys, no Cloudflare account ID and no password.
- No restart or OOM events.
- Cold start duration after spin-down (time to first `/api/healthz` 200).
