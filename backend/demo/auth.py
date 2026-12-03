# backend/demo/auth.py - judge authentication: signed session tokens, login throttle, auth middleware
#
# Tokens are stateless: base64url("<session_id>.<issued_at>.<expiry>") + "." + base64url(HMAC-SHA256).
# Nothing here logs or returns the password, the secret or a token.

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import ipaddress
import logging
import secrets
import threading
import time
from collections import deque
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from demo import config as demo_config
from demo.guards import _route_path

logger = logging.getLogger("demo.auth")

COOKIE_NAME = "gitkin_demo"
AUTH_REQUIRED = {"detail": "Authentication required"}
STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}
OPEN_PATHS = {"/healthz", "/demo/login", "/demo/status"}   # no session needed
MAX_TOKEN_CHARS = 512


# ---------------------------------------------------------------------------
# Tokens (pure functions)
# ---------------------------------------------------------------------------

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sig(secret: bytes, payload_b64: str) -> str:
    return _b64(hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).digest())


def new_session_id() -> str:
    return secrets.token_urlsafe(16)


def sign_token(secret: bytes, session_id: str, issued_at: int, expiry: int) -> str:
    payload = _b64(f"{session_id}.{issued_at}.{expiry}".encode("ascii"))
    return f"{payload}.{_sig(secret, payload)}"


def verify_token(secret: bytes, token: str, now: float | None = None) -> str | None:
    """Return the session id for a genuine, unexpired token, else None. Never raises."""
    try:
        if not secret or not isinstance(token, str) or len(token) > MAX_TOKEN_CHARS:
            return None
        payload, dot, sig = token.partition(".")
        if not dot or not payload or not sig or "." in sig:
            return None
        if not hmac.compare_digest(_sig(secret, payload).encode("ascii"), sig.encode("ascii")):
            return None
        sid, issued, expiry = _unb64(payload).decode("ascii").split(".")
        if not sid or int(issued) > int(expiry):
            return None
        if (time.time() if now is None else now) >= int(expiry):
            return None
        return sid
    except (ValueError, UnicodeError, binascii.Error, TypeError):
        return None


def issue_token(secret: bytes, ttl_s: int, now: float | None = None) -> str:
    t = int(time.time() if now is None else now)
    return sign_token(secret, new_session_id(), t, t + ttl_s)


def session_from_cookie_header(cookie_header: str, secret: bytes) -> str | None:
    try:
        jar: SimpleCookie = SimpleCookie()
        jar.load(cookie_header)
        morsel = jar.get(COOKIE_NAME)
        return verify_token(secret, morsel.value) if morsel else None
    except (CookieError, ValueError, KeyError):
        return None


def session_from_scope(scope: Scope) -> str | None:
    """Session id from the request cookie, or None. Fail closed on any problem."""
    cfg = demo_config.auth_settings()
    if cfg is None:
        return None
    try:
        for name, value in scope.get("headers", []):
            if name == b"cookie":
                sid = session_from_cookie_header(value.decode("latin-1"), cfg.secret)
                if sid:
                    return sid
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# Client key and log-safe identifiers
# ---------------------------------------------------------------------------

def _forwarded_for_entries(request: Request) -> list[str]:
    values = [v.decode("latin-1") for k, v in request.scope.get("headers", []) if k == b"x-forwarded-for"]
    return [part.strip() for value in values for part in value.split(",") if part.strip()]


def client_ip(request: Request) -> str:
    """Client key for throttling and login throttling.

    DEMO_TRUST_PROXY=off (default): the socket peer, never a header.
    DEMO_TRUST_PROXY=render: the RIGHT-MOST X-Forwarded-For entry, the one Render's proxy appended.
    Left entries are client-controlled (Render appends and does not overwrite), so they are ignored.
    A missing or unparseable header falls back to the socket peer. See design.md, Phase 17 notes.
    """
    peer = request.client.host if request.client else "unknown"
    if demo_config.trust_proxy_mode() != "render":
        return peer
    entries = _forwarded_for_entries(request)
    if not entries:
        return peer
    try:
        return str(ipaddress.ip_address(entries[-1]))
    except ValueError:
        return peer


def session_id_of(request: Request) -> str | None:
    """The Judge_Session id the auth middleware attached to this request, or None."""
    sid = (request.scope.get("state") or {}).get("demo_session_id")
    return sid if isinstance(sid, str) and sid else None


def safe_id(value: str) -> str:
    """Short keyed hash for logs and in-memory keys; the raw value is never stored or logged."""
    cfg = demo_config.auth_settings()
    key = cfg.secret if cfg else b"gitkin"
    return hmac.new(key, value.encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:10]


def password_matches(supplied: str, expected: str) -> bool:
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


# ---------------------------------------------------------------------------
# Login throttle (in memory, thread-safe)
# ---------------------------------------------------------------------------

class LoginThrottle:
    def __init__(self, per_key: int = 5, global_limit: int = 50, window_s: float = 900.0,
                 max_keys: int = 5000) -> None:
        self.per_key, self.global_limit, self.window_s, self.max_keys = per_key, global_limit, window_s, max_keys
        self._lock = threading.Lock()
        self._keys: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()

    def _prune(self, q: deque[float], now: float) -> None:
        while q and q[0] <= now - self.window_s:
            q.popleft()

    def retry_after(self, key: str, now: float | None = None) -> int:
        """Seconds to wait (0 when a login attempt is allowed)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            self._prune(self._all, now)
            wait = 0.0
            if len(self._all) >= self.global_limit:
                wait = self._all[len(self._all) - self.global_limit] + self.window_s - now
            q = self._keys.get(key)
            if q is not None:
                self._prune(q, now)
                if not q:
                    del self._keys[key]
                elif len(q) >= self.per_key:
                    wait = max(wait, q[len(q) - self.per_key] + self.window_s - now)
            return 0 if wait <= 0 else max(1, int(wait) + 1)

    def record_failure(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._all.append(now)
            if key not in self._keys and len(self._keys) >= self.max_keys:
                for stale in [k for k, q in self._keys.items() if not q or q[-1] <= now - self.window_s]:
                    del self._keys[stale]
                if len(self._keys) >= self.max_keys:
                    return  # bounded memory; the global counter still counts it
            self._keys.setdefault(key, deque()).append(now)


throttle = LoginThrottle()


def reset_throttle() -> None:
    global throttle
    throttle = LoginThrottle()


# ---------------------------------------------------------------------------
# Origin check
# ---------------------------------------------------------------------------

def _header(scope: Scope, name: bytes) -> str | None:
    for k, v in scope.get("headers", []):
        if k == name:
            return v.decode("latin-1")
    return None


def origin_allowed(scope: Scope, public_origin: str) -> bool:
    """Origin must equal DEMO_PUBLIC_ORIGIN; without Origin the Referer's origin is used; neither means deny."""
    origin = _header(scope, b"origin")
    if origin is not None:
        return demo_config.normalize_origin(origin) == public_origin
    referer = _header(scope, b"referer")
    if referer:
        try:
            parts = urlsplit(referer)
            return demo_config.normalize_origin(f"{parts.scheme}://{parts.netloc}") == public_origin
        except ValueError:
            return False
    return False


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

class DemoAuthMiddleware:
    """Outermost demo layer. Order: not-ready 503, Origin 403 (state-changing), session 401, then the inner guards."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":   # no websockets exist; deny anything else
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        try:
            denial = self._check(scope)
        except Exception:
            logger.error("demo auth check failed; denying")
            denial = JSONResponse(AUTH_REQUIRED, status_code=401)
        if denial is not None:
            await denial(scope, receive, send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def _check(scope: Scope):
        if scope.get("method") == "OPTIONS":
            return None  # CORS preflight carries no cookie or data
        path = _route_path(scope)
        norm = path.rstrip("/") or "/"
        if not demo_config.demo_ready():
            if norm == "/demo/status":
                return None  # reports ready:false without data
            return JSONResponse({"detail": demo_config.NOT_READY_MESSAGE}, status_code=503,
                                headers={"Retry-After": "30"})
        cfg = demo_config.auth_settings()
        if cfg is None:
            return JSONResponse({"detail": demo_config.NOT_READY_MESSAGE}, status_code=503,
                                headers={"Retry-After": "30"})
        if scope.get("method") in STATE_CHANGING and not origin_allowed(scope, cfg.public_origin):
            logger.warning("demo origin check failed")
            return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
        if norm in OPEN_PATHS:
            return None
        sid = session_from_scope(scope)
        if sid is None:
            return JSONResponse(AUTH_REQUIRED, status_code=401)
        scope.setdefault("state", {})["demo_session_id"] = sid
        return None
