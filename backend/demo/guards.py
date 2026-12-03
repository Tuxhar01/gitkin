# backend/demo/guards.py - request guards for DEMO_MODE (added to the app only in demo mode)

from __future__ import annotations

import re

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from demo import config as demo_config

_COMMIT_PATH = re.compile(r"^/repos/([^/]+)/commits/[^/]+/?$")
_REPO_PATH = re.compile(r"^/repos/([^/]+)/?$")


def _route_path(scope: Scope) -> str:
    path = scope.get("path", "")
    root = scope.get("root_path", "") or ""
    if root and path.startswith(root):
        path = path[len(root):] or "/"
    return path


class DemoGuardMiddleware:
    """Order: not-ready 503, then 403 for ingest and delete, then 404 for any other repo_id in the path."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        denial = self._deny(scope)
        if denial is not None:
            await denial(scope, receive, send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def _deny(scope: Scope):
        if scope.get("method") == "OPTIONS":
            return None  # CORS preflight carries no data
        if not demo_config.demo_ready():
            if _route_path(scope).rstrip("/") == "/demo/status":
                return None  # reports ready:false and carries no data
            return JSONResponse({"detail": demo_config.NOT_READY_MESSAGE}, status_code=503,
                                headers={"Retry-After": "30"})
        method, path = scope.get("method", ""), _route_path(scope)
        if (method == "POST" and path.rstrip("/") == "/ingest") or (method == "DELETE" and _REPO_PATH.match(path)):
            return JSONResponse({"detail": demo_config.DEMO_FORBIDDEN_MESSAGE}, status_code=403)
        m = _COMMIT_PATH.match(path)
        if m and m.group(1) != demo_config.allowed_repo_id():
            return JSONResponse({"detail": "Unknown repository."}, status_code=404)
        return None
