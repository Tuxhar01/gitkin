# backend/tools/diagnose_gemini.py - manual Gemini_Diagnosis_Tool (Requirement 48).
#
# Run from backend/:  python -m tools.diagnose_gemini
# Never collected or imported as a test module. Reads Settings only; never writes .env.
# Keys travel only in headers (x-goog-api-key native, Authorization compat). Every string is
# sanitized before it is stored or printed. At most MAX_CALLS provider calls in total.
#
# Exit codes: 0 report written; 2 settings incomplete.

from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

NATIVE_BASE = "https://generativelanguage.googleapis.com/v1beta"
MAX_CALLS = 15
MAX_ALTERNATIVES = 2
BACKOFF_S = 2.0
TIMEOUT_S = 30.0
RESULTS_DIR = Path(__file__).resolve().parent.parent / "tests" / "eval" / "results"

MODEL_UNAVAILABLE = "model unavailable"
UNSUPPORTED_ENDPOINT = "unsupported endpoint"
INVALID_CONFIG = "invalid config"
QUOTA_EXHAUSTED = "quota exhausted"
ACCOUNT_RESTRICTION = "account or billing restriction"
PROVIDER_OVERLOAD = "provider overload"
PARAMETER_INCOMPATIBILITY = "parameter incompatibility"
NETWORK_TIMEOUT = "network timeout"
CATEGORIES = (MODEL_UNAVAILABLE, UNSUPPORTED_ENDPOINT, INVALID_CONFIG, QUOTA_EXHAUSTED,
              ACCOUNT_RESTRICTION, PROVIDER_OVERLOAD, PARAMETER_INCOMPATIBILITY, NETWORK_TIMEOUT)
TRANSIENT = (PROVIDER_OVERLOAD, NETWORK_TIMEOUT, QUOTA_EXHAUSTED)

_KEY_PATTERNS = (
    re.compile(r"(?i)([?&;\s]|^)(key|api[_-]?key|access_token)=[^&\s'\"]*"),
    re.compile(r"AIza[0-9A-Za-z_\-]{10,}"),
    re.compile(r"(?i)bearer\s+[0-9A-Za-z._\-]{8,}"),
    re.compile(r"(?i)x-goog-api-key['\"]?\s*[:=]\s*['\"]?[^\s,'\"]+"),
)
_PARAM_WORDS = ("schema", "response_format", "responsemimetype", "generationconfig", "max_tokens",
                "maxoutputtokens", "unknown name", "invalid json payload", "field", "parameter")
_CONFIG_WORDS = ("api key", "api_key", "base url", "model", "location", "unauthenticated")


def sanitize(text: object, key: str | None = None, limit: int = 200) -> str:
    """Remove the key value, key= query text and key-shaped tokens; truncate."""
    out = str(text)
    if key:
        out = out.replace(key, "[redacted]")
    for pattern in _KEY_PATTERNS:
        out = pattern.sub(lambda m: (m.group(1) if m.lastindex and m.group(1) in "?&; \t\n" else "") + "[redacted]", out)
    out = " ".join(out.split())
    return out if len(out) <= limit else out[:limit] + "..."


def sanitize_url(url: object, key: str | None = None) -> str:
    """Drop the query and fragment, then sanitize."""
    return sanitize(str(url).split("?", 1)[0].split("#", 1)[0], key)


def classify(http_status: int | None, error_status: str | None = None, message: str | None = None,
             *, timeout: bool = False, model_listed: bool | None = None) -> str:
    """Map one failure to exactly one category (design table)."""
    status = (error_status or "").upper()
    msg = (message or "").lower()
    if timeout or http_status in (408, 504) or status == "DEADLINE_EXCEEDED":
        return NETWORK_TIMEOUT
    if http_status is None:
        return NETWORK_TIMEOUT  # connection error: no HTTP response at all
    if http_status == 429 or status == "RESOURCE_EXHAUSTED":
        return QUOTA_EXHAUSTED
    if http_status == 503 or status == "UNAVAILABLE":
        return PROVIDER_OVERLOAD
    if http_status == 403 or status == "PERMISSION_DENIED" or status == "FAILED_PRECONDITION":
        return ACCOUNT_RESTRICTION
    if http_status == 404 or status == "NOT_FOUND":
        if model_listed or "model" in msg:
            return MODEL_UNAVAILABLE
        return UNSUPPORTED_ENDPOINT
    if http_status == 401 or status == "UNAUTHENTICATED":
        return INVALID_CONFIG
    if http_status == 400 or status == "INVALID_ARGUMENT":
        if any(w in msg for w in ("api key", "api_key", "base url")):
            return INVALID_CONFIG
        if any(w in msg for w in _PARAM_WORDS):
            return PARAMETER_INCOMPATIBILITY
        if any(w in msg for w in _CONFIG_WORDS):
            return INVALID_CONFIG
        return PARAMETER_INCOMPATIBILITY
    if http_status >= 500:
        return PROVIDER_OVERLOAD
    return INVALID_CONFIG


@dataclass
class CallRecord:
    check: int
    style: str          # "compat" or "native"
    operation: str
    model: str
    http_status: int | None
    provider_status: str
    category: str       # "" on success
    latency_ms: int
    success: bool
    note: str = ""


class BudgetExceeded(RuntimeError):
    pass


class CallBudget:
    def __init__(self, limit: int = MAX_CALLS) -> None:
        self.limit = limit
        self.used = 0

    def spend(self) -> None:
        if self.used >= self.limit:
            raise BudgetExceeded(f"call cap of {self.limit} reached")
        self.used += 1


@dataclass
class Diagnosis:
    configured_model: str
    records: list[CallRecord] = field(default_factory=list)
    compat_model_count: int | None = None
    compat_model_listed: bool | None = None
    native_model_count: int | None = None
    native_generate_models: list[str] = field(default_factory=list)
    native_model_listed: bool | None = None
    compat_generation_ok: bool = False
    native_working_models: list[str] = field(default_factory=list)
    structured_ok: bool | None = None
    structured_model: str = ""
    calls_used: int = 0

    @property
    def outcome(self) -> str:
        native = bool(self.native_working_models)
        if native and not self.compat_generation_ok:
            return "native works and compat does not"
        if self.compat_generation_ok:
            return "compat works" + (" and native works" if native else " and native does not")
        return "no working path"


def _strip_models(name: str) -> str:
    return name[len("models/"):] if name.startswith("models/") else name


def _native_error(resp: httpx.Response, key: str) -> tuple[str, str]:
    try:
        err = resp.json().get("error", {})
        if not isinstance(err, dict):
            err = {}
    except Exception:
        err = {}
    return sanitize(err.get("status", ""), key, 60), sanitize(err.get("message", resp.text[:300]), key)


def _compat_error(exc: Exception, key: str) -> tuple[int | None, str, str]:
    status = getattr(exc, "status_code", None)
    body: Any = getattr(exc, "body", None)
    if isinstance(body, list) and body:
        body = body[0]
    err = body.get("error", body) if isinstance(body, dict) else {}
    if not isinstance(err, dict):
        err = {}
    pstatus = sanitize(err.get("status", "") or "", key, 60)
    message = sanitize(err.get("message", "") or str(exc), key)
    return status, pstatus, message


class Runner:
    def __init__(self, *, key: str, compat_client: Any, http: httpx.Client, model: str,
                 sleep: Callable[[float], None] = time.sleep, budget: CallBudget | None = None) -> None:
        self.key = key
        self.compat = compat_client
        self.http = http
        self.budget = budget or CallBudget()
        self.sleep = sleep
        self.diag = Diagnosis(configured_model=model)

    # -- one metered call; retries a transient failure at most once, after a backoff --
    def _attempt(self, check: int, style: str, op: str, model: str,
                 fn: Callable[[], tuple[bool, int | None, str, str, bool, Any]],
                 model_listed: bool | None) -> tuple[bool, Any]:
        for attempt in range(2):
            try:
                self.budget.spend()
            except BudgetExceeded:
                self.diag.records.append(CallRecord(check, style, op, model, None, "", "", 0, False,
                                                    "skipped: call cap reached"))
                return False, None
            started = time.perf_counter()
            ok, http_status, pstatus, message, timed_out, payload = fn()
            latency = int((time.perf_counter() - started) * 1000)
            category = "" if ok else classify(http_status, pstatus, message, timeout=timed_out,
                                              model_listed=model_listed)
            self.diag.records.append(CallRecord(check, style, op, model, http_status, pstatus, category,
                                                latency, ok, "" if ok else message + (" (retry)" if attempt else "")))
            if ok or category not in TRANSIENT or attempt == 1:
                return ok, payload
            self.sleep(BACKOFF_S)
        return False, None

    def _native_headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.key, "Content-Type": "application/json"}

    def _native_call(self, method: str, url: str, **kw: Any) -> tuple[bool, int | None, str, str, bool, Any]:
        try:
            resp = self.http.request(method, url, headers=self._native_headers(), timeout=TIMEOUT_S, **kw)
        except httpx.TimeoutException as exc:
            return False, None, "", sanitize(type(exc).__name__, self.key), True, None
        except httpx.HTTPError as exc:
            return False, None, "", sanitize(type(exc).__name__, self.key), False, None
        if resp.status_code == 200:
            try:
                return True, 200, "", "", False, resp.json()
            except Exception:
                return False, 200, "", "response was not JSON", False, None
        pstatus, message = _native_error(resp, self.key)
        return False, resp.status_code, pstatus, message, False, None

    def _compat_call(self, fn: Callable[[], Any]) -> tuple[bool, int | None, str, str, bool, Any]:
        try:
            return True, 200, "", "", False, fn()
        except Exception as exc:
            name = type(exc).__name__
            if "Timeout" in name:
                return False, None, "", sanitize(name, self.key), True, None
            status, pstatus, message = _compat_error(exc, self.key)
            if status is None:
                return False, None, "", sanitize(name, self.key), False, None
            return False, status, pstatus, message, False, None

    # -- the five checks --
    def check1_compat_discovery(self) -> None:
        ok, data = self._attempt(1, "compat", "models.list", "-", lambda: self._compat_call(
            lambda: [m.id for m in self.compat.models.list()]), None)
        if ok:
            ids = [_strip_models(i) for i in data]
            self.diag.compat_model_count = len(ids)
            self.diag.compat_model_listed = _strip_models(self.diag.configured_model) in ids

    def check2_compat_generation(self) -> None:
        model = self.diag.configured_model
        ok, _ = self._attempt(2, "compat", "chat.completions", model, lambda: self._compat_call(
            lambda: self.compat.chat.completions.create(
                model=model, messages=[{"role": "user", "content": "Reply with OK"}], max_tokens=16)),
            self.diag.compat_model_listed)
        self.diag.compat_generation_ok = ok

    def check3_native_discovery(self) -> None:
        names: list[str] = []
        generate: list[str] = []
        token: str | None = None
        for _ in range(5):  # page cap; the call budget also applies
            params: dict[str, Any] = {"pageSize": 1000}
            if token:
                params["pageToken"] = token
            ok, data = self._attempt(3, "native", "models.list", "-", lambda p=params: self._native_call(
                "GET", f"{NATIVE_BASE}/models", params=p), None)
            if not ok:
                return
            for m in data.get("models", []):
                name = _strip_models(str(m.get("name", "")))
                names.append(name)
                if "generateContent" in (m.get("supportedGenerationMethods") or []):
                    generate.append(name)
            token = data.get("nextPageToken")
            if not token:
                break
        self.diag.native_model_count = len(names)
        self.diag.native_generate_models = generate
        self.diag.native_model_listed = _strip_models(self.diag.configured_model) in generate

    def _alternatives(self) -> list[str]:
        configured = _strip_models(self.diag.configured_model)
        pool = [m for m in self.diag.native_generate_models if m != configured]

        def rank(m: str) -> tuple[int, int, str]:
            low = m.lower()
            stable = not any(t in low for t in ("preview", "exp", "latest", "thinking", "-0"))
            tier = 0 if "flash-lite" not in low and "flash" in low else 1 if "flash-lite" in low else 2
            tts = any(t in low for t in ("tts", "image", "embed", "audio", "live", "robotics", "computer"))
            return (tts, not stable, tier, m)  # type: ignore[return-value]
        return sorted(pool, key=rank)[:MAX_ALTERNATIVES]

    def _generate(self, check: int, model: str, body: dict[str, Any]) -> tuple[bool, Any]:
        listed = (model in self.diag.native_generate_models) if self.diag.native_generate_models else None
        return self._attempt(check, "native", "generateContent", model, lambda: self._native_call(
            "POST", f"{NATIVE_BASE}/models/{model}:generateContent", json=body), listed)

    def check4_native_generation(self) -> None:
        body = {"contents": [{"parts": [{"text": "Reply with OK"}]}]}
        configured = _strip_models(self.diag.configured_model)
        candidates = [configured]
        ok, _ = self._generate(4, configured, body)
        if ok:
            self.diag.native_working_models.append(configured)
            return
        if self.diag.native_generate_models:
            for alt in self._alternatives():
                ok, _ = self._generate(4, alt, body)
                if ok:
                    self.diag.native_working_models.append(alt)
                    return
                candidates.append(alt)

    def check5_native_structured(self) -> None:
        if not self.diag.native_working_models:
            return
        model = self.diag.native_working_models[0]
        self.diag.structured_model = model
        body = {
            "contents": [{"parts": [{"text": 'Return JSON with status "ok" and a one-item claims list.'}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": {"type": "OBJECT", "properties": {
                    "status": {"type": "STRING"}, "claims": {"type": "ARRAY", "items": {"type": "STRING"}}},
                    "required": ["status", "claims"]},
            },
        }
        ok, data = self._generate(5, model, body)
        valid = False
        if ok:
            try:
                text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                valid = isinstance(json.loads(text), dict)
            except Exception:
                valid = False
            if not valid:
                self.diag.records[-1].note = "reply was not valid JSON"
        self.diag.structured_ok = valid

    def run(self) -> Diagnosis:
        for step in (self.check1_compat_discovery, self.check2_compat_generation,
                     self.check3_native_discovery, self.check4_native_generation,
                     self.check5_native_structured):
            step()
        self.diag.calls_used = self.budget.used
        return self.diag


def render_markdown(d: Diagnosis, stamp: str) -> str:
    def cell(v: object) -> str:
        return str(v if v not in (None, "") else "-").replace("|", "/")
    lines = [
        "# Phase 9 Gemini diagnosis", "",
        f"Run at {stamp}. Configured model: `{d.configured_model}`. Provider calls used: {d.calls_used} of {MAX_CALLS}.",
        "Keys were sent only in headers; error text is sanitized and truncated.", "",
        "## Calls", "",
        "| # | Style | Operation | Model | HTTP | Provider status | Category | Latency ms | Result |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in d.records:
        lines.append(f"| {r.check} | {r.style} | {r.operation} | {cell(r.model)} | {cell(r.http_status)} | "
                     f"{cell(r.provider_status)} | {cell(r.category)} | {r.latency_ms} | "
                     f"{'success' if r.success else 'failure'} |")
    failures = [r for r in d.records if not r.success and r.note]
    if failures:
        lines += ["", "## Sanitized error text", ""]
        lines += [f"- check {r.check}, {r.style} {r.operation}, {cell(r.model)}: {r.note}" for r in failures]
    lines += [
        "", "## Findings", "",
        f"- Compat discovery: {cell(d.compat_model_count)} models; configured model listed: {cell(d.compat_model_listed)}.",
        f"- Compat generation: {'worked' if d.compat_generation_ok else 'failed'}.",
        f"- Native discovery: {cell(d.native_model_count)} models; {len(d.native_generate_models)} support generateContent; "
        f"configured model among them: {cell(d.native_model_listed)}.",
        f"- Native generation worked for: {', '.join(d.native_working_models) or 'none'}.",
        f"- Native structured JSON output: "
        f"{'not run' if d.structured_ok is None else ('worked' if d.structured_ok else 'failed')}"
        f"{' on ' + d.structured_model if d.structured_model else ''}.",
        "", "## Outcome", "", f"**{d.outcome}**", "",
    ]
    return "\n".join(lines)


def write_report(d: Diagnosis, directory: Path = RESULTS_DIR) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md, js = directory / "phase9_gemini_diagnosis.md", directory / "phase9_gemini_diagnosis.json"
    md.write_text(render_markdown(d, stamp), encoding="utf-8")
    payload = asdict(d)
    payload["outcome"] = d.outcome
    payload["run_at"] = stamp
    js.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return md, js


def main() -> int:
    import openai
    from config import Settings

    settings = Settings()
    if settings.fallback_missing:
        print("Missing fallback settings: " + ", ".join(settings.fallback_missing))
        return 2
    key = settings.llm_fallback_api_key
    compat = openai.OpenAI(api_key=key, base_url=settings.llm_fallback_base_url, timeout=TIMEOUT_S, max_retries=0)
    try:
        with httpx.Client() as http:
            diag = Runner(key=key, compat_client=compat, http=http, model=settings.llm_fallback_model).run()
    except Exception as exc:  # never print raw exception text: it may carry the key
        print("Diagnosis aborted: " + sanitize(type(exc).__name__, key))
        return 1
    md, js = write_report(diag)
    for r in diag.records:
        print(f"[{r.check}] {r.style} {r.operation} {r.model} http={r.http_status} "
              f"{r.category or 'ok'} {r.latency_ms}ms")
    print(f"Outcome: {diag.outcome}")
    print(f"Report: {md.name}, {js.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
