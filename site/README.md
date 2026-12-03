# GitKin marketing site

"The Living Memory of Code": a static, scroll-driven marketing page for GitKin. Vanilla TypeScript and Vite, with GSAP and three.js. It is independent of `frontend/` and `backend/`, makes no network request to the GitKin backend or any inference provider, and needs no server at runtime.

All copy is plain HTML in `index.html`, so every word is visible and readable with JavaScript disabled.

## Commands (run in `site/`)

```powershell
npm install        # or npm ci
npm run dev        # Vite dev server on http://localhost:4300
npm run build      # type-check, then build static dist/
npm run preview    # serve dist/ on http://localhost:4300
npm test           # Vitest unit tests
npm run test:e2e   # Playwright (builds, then serves on port 4300)
```

After `npm run dev`, open **http://localhost:4300** (`strictPort` is not set, so Vite picks the next free port if 4300 is taken; read the URL it prints). The Site uses port 4300 so it never collides with the app on 5173 or the API on 8000.

Manual tools (not part of `npm test`), run from `site/`:

```powershell
npx playwright test -c playwright.capture.config.ts                         # every capture spec (shots, p16, cta)
npx playwright test -c playwright.capture.config.ts tests/e2e/capture.p16.ts  # Phase 16 six-viewport set
npx playwright test -c playwright.capture.config.ts tests/e2e/capture.cta.ts  # header, closing and footer states
# screenshots go to scratch/ (gitignored)
npm run build; node tools/record.mjs desktop             # .webm recording to scratch/recording/ (gitignored)
```

Playwright needs a Chromium build. If browsers are already installed for `frontend/`, they are reused; otherwise run `npx playwright install chromium`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `VITE_APP_URL` | `http://localhost:5173` | Target of every "Launch GitKin" link. Must be an http(s) URL, otherwise the default is used. |
| `VITE_APP_HOSTED` | unset | Set to `true` when Launch points at a hosted app. Hides the note that Launch opens a locally running GitKin. |
| `VITE_BASE` | `./` | Build base path. The relative default works at a domain root and on subpaths. |

`VITE_APP_HOSTED=true` is the only switch for the "Launch opens a local GitKin" note; leave it unset for the local-install default.

**Stage visibility contract.** The particle Stage is visible only while a narrative chapter is on screen. The pure `stageVisibility(scrollY, viewport, boxes)` in `src/scenes/stageVisibility.ts` decides it, and the driver calls it on scroll, refresh, resize, load, hashchange and pageshow. Past the narrative the Stage is hidden and its render loop is paused; it resumes on return, with reduced motion too.

Copy `.env.example` to `.env` to set them. All are build-time values and contain no secrets.

## Deploy

Build once, publish `site/dist/`.

- **GitHub Pages.** The relative base works on `https://<user>.github.io/<repo>/`. Upload `site/dist` with the Pages action. Optional workflow sketch (not committed):

  ```yaml
  - run: npm ci && npm run build
    working-directory: site
    env: { VITE_APP_URL: https://your-app.example.com }
  - uses: actions/upload-pages-artifact@v3
    with: { path: site/dist }
  ```
- **Netlify.** Base directory `site`, build command `npm run build`, publish directory `site/dist`. Set `VITE_APP_URL` in the site environment.
- **Vercel.** Root directory `site`, framework preset Vite, output directory `dist`. Set `VITE_APP_URL` in the project environment.

See `LICENSES.md` for GSAP and three.js licence findings.
