# backend/tools/validate_providers.py - manual Validation_Tool for the Phase 11 provider candidates.
#
# Run from backend/:  python -m tools.validate_providers [--only groq_120b,cf_120b] [--skip-questions]
# Never collected or imported by pytest (the offline tests import it only for its pure helpers).
# Never writes .env. Reads credentials from Settings (Groq) and backend/.env (the others), and
# prints or stores none of their values. The Cloudflare account id is redacted as <account_id>.
#
# Every question goes through the unmodified RAG_Engine (retrieval, prompt, Evidence_Verifier) on the
# eval fixture store, with the candidate's client injected as the only provider.
#
# Exit codes: 0 at least one candidate produced verified answers; 1 none did; 2 settings missing.

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx
import openai
from dotenv import dotenv_values

from tools.diagnose_gemini import (ACCOUNT_RESTRICTION, INVALID_CONFIG, MODEL_UNAVAILABLE,
                                   NETWORK_TIMEOUT, PARAMETER_INCOMPATIBILITY, PROVIDER_OVERLOAD,
                                   QUOTA_EXHAUSTED, UNSUPPORTED_ENDPOINT, classify)

BACKEND = Path(__file__).resolve().parents[1]
RESULTS = BACKEND / "tests" / "eval" / "results"
OUT_STEM = "phase11_provider_validation"
QUESTION_IDS = ("q01", "q04")
DEFAULT_CALL_BUDGET = 8
OPENROUTER_CALL_BUDGET = 6
GROQ_TOKEN_CAP = 15_000
GROQ_PACE_S = 62.0
HTTP_TIMEOUT_S = 60.0
# Failures that end the candidate at once (clear unavailability or eligibility problem).
STOP_CATEGORIES = (MODEL_UNAVAILABLE, UNSUPPORTED_ENDPOINT, INVALID_CONFIG, ACCOUNT_RESTRICTION)
TRANSIENT_CATEGORIES = (PROVIDER_OVERLOAD, NETWORK_TIMEOUT, QUOTA_EXHAUSTED)
ACCOUNT_PLACEHOLDER = "<account_id>"
# Workers AI cuts output at 256 tokens unless max_tokens is sent (seen live: completion_tokens == 256 and an
# unparseable contract), so its engine calls carry an explicit limit.
CF_ENGINE_EXTRA = {"max_tokens": 4096}


# ---------------------------------------------------------------------------
# Sanitizing
# ---------------------------------------------------------------------------

_PATTERNS = (
    re.compile(r"(?i)bearer\s+[0-9A-Za-z._\-]{8,}"),
    re.compile(r"\b(?:gsk|csk|sk-or-v1|sk|AIza)[_\-]?[0-9A-Za-z_\-]{16,}"),
    re.compile(r"\borg_[0-9A-Za-z]{8,}"),
    re.compile(r"(?i)([?&]|\b)(api[_-]?key|key|access_token)=[^&\s'\"]+"),
    re.compile(r"\b[0-9a-fA-F]{32}\b"),   # 32-hex ids (Cloudflare account and similar)
)
_HEADER_WORDS = re.compile(r"(?i)ratelimit|rate-limit|retry-after|neuron|quota|remaining|usage|limit")
_HEADER_DENY = re.compile(r"(?i)cookie|authorization|set-cookie|token-id|request-id")


class Redactor:
    """Removes secret values, the account id and key-shaped tokens from any string."""

    def __init__(self, secrets: list[str | None] | tuple[str | None, ...] = (), account_id: str | None = None) -> None:
        self.secrets = sorted({s for s in secrets if s and len(s) >= 6}, key=len, reverse=True)
        self.account_id = account_id if account_id and len(account_id) >= 6 else None

    def text(self, value: object, limit: int = 240) -> str:
        out = str(value)
        if self.account_id:
            out = out.replace(self.account_id, ACCOUNT_PLACEHOLDER)
        for secret in self.secrets:
            out = out.replace(secret, "[redacted]")
        for pattern in _PATTERNS:
            out = pattern.sub(lambda m: "[redacted]" if m.lastindex is None else m.group(1) + "[redacted]", out)
        out = " ".join(out.split())
        return out if len(out) <= limit else out[:limit] + "..."

    def scrub(self, obj, limit: int = 400):
        """Sanitize every string inside a JSON-like structure."""
        if isinstance(obj, str):
            return self.text(obj, limit)
        if isinstance(obj, dict):
            return {self.text(k, 80): self.scrub(v, limit) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [self.scrub(v, limit) for v in obj]
        return obj

    def leaks(self, text: str) -> list[str]:
        """Names of secret kinds still present in *text* (never the values)."""
        found = [f"secret#{i}" for i, s in enumerate(self.secrets) if s in text]
        if self.account_id and self.account_id in text:
            found.append("account_id")
        return found


def safe_headers(headers) -> dict[str, str]:
    """Rate-limit style response headers only (names containing limit, quota, neuron, ...)."""
    out: dict[str, str] = {}
    for name, value in dict(headers or {}).items():
        low = str(name).lower()
        if _HEADER_WORDS.search(low) and not _HEADER_DENY.search(low):
            out[low] = str(value)[:60]
    return out


# ---------------------------------------------------------------------------
# Zero-price check and OpenRouter model choice
# ---------------------------------------------------------------------------

def _price(value) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def is_zero_price(pricing) -> bool:
    """True only when ``prompt`` and ``completion`` are present and equal zero, and every other priced
    field present is also zero. A missing field, a negative value (OpenRouter uses -1 for variable
    pricing) or a non-number is not free."""
    if not isinstance(pricing, dict):
        return False
    for name in ("prompt", "completion"):
        value = _price(pricing.get(name))
        if value is None or value != 0:
            return False
    for name, raw in pricing.items():
        if name in ("prompt", "completion") or raw in (None, ""):
            continue
        value = _price(raw)
        if value is None or value != 0:
            return False
    return True


def _supports_json(model: dict) -> bool:
    params = model.get("supported_parameters") or []
    return "response_format" in params or "structured_outputs" in params


def _is_text_chat(model: dict) -> bool:
    """Text in, text out. A listing without ``architecture`` is accepted; one that names modalities must be text only."""
    arch = model.get("architecture")
    if not isinstance(arch, dict):
        return True
    out = arch.get("output_modalities")
    inp = arch.get("input_modalities")
    if isinstance(out, list) and out != ["text"]:
        return False
    return not (isinstance(inp, list) and "text" not in inp)


def select_openrouter_model(models: list[dict], preferred: str) -> tuple[str | None, str]:
    """Pick the OpenRouter model to call: the preferred id when listed at zero price, else one zero-price
    model that supports JSON output (gpt-oss family first). Returns (id or None, reason). Never returns a
    model whose price is not zero."""
    by_id = {m.get("id"): m for m in models if isinstance(m, dict) and m.get("id")}
    wanted = by_id.get(preferred)
    if wanted is not None:
        if is_zero_price(wanted.get("pricing")):
            return preferred, "preferred model listed at zero price"
        reason = "preferred model listed but its price is not zero"
    else:
        reason = "preferred model not listed"
    # ":free" ids (or the router id) only: a zero prompt and completion price does not cover per-request or
    # media charges, so the listing's own free marker is required as well.
    pool = [m for m in by_id.values()
            if is_zero_price(m.get("pricing")) and _supports_json(m) and _is_text_chat(m)
            and (m["id"].endswith(":free") or m["id"] == "openrouter/free")]
    if not pool:
        return None, reason + "; no zero-price model with JSON output found"
    pool.sort(key=lambda m: (0 if "gpt-oss" in m["id"].lower() else 1,
                             0 if "120b" in m["id"].lower() else 1,
                             0 if "structured_outputs" in (m.get("supported_parameters") or []) else 1,
                             -int(m.get("context_length") or 0), m["id"]))
    return pool[0]["id"], reason + "; replacement chosen from zero-price models with JSON output"


def pick_sambanova_model(ids: list[str], preferred: str = "gpt-oss-120b") -> str | None:
    """Only an id that ``/models`` lists: the exact id, else a case-insensitive match, else a 120b gpt-oss id."""
    if preferred in ids:
        return preferred
    for mid in ids:
        if mid.lower() == preferred.lower():
            return mid
    for mid in sorted(ids):
        low = mid.lower()
        if "gpt-oss" in low and "120b" in low:
            return mid
    return None


# ---------------------------------------------------------------------------
# Call budget and candidates
# ---------------------------------------------------------------------------

class BudgetExceeded(RuntimeError):
    pass


class Budget:
    def __init__(self, limit: int) -> None:
        self.limit, self.used = limit, 0

    @property
    def left(self) -> int:
        return self.limit - self.used

    def spend(self, n: int = 1) -> None:
        if self.used + n > self.limit:
            raise BudgetExceeded(f"generation call cap of {self.limit} reached")
        self.used += n


@dataclass
class Candidate:
    id: str
    label: str
    model: str
    base_url: str
    key: str
    kind: str                      # groq | cloudflare | sambanova | openrouter
    budget: int = DEFAULT_CALL_BUDGET
    is_120b: bool = True
    display_url: str = ""
    extra: dict = field(default_factory=dict)   # request fields added to every engine call (e.g. max_tokens)
    notes: list[str] = field(default_factory=list)

    @property
    def is_groq(self) -> bool:
        return self.kind == "groq"


def build_candidates(env: dict[str, str | None], groq_key: str | None) -> tuple[list[Candidate], list[dict]]:
    """Candidates in test order, plus records for the ones that cannot run (missing credentials)."""
    candidates: list[Candidate] = []
    skipped: list[dict] = []
    groq_url = "https://api.groq.com/openai/v1"
    if groq_key:
        candidates.append(Candidate("groq_120b", "Groq gpt-oss-120b (baseline)", "openai/gpt-oss-120b", groq_url,
                                    groq_key, "groq", display_url=groq_url))
        candidates.append(Candidate("groq_20b", "Groq gpt-oss-20b", "openai/gpt-oss-20b", groq_url, groq_key,
                                    "groq", is_120b=False, display_url=groq_url))
    else:
        skipped.append({"id": "groq", "reason": "GROQ_API_KEY not set"})
    account, cf_token = env.get("CF_ACCOUNT_ID"), env.get("CF_API_TOKEN")
    if account and cf_token:
        base = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1"
        candidates.append(Candidate("cf_120b", "Cloudflare Workers AI gpt-oss-120b", "@cf/openai/gpt-oss-120b", base,
                                    cf_token, "cloudflare", extra=dict(CF_ENGINE_EXTRA),
                                    display_url=f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_PLACEHOLDER}/ai/v1"))
    else:
        skipped.append({"id": "cf_120b", "reason": "CF_ACCOUNT_ID or CF_API_TOKEN not set"})
    if env.get("SAMBANOVA_API_KEY"):
        url = "https://api.sambanova.ai/v1"
        candidates.append(Candidate("samba_120b", "SambaNova gpt-oss-120b", "gpt-oss-120b", url,
                                    env["SAMBANOVA_API_KEY"], "sambanova", display_url=url))
    else:
        skipped.append({"id": "samba_120b", "reason": "SAMBANOVA_API_KEY not set"})
    if env.get("OPENROUTER_API_KEY"):
        url = "https://openrouter.ai/api/v1"
        candidates.append(Candidate("openrouter_free", "OpenRouter gpt-oss-120b:free", "openai/gpt-oss-120b:free", url,
                                    env["OPENROUTER_API_KEY"], "openrouter", budget=OPENROUTER_CALL_BUDGET,
                                    display_url=url))
    else:
        skipped.append({"id": "openrouter_free", "reason": "OPENROUTER_API_KEY not set"})
    return candidates, skipped


def gemini_record(env: dict[str, str | None]) -> dict:
    enabled = bool(env.get("LLM_FALLBACK_API_KEY"))
    return {"id": "gemini", "label": "Google Gemini (OpenAI-compatible)", "tested": False,
            "verdict": "disabled", "failure_category": None,
            "note": ("LLM_FALLBACK_* is commented out in backend/.env, so Gemini was not called. "
                     "Previously failed about 30 calls (503 or timeout) in Phases 8 and 9; no live verified answer exists.")
            if not enabled else "key present in env but intentionally not tested in Phase 11"}


# ---------------------------------------------------------------------------
# HTTP probes (non-engine)
# ---------------------------------------------------------------------------

def _auth(cand: Candidate) -> dict[str, str]:
    return {"Authorization": f"Bearer {cand.key}", "Content-Type": "application/json"}


def _error_text(resp: httpx.Response) -> tuple[str, str]:
    """(message, provider status string) from an error body, best effort."""
    try:
        body = resp.json()
    except Exception:
        return resp.text[:200], ""
    err = body.get("error", body) if isinstance(body, dict) else {}
    if isinstance(err, dict):
        msg = err.get("message") or err.get("detail") or ""
        return str(msg)[:300], str(err.get("code") or err.get("status") or err.get("type") or "")
    if isinstance(body, dict) and body.get("errors"):
        return json.dumps(body["errors"])[:300], ""
    return str(err)[:300], ""


def categorize(status: int | None, message: str = "", provider_status: str = "", timeout: bool = False) -> str:
    if status == 402:  # payment required: a billing restriction, not a bad key
        return ACCOUNT_RESTRICTION
    return classify(status, provider_status, message, timeout=timeout, model_listed=None)


def get_json(cand: Candidate, url: str, red: Redactor, auth: bool = True) -> dict:
    """GET helper for account endpoints. Returns {status, latency_s, json, headers, error}."""
    started = time.perf_counter()
    try:
        resp = httpx.get(url, headers=_auth(cand) if auth else {}, timeout=30.0)
    except httpx.HTTPError as exc:
        return {"status": None, "latency_s": round(time.perf_counter() - started, 3), "json": None, "headers": {},
                "error": red.text(type(exc).__name__)}
    try:
        data = resp.json()
    except Exception:
        data = None
    out = {"status": resp.status_code, "latency_s": round(time.perf_counter() - started, 3), "json": data,
           "headers": safe_headers(resp.headers)}
    if resp.status_code >= 400:
        msg, _ = _error_text(resp)
        out["error"] = red.text(msg, 160)
    return out


def post_chat(cand: Candidate, body: dict, red: Redactor, budget: Budget) -> dict:
    """One generation call over plain HTTP. Spends one call. Never stores the prompt or the reply text."""
    budget.spend()
    url = cand.base_url.rstrip("/") + "/chat/completions"
    started = time.perf_counter()
    rec: dict = {"request_fields": sorted(k for k in body if k not in ("messages", "model"))}
    try:
        resp = httpx.post(url, headers=_auth(cand), json=body, timeout=HTTP_TIMEOUT_S)
    except httpx.TimeoutException:
        rec.update(status=None, latency_s=round(time.perf_counter() - started, 3), ok=False,
                   category=categorize(None, timeout=True), error="timeout")
        return rec
    except httpx.HTTPError as exc:
        rec.update(status=None, latency_s=round(time.perf_counter() - started, 3), ok=False,
                   category=categorize(None), error=red.text(type(exc).__name__))
        return rec
    rec["latency_s"] = round(time.perf_counter() - started, 3)
    rec["status"] = resp.status_code
    rec["headers"] = safe_headers(resp.headers)
    if resp.status_code != 200:
        msg, pstatus = _error_text(resp)
        rec.update(ok=False, category=categorize(resp.status_code, msg, pstatus), error=red.text(msg, 200))
        if resp.headers.get("retry-after"):
            rec["retry_after"] = resp.headers.get("retry-after")[:20]
        return rec
    try:
        data = resp.json()
        message = data["choices"][0]["message"]
    except Exception:
        rec.update(ok=False, category=PARAMETER_INCOMPATIBILITY, error="200 response without choices[0].message")
        return rec
    usage = data.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    content = message.get("content") or ""
    rec.update(ok=True, model_echo=red.text(data.get("model", ""), 120),
               prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
               total_tokens=usage.get("total_tokens"), reasoning_tokens=details.get("reasoning_tokens"),
               content_nonempty=bool(content.strip()), finish_reason=data["choices"][0].get("finish_reason"), _text=content)
    extra_usage = {k: v for k, v in usage.items() if isinstance(v, (int, float)) and k not in
                   ("prompt_tokens", "completion_tokens", "total_tokens")}
    if extra_usage:
        rec["usage_extra"] = extra_usage
    return rec


def _public(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if not k.startswith("_")}


MINIMAL_BODY = {"messages": [{"role": "user", "content": "Reply with the single word: ok"}], "temperature": 0}
JSON_PROMPT = [{"role": "user", "content": 'Return only a JSON object with keys "ok" (boolean true) and "n" (integer 3).'}]
JSON_SCHEMA_FORMAT = {"type": "json_schema", "json_schema": {
    "name": "probe", "strict": True,
    "schema": {"type": "object", "properties": {"ok": {"type": "boolean"}, "n": {"type": "integer"}},
               "required": ["ok", "n"], "additionalProperties": False}}}


def _json_ok(rec: dict) -> bool:
    if not rec.get("ok"):
        return False
    text = rec.get("_text", "")
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return isinstance(json.loads(text), dict)
    except (json.JSONDecodeError, ValueError):
        return False


def probe_json(cand: Candidate, red: Redactor, budget: Budget) -> dict:
    """Structured JSON generation: json_object first; only if that fails, json_schema, then plain text."""
    attempts: dict[str, dict] = {}
    forms = (("json_object", {"response_format": {"type": "json_object"}}),
             ("json_schema", {"response_format": JSON_SCHEMA_FORMAT}),
             ("plain_text_contract", {}))
    used = None
    for name, extra in forms:
        if budget.left < 1:
            attempts[name] = {"skipped": "call budget exhausted"}
            break
        body = {"model": cand.model, "messages": JSON_PROMPT, "temperature": 0, "max_tokens": 800, **extra}
        if name == "json_schema" and cand.kind == "groq":
            body["max_completion_tokens"] = body.pop("max_tokens")
        rec = post_chat(cand, body, red, budget)
        parsed = _json_ok(rec)
        entry = _public(rec)
        entry["json_parsed"] = parsed
        entry["accepted"] = bool(rec.get("ok"))
        attempts[name] = entry
        if parsed:
            used = name
            break
        if rec.get("category") in TRANSIENT_CATEGORIES and rec.get("status") in (None, 429, 503):
            break  # a transient failure says nothing about the format; do not burn the budget on variants
    return {"attempts": attempts, "mode_that_worked": used,
            "response_format_json_object_accepted": attempts.get("json_object", {}).get("accepted")}


def probe_params(cand: Candidate, red: Redactor, budget: Budget) -> dict:
    """Does the endpoint accept max_tokens and reasoning_effort? One combined call; two single calls only on failure."""
    result: dict = {}
    if budget.left < 1:
        return {"skipped": "call budget exhausted"}
    body = {"model": cand.model, "messages": MINIMAL_BODY["messages"], "max_tokens": 300, "reasoning_effort": "low"}
    rec = post_chat(cand, body, red, budget)
    result["combined"] = _public(rec)
    if rec.get("ok"):
        done = rec.get("completion_tokens")
        result["max_tokens"] = {"accepted": True, "honored_hint": (done is not None and done <= 300)}
        result["reasoning_effort"] = {"accepted": True, "note": "accepted; whether it is applied cannot be proven from one call"}
        return result
    if rec.get("category") != PARAMETER_INCOMPATIBILITY or budget.left < 2:
        result["max_tokens"] = result["reasoning_effort"] = {"accepted": None, "note": "combined call failed: " + str(rec.get("category"))}
        return result
    for name in ("max_tokens", "reasoning_effort"):
        single = {"model": cand.model, "messages": MINIMAL_BODY["messages"], name: 300 if name == "max_tokens" else "low"}
        one = post_chat(cand, single, red, budget)
        result[name] = {"accepted": bool(one.get("ok")), "category": one.get("category"), "error": one.get("error")}
    return result


# ---------------------------------------------------------------------------
# Eligibility
# ---------------------------------------------------------------------------

KEY_FIELDS = ("limit", "limit_remaining", "limit_reset", "usage", "usage_daily", "usage_weekly", "usage_monthly",
              "is_free_tier", "is_provisioning_key")


def eligibility(cand: Candidate, red: Redactor, state: dict) -> dict:
    """Account endpoints for the candidate. Sanitized fields only. Sets state['model'] when a listing decides it."""
    base = cand.base_url.rstrip("/")
    info: dict = {"endpoints": {}}
    if cand.kind == "groq":
        info["note"] = "no account endpoint used; quota comes from x-ratelimit-* headers of the generation calls"
    elif cand.kind == "cloudflare":
        account = base.split("/accounts/")[1].split("/")[0]
        verify = get_json(cand, f"https://api.cloudflare.com/client/v4/accounts/{account}/tokens/verify", red)
        result = (verify.get("json") or {}).get("result") or {}
        info["endpoints"]["token_verify"] = {"status": verify["status"], "token_status": result.get("status"),
                                             "error": verify.get("error")}
        models = get_json(cand, base + "/models", red)
        listed = None
        if isinstance(models.get("json"), dict):
            data = models["json"].get("data") or []
            listed = any(isinstance(m, dict) and m.get("id") == cand.model for m in data)
            info["endpoints"]["models"] = {"status": models["status"], "count": len(data), "model_listed": listed}
        else:
            info["endpoints"]["models"] = {"status": models["status"], "error": models.get("error")}
        info["neuron_accounting"] = ("Workers AI free tier is a daily neuron allowance. No neuron usage endpoint was "
                                     "queried and response headers are checked per call; see headers_seen.")
    elif cand.kind == "sambanova":
        models = get_json(cand, base + "/models", red)
        info["endpoints"]["models"] = {"status": models["status"], "error": models.get("error")}
        data = (models.get("json") or {}).get("data") if isinstance(models.get("json"), dict) else None
        if isinstance(data, list):
            ids = [m.get("id") for m in data if isinstance(m, dict) and m.get("id")]
            picked = pick_sambanova_model(ids, cand.model)
            info["endpoints"]["models"].update(count=len(ids), gpt_oss_ids=sorted(i for i in ids if "gpt-oss" in i.lower()),
                                               model_listed=picked is not None)
            info["model_chosen"] = picked
            state["model"] = picked
        info["headers_seen"] = models.get("headers")
    elif cand.kind == "openrouter":
        key = get_json(cand, base + "/key", red)
        data = (key.get("json") or {}).get("data") if isinstance(key.get("json"), dict) else None
        info["endpoints"]["key"] = {"status": key["status"], "error": key.get("error"),
                                    "fields": {k: data[k] for k in KEY_FIELDS if isinstance(data, dict) and k in data}}
        rate = (data or {}).get("rate_limit") if isinstance(data, dict) else None
        if isinstance(rate, dict):
            info["endpoints"]["key"]["rate_limit"] = {k: v for k, v in rate.items() if isinstance(v, (int, float, str))}
        models = get_json(cand, base + "/models", red)
        mdata = (models.get("json") or {}).get("data") if isinstance(models.get("json"), dict) else None
        if isinstance(mdata, list):
            chosen, why = select_openrouter_model(mdata, cand.model)
            listing = next((m for m in mdata if m.get("id") == cand.model), None)
            info["endpoints"]["models"] = {
                "status": models["status"], "count": len(mdata), "preferred_listed": listing is not None,
                "preferred_pricing": ({k: listing.get("pricing", {}).get(k) for k in ("prompt", "completion")}
                                      if listing else None),
                "preferred_zero_price": is_zero_price(listing.get("pricing")) if listing else False,
                "preferred_supported_parameters": (listing.get("supported_parameters") if listing else None)}
            info["model_chosen"], info["model_choice_reason"] = chosen, why
            state["model"] = chosen
            if chosen and chosen != cand.model:
                alt = next(m for m in mdata if m.get("id") == chosen)
                info["replacement_pricing"] = {k: alt.get("pricing", {}).get(k) for k in ("prompt", "completion")}
        else:
            info["endpoints"]["models"] = {"status": models["status"], "error": models.get("error")}
            state["model"] = None
    return info


# ---------------------------------------------------------------------------
# Engine questions
# ---------------------------------------------------------------------------

def _resolve_ref(ref, retrieved: list[str]) -> bool:
    if not isinstance(ref, str):
        return False
    token = ref.strip().lower().removeprefix("[sha:").removesuffix("]")
    return bool(re.fullmatch(r"[0-9a-f]{7,40}", token)) and any(s.startswith(token) for s in retrieved)


def contract_checks(raw: str | None, retrieved: list[str]) -> dict:
    """Schema validity and raw citation quality of the provider's reply, before the verifier drops anything."""
    from rag.contract import parse_contract
    data = parse_contract(raw)
    out = {"json_parsed": data is not None,
           "schema_valid": bool(data is not None and isinstance(data.get("claims"), list)
                                and isinstance(data.get("status"), str))}
    refs: list = []
    if data is not None and isinstance(data.get("claims"), list):
        for claim in data["claims"]:
            if isinstance(claim, dict) and isinstance(claim.get("commits"), list):
                refs.extend(claim["commits"])
    out["raw_claims"] = len(data["claims"]) if data is not None and isinstance(data.get("claims"), list) else 0
    out["raw_citations"] = len(refs)
    out["raw_citations_in_retrieved"] = sum(_resolve_ref(r, retrieved) for r in refs)
    return out


def question_passed(row: dict) -> bool:
    score = row.get("score") or {}
    return bool(not row.get("error") and row.get("schema_valid") and (row.get("verified_claims") or 0) >= 1
                and score.get("cited_in_retrieved_rate") == 1.0 and score.get("refusal_correct")
                and not score.get("unsupported_claim"))


def summarize_row(row: dict, raw_check: dict, red: Redactor) -> dict:
    """The sanitized subset of one question row. No answer text, no prompt, no commit text."""
    score = row.get("score") or {}
    out = {
        "id": row["id"], "error": row.get("error"), "error_status": row.get("error_status"),
        "answer_status": row.get("status"),
        "total_latency_s": row.get("total_latency_s"), "llm_latency_s": row.get("llm_latency_s"),
        "prompt_tokens": row.get("prompt_tokens"), "completion_tokens": row.get("completion_tokens"),
        "reasoning_tokens": row.get("reasoning_tokens"), "tokens": row.get("tokens"),
        "provider_calls": len(row.get("provider_calls") or []),
        "retrieved_commits": len(row.get("retrieved") or []),
        "verified_claims": row.get("verified_claims"), "dropped_claims": row.get("dropped_claims"),
        "dropped_reasons": [red.text(r, 80) for r in (row.get("dropped_reasons") or [])],
        "score": {k: score.get(k) for k in ("cited", "cited_in_retrieved_rate", "cited_gold_recall", "fact_recall",
                                           "refusal_correct", "unsupported_claim", "cited_exist_rate") if k in score},
        **raw_check,
    }
    out["passed"] = question_passed({**row, **raw_check})
    return out


async def run_questions(cand: Candidate, model: str, state: dict, fixture: dict, budget: Budget,
                        red: Redactor, groq_state: dict, token_cap: int) -> list[dict]:
    import rag.engine as eng
    from config import Settings
    from rag.engine import RAG_Engine
    from rag.provider_health import ProviderHealth
    from tests.eval.run_provider_compare import Meter, PromptCapture, Telemetry, ask_one

    settings = Settings().model_copy(update={"llm_fallback_api_key": None, "answer_cache_enabled": False, "llm_max_output_tokens": None,
                                             "llm_reasoning_effort": None})
    client = openai.AsyncOpenAI(api_key=cand.key, base_url=cand.base_url, timeout=HTTP_TIMEOUT_S, max_retries=0)
    original_call = RAG_Engine._call_provider
    raw_box: dict = {"text": None}

    async def capturing_call(client_, model_, messages, extra=None, on_headers=None):
        try:
            text = await original_call(client_, model_, messages, {**(extra or {}), **cand.extra},
                                       on_headers=on_headers)
        except openai.APIError as exc:
            raw_box["exc"] = {"type": type(exc).__name__, "status": getattr(exc, "status_code", None),
                              "message": red.text(getattr(exc, "message", "") or "", 200)}
            raise
        raw_box["text"] = text
        return text

    old_model = eng.CHAT_MODEL
    eng.CHAT_MODEL = model
    RAG_Engine._call_provider = staticmethod(capturing_call)
    cap = PromptCapture()
    rows: list[dict] = []
    all_q = {q["id"]: q for q in fixture["questions"]}
    try:
        meter = Meter()
        with Telemetry() as tele:
            for qid in QUESTION_IDS:
                if budget.left < 2:
                    rows.append({"id": qid, "skipped": "call budget left is below 2 (a JSON-mode retry needs a second call)"})
                    continue
                if cand.is_groq and groq_state["tokens"] >= token_cap:
                    rows.append({"id": qid, "skipped": f"Groq token cap of {token_cap} reached"})
                    continue
                if cand.is_groq and groq_state.get("last_question_end"):
                    wait = GROQ_PACE_S - (time.monotonic() - groq_state["last_question_end"])
                    if wait > 0:
                        print(f"    pacing {wait:.0f}s for the Groq per-minute window", flush=True)
                        await asyncio.sleep(wait)
                engine = RAG_Engine(settings, fixture["col"], client=client, chunks=fixture["chunks"],
                                    health=ProviderHealth())
                meter.reset()
                meter.wrap(engine._client, "primary")
                raw_box["text"] = None
                raw_box["exc"] = None
                row = await ask_one(engine, all_q[qid], fixture["ctx"], fixture["sha_by_key"], cap, meter, tele, ("primary",))
                budget.spend(max(1, len(meter.calls)))
                if cand.is_groq:
                    groq_state["tokens"] += sum((c.get("tokens") or 0) for c in meter.calls)
                    groq_state["last_question_end"] = time.monotonic()
                row["error_category"] = None
                exc_info = raw_box.get("exc")
                if row.get("error"):
                    if exc_info:
                        row["error_category"] = categorize(exc_info["status"], exc_info["message"],
                                                           timeout=exc_info["type"] == "APITimeoutError")
                    else:
                        row["error_category"] = categorize(row.get("error_status"), "")
                check = contract_checks(raw_box["text"], list(cap.shas))
                summary = summarize_row(row, check, red)
                summary["error_category"] = row["error_category"]
                summary["error_cause"] = row.get("error_cause")
                if exc_info and row.get("error"):
                    summary["provider_error"] = exc_info
                rows.append(summary)
                print(f"    {qid}: passed={summary['passed']} verified={summary['verified_claims']} "
                      f"dropped={summary['dropped_claims']} tokens={summary['tokens']} "
                      f"latency={summary['llm_latency_s']} err={summary['error']}", flush=True)
                if row.get("error"):
                    break  # one provider failure ends the question run for this candidate
    finally:
        cap.restore()
        RAG_Engine._call_provider = staticmethod(original_call)
        eng.CHAT_MODEL = old_model
        await client.close()
    return rows


# ---------------------------------------------------------------------------
# One candidate
# ---------------------------------------------------------------------------

def run_candidate(cand: Candidate, red: Redactor, fixture: dict | None, groq_state: dict, token_cap: int,
                  skip_questions: bool, sleep=time.sleep) -> dict:
    """Run one candidate. For OpenRouter the account usage is read again afterwards, to show that the run cost nothing."""
    rec = _run_candidate(cand, red, fixture, groq_state, token_cap, skip_questions, sleep)
    if cand.kind == "openrouter":
        after = get_json(cand, cand.base_url.rstrip("/") + "/key", red)
        data = (after.get("json") or {}).get("data") if isinstance(after.get("json"), dict) else None
        if isinstance(data, dict):
            rec["usage_after_run"] = {k: data[k] for k in ("usage", "usage_daily", "is_free_tier") if k in data}
    return rec


def _run_candidate(cand: Candidate, red: Redactor, fixture: dict | None, groq_state: dict, token_cap: int,
                   skip_questions: bool, sleep=time.sleep) -> dict:
    budget = Budget(cand.budget)
    rec: dict = {"id": cand.id, "label": cand.label, "requested_model": cand.model, "base_url": cand.display_url,
                 "tested": True, "call_budget": cand.budget, "verdict": "rejected", "failure_category": None,
                 "failure_reason": None, "questions": [], "engine_extra_request_fields": sorted(cand.extra)}
    state: dict = {"model": cand.model}
    print(f"[{cand.id}] eligibility", flush=True)
    try:
        rec["eligibility"] = eligibility(cand, red, state)
    except Exception as exc:  # an account endpoint failing must not hide the generation result
        rec["eligibility"] = {"error": red.text(f"{type(exc).__name__}: {exc}", 160)}
    model = state["model"]
    rec["model_used"] = model
    if model is None:
        rec["failure_category"] = MODEL_UNAVAILABLE
        rec["failure_reason"] = "no usable model id from the provider listing (zero-price / listed requirement)"
        return _finish(cand, rec, budget)

    def reject(category, reason):
        rec["failure_category"], rec["failure_reason"] = category, red.text(reason, 200)
        return _finish(cand, rec, budget)

    # 1. Minimal generation (one retry after a pause when the failure is transient).
    print(f"[{cand.id}] minimal call", flush=True)
    body = {"model": model, **MINIMAL_BODY}
    minimal = post_chat(cand, body, red, budget)
    if not minimal.get("ok") and minimal.get("category") in TRANSIENT_CATEGORIES and budget.left > 4:
        sleep(min(float(minimal.get("retry_after") or 8), 20))
        retry = post_chat(cand, body, red, budget)
        retry["retry_of_transient"] = minimal.get("category")
        minimal = retry
    rec["minimal"] = _public(minimal)
    rec["headers_seen"] = minimal.get("headers") or {}
    if not minimal.get("ok"):
        return reject(minimal.get("category"), f"minimal call failed: status {minimal.get('status')}: {minimal.get('error')}")
    if not minimal.get("content_nonempty"):
        rec["notes"] = ["minimal call returned 200 with empty content"]
    if cand.is_groq:
        groq_state["tokens"] += minimal.get("total_tokens") or 0
    rec["model_echo_matches"] = minimal.get("model_echo") in (model, cand.model) or model.split("/")[-1] in str(minimal.get("model_echo"))

    # 2. Structured JSON generation.
    print(f"[{cand.id}] JSON call", flush=True)
    js = probe_json(cand, red, budget)
    rec["json"] = js
    if cand.is_groq:
        groq_state["tokens"] += sum((a.get("total_tokens") or 0) for a in js["attempts"].values() if isinstance(a, dict))
    if js["mode_that_worked"] is None:
        first = next(iter(js["attempts"].values()), {})
        return reject(first.get("category") or PARAMETER_INCOMPATIBILITY, "no JSON form produced parseable JSON")

    # 3. Supported parameters.
    print(f"[{cand.id}] parameter probe", flush=True)
    rec["params"] = probe_params(cand, red, budget)
    rec["params"]["response_format"] = {"json_object_accepted": js["response_format_json_object_accepted"],
                                        "json_mode_that_worked": js["mode_that_worked"]}
    if cand.is_groq:
        groq_state["tokens"] += (rec["params"].get("combined") or {}).get("total_tokens") or 0

    # 4. Questions through the evidence contract.
    if skip_questions or fixture is None:
        rec["questions_note"] = "skipped by option"
        rec["verdict"] = "probed_only"
        return _finish(cand, rec, budget)
    print(f"[{cand.id}] questions {', '.join(QUESTION_IDS)}", flush=True)
    rows = asyncio.run(run_questions(cand, model, state, fixture, budget, red, groq_state, token_cap))
    rec["questions"] = rows
    ran = [r for r in rows if "skipped" not in r]
    passed = [r for r in ran if r.get("passed")]
    if ran and len(passed) == len(QUESTION_IDS):
        rec["verdict"] = "verified"
    elif passed:
        rec["verdict"] = "partial"
    else:
        err = next((r for r in ran if r.get("error_category")), None)
        rec["failure_category"] = (err or {}).get("error_category") or "contract failure"
        rec["failure_reason"] = ("question run failed: " + str((err or {}).get("error"))) if err else \
            "no question passed schema, verifier and citation checks (or all were skipped)"
    return _finish(cand, rec, budget)


def _finish(cand: Candidate, rec: dict, budget: Budget) -> dict:
    rec["generation_calls_used"] = budget.used
    print(f"[{cand.id}] verdict={rec['verdict']} category={rec.get('failure_category')} calls={budget.used}/{budget.limit}",
          flush=True)
    return rec


# ---------------------------------------------------------------------------
# Groq cross-model quota note and recommendation
# ---------------------------------------------------------------------------

def groq_pool_note(records: dict[str, dict]) -> dict | None:
    a, b = records.get("groq_120b"), records.get("groq_20b")
    if not a or not b or not a.get("headers_seen") or not b.get("headers_seen"):
        return None
    ha, hb = a["headers_seen"], b["headers_seen"]
    out = {"groq_120b_limit_tokens": ha.get("x-ratelimit-limit-tokens"), "groq_20b_limit_tokens": hb.get("x-ratelimit-limit-tokens"),
           "groq_20b_remaining_tokens_first_call": hb.get("x-ratelimit-remaining-tokens"),
           "groq_120b_remaining_tokens_first_call": ha.get("x-ratelimit-remaining-tokens"),
           "groq_120b_limit_requests": ha.get("x-ratelimit-limit-requests"), "groq_20b_limit_requests": hb.get("x-ratelimit-limit-requests")}
    try:
        lim, rem = float(out["groq_20b_limit_tokens"]), float(out["groq_20b_remaining_tokens_first_call"])
        out["separate_pool_evidence"] = ("The 20b first call ran seconds after the 120b calls and its remaining-tokens "
                                         f"header was {rem:.0f} of {lim:.0f}, so the 120b usage did not draw on it."
                                         if lim - rem < 1500 else "20b remaining tokens were lower than expected; the pool may be shared.")
    except (TypeError, ValueError):
        out["separate_pool_evidence"] = "header values missing; separate pools are not confirmed"
    return out


def _quality(rec: dict) -> float:
    vals = [(q.get("score") or {}).get("fact_recall") for q in rec.get("questions", []) if "skipped" not in q]
    vals += [(q.get("score") or {}).get("cited_gold_recall") for q in rec.get("questions", []) if "skipped" not in q]
    vals = [v for v in vals if v is not None]
    return statistics.fmean(vals) if vals else 0.0


def _latency(rec: dict) -> float:
    vals = [q.get("llm_latency_s") for q in rec.get("questions", []) if q.get("llm_latency_s") is not None]
    return statistics.fmean(vals) if vals else float("inf")


def recommend_chain(records: list[dict]) -> dict:
    """Candidates with verified (or partially verified) live answers, ordered; the rest rejected."""
    ok = [r for r in records if r.get("verdict") in ("verified", "partial")]
    # Quality is two single-sample questions, so it only separates "verified" from "partial". Among
    # candidates that passed the same questions, the faster one goes first.
    ok.sort(key=lambda r: (0 if r["verdict"] == "verified" else 1, 0 if "120b" in str(r.get("model_used", "")).lower() else 1,
                           _latency(r)))
    return {"chain": [{"id": r["id"], "model": r.get("model_used"), "verdict": r["verdict"],
                       "quality": round(_quality(r), 3), "mean_llm_latency_s": None if _latency(r) == float("inf") else round(_latency(r), 2)}
                      for r in ok],
            "rejected": [{"id": r["id"], "category": r.get("failure_category"), "reason": r.get("failure_reason")}
                         for r in records if r.get("verdict") not in ("verified", "partial")]}


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def render_markdown(result: dict) -> str:
    L = [f"# Phase 11 provider validation ({result['generated_at']})", "",
         "Single live run on one machine and day. Sanitized: no keys, no account id, no prompts, no commit text. "
         "Questions went through `RAG_Engine` on the eval fixture store (ledgerd), so retrieval, prompt and verifier are the production ones.", "",
         "## Summary", "", "| Candidate | Model used | Verdict | Failure category | Calls | q01 | q04 |", "|---|---|---|---|---|---|---|"]
    for r in result["candidates"]:
        if not r.get("tested"):
            L.append(f"| {r['id']} | - | {r['verdict']} | - | 0 | - | - |")
            continue
        qs = {q["id"]: q for q in r.get("questions", [])}

        def cell(qid):
            q = qs.get(qid)
            if not q:
                return "-"
            if "skipped" in q:
                return "skipped"
            return f"{'PASS' if q['passed'] else 'FAIL'} ({q.get('verified_claims')}v/{q.get('dropped_claims')}d)"
        L.append(f"| {r['id']} | `{r.get('model_used')}` | {r['verdict']} | {r.get('failure_category') or '-'} | "
                 f"{r.get('generation_calls_used')}/{r.get('call_budget')} | {cell('q01')} | {cell('q04')} |")
    for r in result["candidates"]:
        L += ["", f"## {r['label']}", ""]
        if not r.get("tested"):
            L.append(r.get("note") or r.get("reason") or "not tested")
            continue
        L.append(f"- Base URL: `{r['base_url']}`; requested model `{r['requested_model']}`; model used `{r.get('model_used')}`.")
        L.append(f"- Verdict: **{r['verdict']}**" + (f"; failure category: {r['failure_category']} ({r['failure_reason']})"
                                                     if r.get("failure_category") else ""))
        if r.get("engine_extra_request_fields"):
            L.append(f"- Extra request fields on engine calls: {r['engine_extra_request_fields']}")
        prev = r.get("previous_run")
        if prev:
            qs = ", ".join(f"{q['id']}: " + ("skipped" if "skipped" in q else
                           f"{'PASS' if q.get('passed') else 'FAIL'} (completion tokens {q.get('completion_tokens')}, "
                           f"schema valid {q.get('schema_valid')})") for q in (prev.get("questions") or []))
            L.append(f"- Earlier run of this candidate: verdict {prev.get('verdict')}, extra fields "
                     f"{prev.get('engine_extra_request_fields')}, category {prev.get('failure_category')}; {qs or 'no questions'}. "
                     f"Total generation calls across runs: {r.get('total_generation_calls_all_runs')}.")
        el = r.get("eligibility", {})
        L.append(f"- Eligibility: `{json.dumps(el, sort_keys=True)}`")
        if r.get("headers_seen"):
            L.append(f"- Rate-limit headers (first generation): `{json.dumps(r['headers_seen'], sort_keys=True)}`")
        m = r.get("minimal")
        if m:
            L.append(f"- Minimal call: status {m.get('status')}, {m.get('latency_s')} s, model echoed `{m.get('model_echo')}`, "
                     f"tokens {m.get('prompt_tokens')}+{m.get('completion_tokens')}, category {m.get('category') or '-'}")
        js = r.get("json")
        if js:
            L.append(f"- JSON: `response_format=json_object` accepted: {js['response_format_json_object_accepted']}; "
                     f"form that produced parseable JSON: {js['mode_that_worked']}")
            for name, a in js["attempts"].items():
                L.append(f"  - {name}: status {a.get('status')}, accepted {a.get('accepted')}, parsed {a.get('json_parsed')}, "
                         f"{a.get('latency_s')} s, category {a.get('category') or '-'}" + (f", error `{a['error']}`" if a.get("error") else ""))
        p = r.get("params")
        if p and "skipped" not in p:
            L.append(f"- Parameters: response_format {json.dumps(p.get('response_format'))}; max_tokens {json.dumps(p.get('max_tokens'))}; "
                     f"reasoning_effort {json.dumps(p.get('reasoning_effort'))}")
        for q in r.get("questions", []):
            if "skipped" in q:
                L.append(f"- {q['id']}: skipped ({q['skipped']})")
                continue
            s = q.get("score", {})
            L.append(f"- {q['id']}: {'PASS' if q['passed'] else 'FAIL'}; status {q.get('answer_status')}; llm {q.get('llm_latency_s')} s "
                     f"(total {q.get('total_latency_s')} s); tokens {q.get('prompt_tokens')}+{q.get('completion_tokens')} "
                     f"(reasoning {q.get('reasoning_tokens')}); schema valid {q.get('schema_valid')}; verified {q.get('verified_claims')}, "
                     f"dropped {q.get('dropped_claims')} {q.get('dropped_reasons')}; raw citations in retrieved "
                     f"{q.get('raw_citations_in_retrieved')}/{q.get('raw_citations')}; cited {s.get('cited')}; gold recall {s.get('cited_gold_recall')}; "
                     f"fact recall {s.get('fact_recall')}; error {q.get('error') or '-'} ({q.get('error_category') or '-'})")
    note = result.get("groq_pool_note")
    if note:
        L += ["", "## Groq per-model limits", "", f"`{json.dumps(note, sort_keys=True)}`"]
    chain = result["recommended_chain"]
    L += ["", "## RECOMMENDED CHAIN", ""]
    if chain["chain"]:
        for i, c in enumerate(chain["chain"], 1):
            L.append(f"{i}. `{c['id']}` (`{c['model']}`), {c['verdict']}, quality {c['quality']}, mean LLM latency {c['mean_llm_latency_s']} s")
    else:
        L.append("No candidate produced verified answers.")
    L += ["", "Rejected:", ""]
    L += [f"- `{r['id']}`: {r['category'] or 'n/a'} ({r['reason'] or 'n/a'})" for r in chain["rejected"]] or ["- none"]
    L += ["", "Ordering: verified before partial, gpt-oss-120b before smaller models, then lower mean LLM latency. Quality (fact and "
          "gold-citation recall on two questions) is shown in the chain but is a single sample, so it does not reorder candidates "
          "that passed the same questions. Quota is described per candidate above; counts are single samples, not guarantees."]
    if result.get("run_notes"):
        L += ["", "## Run notes", ""] + [f"- {n}" for n in result["run_notes"]]
    L.append("")
    return "\n".join(L)


def write_results(result: dict, red: Redactor, out_dir: Path = RESULTS) -> tuple[Path, Path]:
    """Scrub, check for leaks, then write the .json and .md files. Raises instead of writing a leak."""
    clean = red.scrub(result)
    md = render_markdown(clean)
    text = json.dumps(clean, indent=1, ensure_ascii=False)
    leaks = red.leaks(text) + red.leaks(md)
    if leaks:
        raise RuntimeError(f"refusing to write results: leak detected ({', '.join(sorted(set(leaks)))})")
    out_dir.mkdir(parents=True, exist_ok=True)
    jp, mp = out_dir / f"{OUT_STEM}.json", out_dir / f"{OUT_STEM}.md"
    jp.write_text(text, encoding="utf-8")
    mp.write_text(md, encoding="utf-8")
    return jp, mp


def merge_records(out_dir: Path, fresh: list[dict]) -> list[dict]:
    """Saved records, with each freshly run candidate replacing its old record (kept as ``previous_run``)."""
    path = out_dir / f"{OUT_STEM}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))["candidates"] if path.exists() else []
    old = {r["id"]: r for r in saved}
    merged = []
    for rec in fresh:
        before = old.pop(rec["id"], None)
        if before is not None:
            before.pop("previous_run", None)
            rec["previous_run"] = {"verdict": before.get("verdict"), "failure_category": before.get("failure_category"),
                                   "failure_reason": before.get("failure_reason"),
                                   "generation_calls_used": before.get("generation_calls_used"),
                                   "engine_extra_request_fields": before.get("engine_extra_request_fields"),
                                   "questions": before.get("questions"), "model_used": before.get("model_used")}
            rec["total_generation_calls_all_runs"] = (before.get("generation_calls_used") or 0) + (rec.get("generation_calls_used") or 0)
        merged.append(rec)
    order = {r["id"]: i for i, r in enumerate(saved)}
    rest = sorted(old.values(), key=lambda r: order.get(r["id"], 99))
    all_records = rest + merged
    all_records.sort(key=lambda r: order.get(r["id"], 99))
    return all_records


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Validate the Phase 11 free provider candidates (live).")
    ap.add_argument("--only", default=None, help="comma-separated candidate ids to run")
    ap.add_argument("--skip-questions", action="store_true", help="probes only; no engine questions")
    ap.add_argument("--groq-token-cap", type=int, default=GROQ_TOKEN_CAP, help="soft cap on Groq tokens for the whole run")
    ap.add_argument("--out-dir", default=None, help="write results here instead of tests/eval/results")
    ap.add_argument("--rebuild", action="store_true", help="no calls: re-render the saved results and recompute the chain")
    ap.add_argument("--run-note", action="append", default=[], help="text added to the Run notes section (repeatable)")
    ap.add_argument("--merge", action="store_true",
                    help="keep the other candidates from the saved results; a re-run candidate keeps its old record as previous_run")
    return ap.parse_args(argv or [])


def main(argv: list[str] | None = None) -> int:
    from datetime import datetime, timezone
    args = _parse_args(argv)
    try:
        from config import Settings
        groq_key = Settings().groq_api_key
    except Exception:
        print("Missing GROQ_API_KEY in backend/.env")
        return 2
    env = {k: (v.strip() if isinstance(v, str) else v) for k, v in dotenv_values(BACKEND / ".env").items()}
    candidates, skipped = build_candidates(env, groq_key)
    if args.rebuild:
        out_dir = Path(args.out_dir) if args.out_dir else RESULTS
        saved = json.loads((out_dir / f"{OUT_STEM}.json").read_text(encoding="utf-8"))
        saved["recommended_chain"] = recommend_chain([r for r in saved["candidates"] if r.get("tested")])
        saved["run_notes"] = list(saved.get("run_notes", [])) + list(args.run_note)
        red_ = Redactor([groq_key, env.get("CF_API_TOKEN"), env.get("SAMBANOVA_API_KEY"), env.get("OPENROUTER_API_KEY")],
                        env.get("CF_ACCOUNT_ID"))
        jp, mp = write_results(saved, red_, out_dir)
        print(f"rebuilt {jp.name} and {mp.name}")
        return 0
    red = Redactor([groq_key, env.get("CF_API_TOKEN"), env.get("SAMBANOVA_API_KEY"), env.get("OPENROUTER_API_KEY"),
                    env.get("LLM_FALLBACK_API_KEY")], env.get("CF_ACCOUNT_ID"))
    if args.only:
        wanted = {x.strip() for x in args.only.split(",")}
        candidates = [c for c in candidates if c.id in wanted]
    fixture, tmp = None, None
    if not args.skip_questions:
        import os
        os.chdir(BACKEND)
        from tests.eval.run_baseline import _load_questions, build_eval_store
        tmp = Path(tempfile.mkdtemp(prefix="nc_prov_"))
        _repos, col, sha_by_key, ctx, _ingest, chunks = build_eval_store(tmp)
        fixture = {"col": col, "chunks": chunks, "sha_by_key": sha_by_key, "ctx": ctx, "questions": _load_questions()}
    groq_state = {"tokens": 0, "last_question_end": None}
    records: list[dict] = []
    try:
        for cand in candidates:
            try:
                records.append(run_candidate(cand, red, fixture, groq_state, args.groq_token_cap, args.skip_questions))
            except BudgetExceeded as exc:
                records.append({"id": cand.id, "label": cand.label, "tested": True, "verdict": "rejected",
                                "failure_category": "call budget", "failure_reason": str(exc), "questions": [],
                                "base_url": cand.display_url, "requested_model": cand.model, "call_budget": cand.budget})
            except Exception as exc:  # one candidate must never stop the run
                records.append({"id": cand.id, "label": cand.label, "tested": True, "verdict": "rejected",
                                "failure_category": "tool error", "failure_reason": red.text(f"{type(exc).__name__}: {exc}", 160),
                                "questions": [], "base_url": cand.display_url, "requested_model": cand.model,
                                "call_budget": cand.budget})
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    if args.merge:
        records = merge_records(Path(args.out_dir) if args.out_dir else RESULTS, records)
    else:
        for item in skipped:
            records.append({"id": item["id"], "label": item["id"], "tested": False, "verdict": "not_tested",
                            "note": item["reason"], "failure_category": None})
        records.append(gemini_record(env))
    by_id = {r["id"]: r for r in records}
    result = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "groq_tokens_spent_estimate": groq_state["tokens"], "candidates": records,
              "run_notes": list(args.run_note),
              "groq_pool_note": groq_pool_note(by_id), "recommended_chain": recommend_chain(
                  [r for r in records if r.get("tested")])}
    jp, mp = write_results(result, red, Path(args.out_dir) if args.out_dir else RESULTS)
    print(f"wrote {jp.name} and {mp.name}")
    print("RECOMMENDED CHAIN: " + (" > ".join(c["id"] for c in result["recommended_chain"]["chain"]) or "none"))
    return 0 if result["recommended_chain"]["chain"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
