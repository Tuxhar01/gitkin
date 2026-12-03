# backend/demo/routes.py - /demo/login, /demo/logout, /demo/status (app-level routes, work under an /api mount)

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from demo import auth, config as demo_config

logger = logging.getLogger("demo.auth")
router = APIRouter()

MAX_LOGIN_BODY = 2048
MAX_PASSWORD_CHARS = 256


async def _read_login_password(request: Request) -> str | None:
    """The password string, or None when the body is oversized, malformed or has no usable password."""
    declared = request.headers.get("content-length")
    if declared and (not declared.isdigit() or int(declared) > MAX_LOGIN_BODY):
        return None
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_LOGIN_BODY:
            return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    pw = data.get("password") if isinstance(data, dict) else None
    if not isinstance(pw, str) or not pw or len(pw) > MAX_PASSWORD_CHARS:
        return None
    return pw


def _clear_cookie(response: JSONResponse, secure: bool) -> None:
    response.delete_cookie(auth.COOKIE_NAME, path="/", secure=secure, httponly=True, samesite="strict")


@router.post("/demo/login")
async def demo_login(request: Request):
    if not demo_config.demo_enabled():
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    cfg = demo_config.auth_settings()
    if cfg is None:
        return JSONResponse({"detail": demo_config.NOT_READY_MESSAGE}, status_code=503, headers={"Retry-After": "30"})
    who = auth.safe_id(auth.client_ip(request))
    wait = auth.throttle.retry_after(who)
    if wait:
        logger.warning("demo login throttled client=%s", who)
        return JSONResponse({"detail": "Too many login attempts", "retry_after_s": wait}, status_code=429,
                            headers={"Retry-After": str(wait)})
    supplied = await _read_login_password(request)
    if supplied is None or not auth.password_matches(supplied, cfg.password):
        auth.throttle.record_failure(who)
        logger.warning("demo login failed client=%s", who)
        return JSONResponse({"detail": "Invalid password"}, status_code=401)
    response = JSONResponse({"authenticated": True})
    response.set_cookie(auth.COOKIE_NAME, auth.issue_token(cfg.secret, cfg.ttl_s), max_age=cfg.ttl_s, path="/",
                        secure=cfg.cookie_secure, httponly=True, samesite="strict")
    logger.info("demo login ok client=%s", who)
    return response


@router.post("/demo/logout")
async def demo_logout(request: Request):
    if not demo_config.demo_enabled():
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    cfg = demo_config.auth_settings()
    response = JSONResponse({"authenticated": False})
    _clear_cookie(response, cfg.cookie_secure if cfg else True)
    return response


@router.get("/demo/status")
async def demo_status(request: Request):
    if not demo_config.demo_enabled():
        return {"demo": False}
    cfg = demo_config.auth_settings()
    ready = demo_config.demo_ready() and cfg is not None
    authenticated = bool(ready and auth.session_from_scope(request.scope))
    body: dict = {"demo": True, "ready": ready, "authenticated": authenticated}
    if authenticated:
        body["repo"] = demo_config.manifest_summary()
    return body
