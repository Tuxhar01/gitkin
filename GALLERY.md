# Devpost gallery capture

Seven 3:2 screenshots for the Devpost gallery. Use the script first and the manual checklist if the script fails.

**Run this only after the site update (`291d81d`, the marketing site that launches the hosted demo) is pushed and deployed to https://tuxhar01.github.io/gitkin/.** Before that, shots 1 and 2 would show the old site. The script reads the demo password from your environment. It never prints it and never saves cookies or storage state. The password belongs only in the Devpost private testing instructions.

Real inference: at most 2 questions (normally 1). Shot 6 replays the answer, which is text-to-speech only. The hosted limits (5 questions per minute per session, 100 per day overall) are not an issue for this.

## Script

File: `site/tests/e2e/gallery.capture.ts`, config: `site/playwright.gallery.config.ts`. The normal suites (`npm test`, `npm run test:e2e`) never run it.

Viewport 1800 x 1200 (3:2), device scale factor 1, dark scheme. If a PNG is 5 MB or larger the script saves a JPEG instead and says so. Output goes to `<repo>/../gitkin-gallery` by default (outside the repository). `GALLERY_OUT` overrides it. A folder inside the repository is refused unless it is named `gitkin-gallery`, which is in `.gitignore`.

```powershell
cd site
npx playwright install chromium   # only if Chromium is not installed yet

# Password without echo, kept only in this PowerShell process
$s = Read-Host -AsSecureString "Demo password"
$env:GITKIN_DEMO_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))

# Optional: choose the folder (default is ..\..\gitkin-gallery relative to site\)
# $env:GALLERY_OUT = "$env:USERPROFILE\Pictures\gitkin-gallery"

npx playwright test -c playwright.gallery.config.ts

Remove-Item Env:GITKIN_DEMO_PASSWORD
Remove-Item Env:GALLERY_OUT -ErrorAction SilentlyContinue
```

Dry run without touching any site: `npx playwright test -c playwright.gallery.config.ts --list`.

Optional overrides: `GALLERY_SITE_URL` (default `https://tuxhar01.github.io/gitkin/`) and `GALLERY_APP_URL` (default `https://gitkin-demo.onrender.com`). The first load of the app can take a minute (cold start); the script waits up to 150 s for the login form.

Files written: `01-marketing-hero`, `02-meet-kin`, `03-workspace`, `04-answer-citations-timeline`, `05-commit-forensics`, `06-voice-speaking`, `07-history-panel` (`.png`, or `.jpg` in the size fallback). Look at each one before uploading. The script does not judge content, for example whether the answer cites 4 commits.

Limits: the answer text is generated live, so shot 4 can differ between runs. If the first answer cites fewer than 2 commits the script asks one second question and then stops. Shot 6 fails with a timeout if the browser never reports "Kin is speaking…" (for example when text-to-speech is throttled); use the manual steps for that shot.

## Manual capture checklist (fallback)

Setup: Chrome or Edge, a new window, zoom 100%, **close DevTools (F12) and any extensions' toolbars**. Set the window's inner (viewport) size to 1800 x 1200, or any 3:2 size such as 1500 x 1000, using the device toolbar once and then closing DevTools, or a window-resizer tool. Use a dark colour scheme. Capture the page, not the browser frame, with the browser's screenshot command or the OS snipping tool. Save PNGs under 5 MB. Name files `01-...` to `07-...`.

| # | Shot | Show exactly |
|---|---|---|
| 1 | Marketing hero | https://tuxhar01.github.io/gitkin/ at the top, wordmark and tagline visible, scene settled (wait 2 s) |
| 2 | Meet Kin | Scroll to the "Meet Kin" chapter and stop at a resting step (or the Chapter 04 evidence scene). Wait for the animation to finish |
| 3 | Workspace after login | https://gitkin-demo.onrender.com, signed in, the preloaded pallets/itsdangerous repository (677 commits) selected, starter cards visible, no answer yet |
| 4 | Multi-commit answer | Ask "How did the fallback signer evolve over time?". Capture the answer with 3 or more citation badges, the evidence summary and the timeline |
| 5 | Commit Forensics | Click a citation badge on that answer. Scroll the drawer so the highlighted evidence lines are visible, with the SHA at the top |
| 6 | Voice companion speaking | Close the drawer, click "Replay" on the answer and capture while the status reads "Kin is speaking…". Replay uses text-to-speech only |
| 7 | History panel | Click "History" so the panel lists the saved conversation next to the transcript. A Documented / Inferred / Unknown example on an answer is an acceptable substitute |

Before uploading: confirm no password field, no other visitor's data and no browser chrome appears, and that each file is under 5 MB.
