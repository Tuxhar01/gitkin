# Deploying the GitKin site

Build once and publish `site/dist/`. It is plain static files and needs no server.

```powershell
cd site
npm ci
$env:VITE_APP_URL = "https://your-app.example.com"   # optional, default http://localhost:5173
npm run build
```

The default base is `./`, so the same build works at a domain root and on a subpath. Set `VITE_BASE` only if you want an absolute base.

- **GitHub Pages:** publish `site/dist` with the Pages artifact action (see the workflow sketch in `README.md`). No `.github` workflow is committed.
- **Netlify:** base directory `site`, build command `npm run build`, publish directory `site/dist`.
- **Vercel:** root directory `site`, framework preset Vite, output directory `dist`.

Set `VITE_APP_URL` in the host's environment settings. It is a public build-time value, not a secret.
