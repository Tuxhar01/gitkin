# backend/demo/limits.py - quotas, concurrency, size caps and length caps for DEMO_MODE (Requirement 102)
#
# Everything here is in memory and per process (one uvicorn worker). Counters reset on restart and
# on Render spin-down. Limits key on the Judge_Session id first; the per-IP limit is a looser second
# bound, so a spoofed forwarding header cannot lift the session limits.
#
# Middleware order (outermost first): DemoAuthMiddleware, DemoGuardMiddleware, DemoBodyCapMiddleware,
# DemoLimitMiddleware, the app. Guards run first so a refused request never spends quota.

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from demo import auth as demo_auth
from demo import config as demo_config
from demo.guards import _route_path

logger = logging.getLogger("demo.limits")

MINUTE_S = 60.0
DAY_S = 86400.0
BUSY_MESSAGE = "Kin is busy"
BUSY_RETRY_AFTER_S = 5

# ---------------------------------------------------------------------------
# Settings (all from environment; invalid or non-positive values fall back to the default)
# ---------------------------------------------------------------------------

# env name -> (field, default)
ENV_DEFAULTS: dict[str, tuple[str, int]] = {
    "DEMO_Q_PER_MIN": ("q_per_min", 5),
    "DEMO_Q_PER_DAY": ("q_per_day", 30),
    "DEMO_STT_PER_MIN": ("stt_per_min", 4),
    "DEMO_STT_PER_DAY": ("stt_per_day", 20),
    "DEMO_TTS_PER_MIN": ("tts_per_min", 8),
    "DEMO_TTS_PER_DAY": ("tts_per_day", 60),
    "DEMO_IP_FACTOR": ("ip_factor", 3),               # per-IP caps = session caps x this
    "DEMO_GLOBAL_Q_PER_DAY": ("global_q_per_day", 100),
    "DEMO_GLOBAL_STT_PER_DAY": ("global_stt_per_day", 60),
    "DEMO_GLOBAL_TTS_PER_DAY": ("global_tts_per_day", 150),
    "DEMO_LLM_CONCURRENCY": ("llm_concurrency", 2),
    "DEMO_AUDIO_CONCURRENCY": ("audio_concurrency", 2),
    "DEMO_MAX_QUESTION_CHARS": ("max_question_chars", 500),
    "DEMO_MAX_TTS_CHARS": ("max_tts_chars", 1500),
    "DEMO_MAX_AUDIO_BYTES": ("max_audio_bytes", 2 * 1024 * 1024),
    "DEMO_MAX_JSON_BYTES": ("max_json_bytes", 16 * 1024),
    "DEMO_STT_TIMEOUT_S": ("stt_timeout_s", 30),
    "DEMO_TTS_TOTAL_TIMEOUT_S": ("tts_total_timeout_s", 60),
}
MULTIPART_OVERHEAD_BYTES = 64 * 1024   # form boundaries and headers around the audio file


@dataclass(frozen=True)
class LimitSettings:
    q_per_min: int = 5
    q_per_day: int = 30
    stt_per_min: int = 4
    stt_per_day: int = 20
    tts_per_min: int = 8
    tts_per_day: int = 60
    ip_factor: int = 3
    global_q_per_day: int = 100
    global_stt_per_day: int = 60
    global_tts_per_day: int = 150
    llm_concurrency: int = 2
    audio_concurrency: int = 2
    max_question_chars: int = 500
    max_tts_chars: int = 1500
    max_audio_bytes: int = 2 * 1024 * 1024
    max_json_bytes: int = 16 * 1024
    stt_timeout_s: int = 30
    tts_total_timeout_s: int = 60

    @property
    def max_audio_body_bytes(self) -> int:
        return self.max_audio_bytes + MULTIPART_OVERHEAD_BYTES


def load_limit_settings(env: dict | None = None) -> LimitSettings:
    import os
    e = env if env is not None else os.environ
    values: dict[str, int] = {}
    for name, (field, default) in ENV_DEFAULTS.items():
        raw = (e.get(name) or "").strip()
        if not raw:
            continue
        if raw.isdigit() and int(raw) > 0:
            values[field] = int(raw)
        else:
            logger.warning("%s is invalid; using the default", name)
    return LimitSettings(**values)


# ---------------------------------------------------------------------------
# Sliding window and daily budget (pure, caller holds the lock)
# ---------------------------------------------------------------------------

class SlidingWindow:
    """At most *limit* events in any *window_s* seconds."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit, self.window_s = limit, window_s
        self.events: deque[float] = deque()

    def _prune(self, now: float) -> None:
        while self.events and self.events[0] <= now - self.window_s:
            self.events.popleft()

    def wait(self, now: float) -> float:
        """Seconds until one more event fits (0 when it fits now)."""
        self._prune(now)
        if len(self.events) < self.limit:
            return 0.0
        return max(0.0, self.events[len(self.events) - self.limit] + self.window_s - now)

    def add(self, now: float) -> None:
        self.events.append(now)

    def empty(self, now: float) -> bool:
        self._prune(now)
        return not self.events


# kind -> (label, per-minute field, per-day field, global field)
KINDS = {
    "q": ("question", "q_per_min", "q_per_day", "global_q_per_day"),
    "stt": ("transcription", "stt_per_min", "stt_per_day", "global_stt_per_day"),
    "tts": ("speech", "tts_per_min", "tts_per_day", "global_tts_per_day"),
}


@dataclass(frozen=True)
class Denial:
    kind: str
    scope: str            # session | ip | global
    period: str           # minute | day
    retry_after_s: int

    @property
    def message(self) -> str:
        label = KINDS[self.kind][0]
        return limit_message(label, self.scope, self.period, self.retry_after_s)


def _human(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    if seconds < 7200:
        n = math.ceil(seconds / 60)
        return f"{n} minute{'s' if n != 1 else ''}"
    n = math.ceil(seconds / 3600)
    return f"{n} hours"


def limit_message(label: str, scope: str, period: str, retry_after_s: int) -> str:
    when = _human(retry_after_s)
    if scope == "global":
        return f"The demo's daily {label} budget is used up, try again in {when}"
    if period == "day":
        return f"Demo daily {label} limit reached, try again in {when}"
    return f"Demo {label} limit reached, try again in {when}"


class Limiter:
    """Thread-safe quota book. *clock* (monotonic seconds) and *wall* (epoch seconds) are injectable."""

    def __init__(self, settings: LimitSettings | None = None, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time, max_keys: int = 5000) -> None:
        self.settings = settings or LimitSettings()
        self._clock, self._wall, self._max_keys = clock, wall, max_keys
        self._lock = threading.Lock()
        self._windows: dict[tuple[str, str, str, str], SlidingWindow] = {}   # (scope, key, kind, period)
        self._global: dict[str, tuple[int, int]] = {}                          # kind -> (utc_day, used)

    # -- helpers (lock held) -------------------------------------------------
    def _limit(self, scope: str, kind: str, period: str) -> int:
        _label, per_min, per_day, _glob = KINDS[kind]
        base = getattr(self.settings, per_min if period == "minute" else per_day)
        return base * self.settings.ip_factor if scope == "ip" else base

    def _window(self, scope: str, key: str, kind: str, period: str) -> SlidingWindow:
        wk = (scope, key, kind, period)
        w = self._windows.get(wk)
        if w is None:
            if len(self._windows) >= self._max_keys:
                self._sweep()
            w = self._windows[wk] = SlidingWindow(self._limit(scope, kind, period),
                                                  MINUTE_S if period == "minute" else DAY_S)
        return w

    def _sweep(self) -> None:
        now = self._clock()
        for wk in [k for k, w in self._windows.items() if w.empty(now)]:
            del self._windows[wk]

    def _utc_day(self) -> int:
        return int(self._wall() // DAY_S)

    def _seconds_to_utc_midnight(self) -> float:
        return (self._utc_day() + 1) * DAY_S - self._wall()

    def global_used(self, kind: str) -> int:
        with self._lock:
            day, used = self._global.get(kind, (self._utc_day(), 0))
            return used if day == self._utc_day() else 0

    # -- public ---------------------------------------------------------------
    def consume(self, session_id: str, ip: str, kinds: tuple[str, ...]) -> Denial | None:
        """Atomically check then charge every kind. Returns the denial that waits longest, or None (charged)."""
        with self._lock:
            now = self._clock()
            day = self._utc_day()
            worst: Denial | None = None
            plan: list[SlidingWindow] = []
            for kind in kinds:
                for scope, key in (("session", session_id), ("ip", ip)):
                    for period in ("minute", "day"):
                        w = self._window(scope, key, kind, period)
                        wait = w.wait(now)
                        plan.append(w)
                        if wait > 0 and (worst is None or wait > worst.retry_after_s):
                            worst = Denial(kind, scope, period, max(1, math.ceil(wait)))
                g_day, used = self._global.get(kind, (day, 0))
                if g_day != day:
                    g_day, used = day, 0
                self._global[kind] = (g_day, used)
                if used >= getattr(self.settings, KINDS[kind][3]):
                    wait = self._seconds_to_utc_midnight()
                    if worst is None or wait > worst.retry_after_s:
                        worst = Denial(kind, "global", "day", max(1, math.ceil(wait)))
            if worst is not None:
                return worst
            for w in plan:
                w.add(now)
            for kind in kinds:
                g_day, used = self._global[kind]
                self._global[kind] = (g_day, used + 1)
            return None


# ---------------------------------------------------------------------------
# Concurrency: non-waiting semaphores. asyncio.Semaphore.acquire never yields when a slot is free,
# and `locked()` plus `acquire()` with no await between them is atomic on one event loop.
# ---------------------------------------------------------------------------

class SlotPool:
    def __init__(self, size: int) -> None:
        self.size = size
        self._sem = asyncio.Semaphore(size)

    def try_acquire(self) -> bool:
        if self._sem.locked():
            return False
        # Free slot: acquire() completes without suspending, so run it eagerly.
        coro = self._sem.acquire()
        try:
            coro.send(None)
        except StopIteration:
            return True
        coro.close()      # would have waited (cannot happen after the locked() check)
        return False

    def release(self) -> None:
        self._sem.release()

    @property
    def in_use(self) -> int:
        return self.size - self._sem._value  # noqa: SLF001  (diagnostics and tests only)


# ---------------------------------------------------------------------------
# Process state, configured once by main.py at import in demo mode
# ---------------------------------------------------------------------------

_settings = LimitSettings()
_limiter = Limiter(_settings)
_llm_pool: SlotPool | None = None
_audio_pool: SlotPool | None = None


def configure(settings: LimitSettings | None = None, limiter: Limiter | None = None) -> None:
    global _settings, _limiter, _llm_pool, _audio_pool
    _settings = settings or load_limit_settings()
    _limiter = limiter or Limiter(_settings)
    _llm_pool = SlotPool(_settings.llm_concurrency)
    _audio_pool = SlotPool(_settings.audio_concurrency)


def current_settings() -> LimitSettings:
    return _settings


def current_limiter() -> Limiter:
    return _limiter


def pools() -> tuple[SlotPool, SlotPool]:
    global _llm_pool, _audio_pool
    if _llm_pool is None:
        _llm_pool = SlotPool(_settings.llm_concurrency)
    if _audio_pool is None:
        _audio_pool = SlotPool(_settings.audio_concurrency)
    return _llm_pool, _audio_pool


def demo_limits_active() -> bool:
    return demo_config.demo_enabled()


# ---------------------------------------------------------------------------
# Route table
# ---------------------------------------------------------------------------

# path -> (methods, kinds charged, needs LLM slot, needs audio slot, body cap class)
_ROUTES: dict[str, tuple[frozenset[str], tuple[str, ...], bool, bool]] = {
    "/rag/answer": (frozenset({"POST"}), ("q",), True, False),
    "/audio/stt": (frozenset({"POST"}), ("stt",), False, True),
    "/audio/transcribe": (frozenset({"POST"}), ("q", "stt", "tts"), True, True),
    "/tts/stream": (frozenset({"GET", "POST"}), ("tts",), False, True),
}
AUDIO_PATHS = frozenset({"/audio/stt", "/audio/transcribe"})


def _limit_response(status: int, detail: str, retry_after_s: int, **extra) -> JSONResponse:
    return JSONResponse({"detail": detail, "error": detail, "retry_after_s": retry_after_s, **extra},
                        status_code=status, headers={"Retry-After": str(retry_after_s)})


def too_large(detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=413)


# ---------------------------------------------------------------------------
# Body size cap
# ---------------------------------------------------------------------------

class _BodyTooLarge(Exception):
    pass


class DemoBodyCapMiddleware:
    """413 for a body over the cap: by Content-Length before reading, or while streaming (chunked)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @staticmethod
    def cap_for(scope: Scope) -> int:
        s = current_settings()
        return s.max_audio_body_bytes if _route_path(scope).rstrip("/") in AUDIO_PATHS else s.max_json_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        cap = self.cap_for(scope)
        declared = None
        for k, v in scope.get("headers", []):
            if k == b"content-length":
                declared = v.decode("latin-1").strip()
        if declared is not None and (not declared.isdigit() or int(declared) > cap):
            await too_large("Request body is too large")(scope, receive, send)
            return

        seen = 0
        exceeded = False
        replied = False

        async def capped_receive() -> Message:
            nonlocal seen, exceeded
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > cap:
                    exceeded = True
                    raise _BodyTooLarge()
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal replied
            if not exceeded:
                await send(message)
                return
            if not replied:      # the app's own reply (for example FastAPI's 400 for a parse error) is replaced
                replied = True
                await too_large("Request body is too large")(scope, receive, send)

        try:
            await self.app(scope, capped_receive, guarded_send)
        except _BodyTooLarge:
            pass
        if exceeded and not replied:
            await too_large("Request body is too large")(scope, receive, send)


# ---------------------------------------------------------------------------
# Limit middleware
# ---------------------------------------------------------------------------

def _text_from_json(body: bytes, field: str) -> str | None:
    try:
        data = json.loads(body)
    except ValueError:
        return None
    value = data.get(field) if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


class DemoLimitMiddleware:
    """Length caps, rate limits and budgets, then concurrency slots held until the response ends."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        route = _ROUTES.get(_route_path(scope).rstrip("/"))
        if route is None or scope.get("method") not in route[0]:
            await self.app(scope, receive, send)
            return
        try:
            receive, early = await self._lengths(scope, receive)
        except Exception:
            logger.error("demo length check failed; denying")
            early = _limit_response(503, BUSY_MESSAGE, BUSY_RETRY_AFTER_S)
        if early is not None:
            await early(scope, receive, send)
            return

        _, kinds, needs_llm, needs_audio = route
        session_id = (scope.get("state") or {}).get("demo_session_id")
        if not session_id:
            await JSONResponse(demo_auth.AUTH_REQUIRED, status_code=401)(scope, receive, send)
            return
        ip = demo_auth.client_ip(Request(scope))
        denial = None
        try:
            denial = current_limiter().consume(session_id, ip, kinds)
        except Exception:
            logger.error("demo limiter failed; denying")
            await _limit_response(503, BUSY_MESSAGE, BUSY_RETRY_AFTER_S)(scope, receive, send)
            return
        if denial is not None:
            logger.warning("demo_limit kind=%s scope=%s period=%s retry_after=%d session=%s",
                           denial.kind, denial.scope, denial.period, denial.retry_after_s,
                           demo_auth.safe_id(session_id))
            await _limit_response(429, denial.message, denial.retry_after_s, scope=denial.scope)(scope, receive, send)
            return

        llm_pool, audio_pool = pools()
        held: list[SlotPool] = []
        for needed, pool in ((needs_llm, llm_pool), (needs_audio, audio_pool)):
            if not needed:
                continue
            if not pool.try_acquire():
                for p in held:
                    p.release()
                logger.warning("demo_busy pool=%s", "llm" if pool is llm_pool else "audio")
                await _limit_response(503, BUSY_MESSAGE, BUSY_RETRY_AFTER_S)(scope, receive, send)
                return
            held.append(pool)
        try:
            await self.app(scope, receive, send)   # returns when the stream ends, fails or the client disconnects
        finally:
            for p in held:
                p.release()

    @staticmethod
    async def _lengths(scope: Scope, receive: Receive) -> tuple[Receive, JSONResponse | None]:
        """413 for an over-long question or TTS text. JSON bodies are already capped, so buffering is bounded."""
        path = _route_path(scope).rstrip("/")
        s = current_settings()
        if path == "/tts/stream" and scope.get("method") == "GET":
            qs = parse_qs(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
            text = (qs.get("text") or [""])[0]
            if len(text) > s.max_tts_chars:
                return receive, too_large(f"Text is too long for the demo (limit {s.max_tts_chars} characters)")
            return receive, None
        if path not in ("/rag/answer", "/tts/stream"):
            return receive, None
        chunks: list[Message] = []
        body = b""
        while True:
            message = await receive()
            chunks.append(message)
            if message["type"] != "http.request":
                break
            body += message.get("body", b"")
            if not message.get("more_body", False):
                break
            if len(body) > s.max_json_bytes:
                break

        async def replay() -> Message:
            if chunks:
                return chunks.pop(0)
            return await receive()

        field, cap, what = (("question", s.max_question_chars, "Question") if path == "/rag/answer"
                            else ("text", s.max_tts_chars, "Text"))
        value = _text_from_json(body, field)
        if value is not None and len(value) > cap:
            return replay, too_large(f"{what} is too long for the demo (limit {cap} characters)")
        return replay, None


# ---------------------------------------------------------------------------
# Helpers used by routes
# ---------------------------------------------------------------------------

def demo_audio_cap(default: int) -> int:
    """Effective audio size cap: the demo cap in demo mode, else *default* (local limits unchanged)."""
    return current_settings().max_audio_bytes if demo_limits_active() else default
