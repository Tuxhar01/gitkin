# backend/serve.py - Root_App for the hosted demo (Requirement 105): one origin for UI and API
#
#   uvicorn serve:app --host 0.0.0.0 --port ${PORT} --workers 1
#
# * GET /api/healthz   readiness probe, outside auth, returns only a short status code
# * /api/*             the existing main.app, mounted unchanged (its demo middleware sees paths with the
#                      /api root_path stripped, see demo/guards.py and demo/auth.py)
# * everything else    frontend/dist (FRONTEND_DIST overrides), long-cache /assets, no-cache index.html,
#                      SPA fallback for GET and HEAD outside /api
# `uvicorn main:app` keeps working for local development; this module is not used there.

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import main as _main
from demo import config as demo

logger = logging.getLogger("serve")

ENV_FRONTEND_DIST = "FRONTEND_DIST"
API_PREFIX = "/api"
ASSET_CACHE = "public, max-age=31536000, immutable"
FILE_CACHE = "public, max-age=3600"
INDEX_CACHE = "no-cache"

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",     # React inline style attributes
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",               # MediaSource playback of the TTS stream
    "font-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "x-frame-options": "DENY",
    "content-security-policy": CSP,
}


def default_dist_dir() -> Path:
    raw = (os.environ.get(ENV_FRONTEND_DIST) or "").strip()
    return Path(raw).resolve() if raw else (Path(__file__).resolve().parent.parent / "frontend" / "dist")


class SecurityHeadersMiddleware:
    """Adds the fixed security headers to every HTTP response (API and static). Streams untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._raw = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in SECURITY_HEADERS.items()]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = [*message.get("headers", []), *[h for h in self._raw if h[0] not in present]]
            await send(message)

        await self.app(scope, receive, send_with_headers)


class ImmutableStaticFiles(StaticFiles):
    """Hashed build assets: cache for a year."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = ASSET_CACHE
        return response


def create_app(api: FastAPI | None = None, dist_dir: Path | None = None) -> FastAPI:
    """Build the Root_App around *api* (default: main.app) serving *dist_dir* (default: FRONTEND_DIST)."""
    api = api if api is not None else _main.app
    dist = (dist_dir if dist_dir is not None else default_dist_dir()).resolve()
    index = dist / "index.html"
    have_dist = index.is_file()
    if not have_dist:
        logger.error("Frontend build is missing: index.html not found in the frontend dist directory. "
                     "The API stays available.")

    @asynccontextmanager
    async def lifespan(root: FastAPI):
        # Mount does not run the sub-app's lifespan. Run it here so startup and shutdown handlers of the
        # mounted app (on_event or lifespan) are not lost. main.app defines none today.
        root.state.phase = "starting"
        async with api.router.lifespan_context(api):
            root.state.phase = "up"
            yield
        root.state.phase = "stopped"

    root = FastAPI(title="GitKin Root", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    root.state.phase = "up"      # without a lifespan (plain TestClient) the app is considered up
    root.add_middleware(SecurityHeadersMiddleware)

    @root.get(f"{API_PREFIX}/healthz")
    def healthz() -> JSONResponse:
        """Short codes only: no path, reason text or secret."""
        if root.state.phase != "up":
            return JSONResponse({"status": "starting", "ready": False}, status_code=503, headers={"Retry-After": "5"})
        if not demo.demo_ready():
            return JSONResponse({"status": "not_ready", "ready": False}, status_code=503, headers={"Retry-After": "30"})
        return JSONResponse({"status": "ok", "ready": True})

    root.mount(API_PREFIX, api)

    if (dist / "assets").is_dir():
        root.mount("/assets", ImmutableStaticFiles(directory=str(dist / "assets")), name="assets")

    @root.api_route("/{spa_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def spa(spa_path: str):
        if spa_path == "api" or spa_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)   # never HTML under /api
        if not have_dist:
            return JSONResponse({"detail": "Frontend build is not available."}, status_code=503)
        if spa_path:
            try:
                candidate = (dist / spa_path).resolve()
                inside = candidate.is_relative_to(dist)
                is_file = inside and candidate.is_file()
            except (OSError, ValueError):
                inside = is_file = False
            if is_file and candidate != index:
                return FileResponse(candidate, headers={"Cache-Control": FILE_CACHE})
            if "." in spa_path.rsplit("/", 1)[-1]:
                return JSONResponse({"detail": "Not Found"}, status_code=404)  # a missing file, not a SPA route
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": INDEX_CACHE})

    return root


app = create_app()
