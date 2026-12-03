# Licenses and third-party terms

Checked on the day task 88 ran. Free tiers only: no paid plan or key is needed to build or run the Site.

## GSAP (animation, ScrollTrigger, SplitText)

- Installed: `gsap@3.15.1` (npm metadata licence field: "Standard 'no charge' license").
- GSAP 3.13 made the whole toolset free, including the plugins that used to be Club-only (SplitText, MorphSVG and others), even for commercial use. Source: [GSAP 3.13 announcement](https://gsap.com/blog/3-13/).
- The licence is the GSAP Standard License (Webflow), effective 30 April 2025, last modified 30 May 2025. It grants a worldwide, non-exclusive licence for any website or web application. The only prohibited use is a no-code visual animation builder that competes with Webflow's. GitKin's marketing site is not one. Source: [GSAP Standard License](https://gsap.com/community/standard-license/).
- The licence says commercial use is covered at no charge. The licence text also asks that proprietary notices and branding in GSAP files stay intact; the Site does not alter them.
- The Site uses `gsap` and `gsap/ScrollTrigger` (and `SplitText` only if it helps; a hand-written splitter is the tested fallback). It does not use a Club token or private registry.

## three.js (particle rendering)

- Installed: `three@0.187.0` and `@types/three@0.187.0`.
- Licence: MIT, copyright three.js authors. Source: [three.js LICENSE](https://github.com/mrdoob/three.js/blob/dev/LICENSE).
- The three.js module is loaded through a dynamic import.

## Other dev dependencies

`vite`, `typescript`, `vitest`, `jsdom`, `fast-check`, `@playwright/test` and `@axe-core/playwright` are open-source development tools and are not shipped in `dist/`. Versions are pinned in `package.json`.

## Fonts

The Site downloads no fonts. It uses system font stacks (see `src/styles/tokens.css`), so there is no font licence to track.

## Assets

- Logo SVGs in `public/` are copied unchanged from `frontend/public/`.
- Screenshots in `public/shots/` are real GitKin captures from this repository (`docs/screenshots/phase14/after-*.jpg` and three re-encoded frames from `frontend/e2e/screenshots/phase14-after/`).

Content was rephrased from the sources above for licensing reasons. Check the linked pages for the authoritative text.
