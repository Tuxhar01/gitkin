"""Phase 11 live chain acceptance (task 72). Manual script, never collected by pytest.

From ``backend/``::

    python -m tests.eval.run_chain_acceptance --list      # print the scenarios, no network
    python -m tests.eval.run_chain_acceptance             # the live run (Groq and Cloudflare quota)

What it does
------------
* Sets ``LLM_PROVIDERS=groq_120b,cf_120b,groq_20b`` and ``LLM_ANSWER_CACHE=0`` in THIS process only
  (``backend/.env`` is never edited), builds the ``ledgerd`` and ``beacon`` fixtures in a temp directory,
  points ``CHROMA_PERSIST_DIR`` at a temp store and ``REPO_ALLOWED_ROOTS`` at the temp repos, then imports
  ``main``. ``backend/chroma_data/`` is never opened.
* Drives ``/ingest``, ``/audio/stt``, ``/rag/answer`` and ``/tts/stream`` through ``TestClient`` on ``main.app``.
* ONE ``shared_health()`` for the run. It is reset once at the start. Between scenarios the runner only WAITS
  for cooldowns to expire (a scenario can opt out of the wait).
* Every provider client in every engine is wrapped by ``ChainProxy``. The proxy injects a 429, 503 or a
  non-JSON reply on demand (INJECTED failures) and otherwise forwards to the real client, recording latency,
  tokens, ``cf-ai-neurons`` and the error class (GENUINE failures). Raw provider messages are never stored.
* Budget guards: Groq tokens (default 40K) and Cloudflare neurons (60 percent of 10,000 per day). A
  daily-limit error stops the run.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx
import openai

from tests.eval import run_sustained_session as rss
from tests.eval import scoring
from tests.eval.fixture_repos import build_fixture_repos
from tests.eval.run_baseline import BACKEND, REPO_ROOT, RESULTS

TAG = "phase11_chain_acceptance"
CHAIN = ("groq_120b", "cf_120b", "groq_20b")
GROQ_BUDGET = 40_000
NEURON_ALLOWANCE = 10_000
NEURON_CAP = int(NEURON_ALLOWANCE * 0.6)
NEURON_EST_PER_CALL = 150.0       # until a real cf call has been observed
GROQ_EST_PER_CALL = 3_500
MAX_WAIT_S = 70.0
MIN_TTS_BYTES = 2048
ACCOUNT_PLACEHOLDER = "<account_id>"


def quiet_http_logs() -> None:
    """Keep HTTP client request lines (they contain the provider URL, with the CF account id) off the console."""
    for name in list(logging.root.manager.loggerDict):
        if name.startswith(("httpx", "httpcore", "openai")):
            logging.getLogger(name).setLevel(logging.WARNING)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Scenarios (pure data)
# ---------------------------------------------------------------------------

@dataclass
class Scenario:
    sid: str
    name: str
    qid: str
    inject: dict = field(default_factory=dict)     # provider id -> ("429", hint_s) | ("503",) | ("invalid",)
    expect: str = "answered"                       # answered | unavailable
    expect_provider: str | None = None
    expect_events: list = field(default_factory=list)   # (provider, outcome) pairs that must appear in llm_call telemetry
    expect_fired: list = field(default_factory=list)    # providers whose injection must have fired
    wait_for: tuple = CHAIN                        # cooldowns to wait out first (empty = no wait)
    pause_s: float = 0.0                           # fixed pause before the scenario (lets a Groq TPM window refill)
    voice: bool = False
    groq_calls: int = 0                            # expected real Groq chat calls (budget estimate)
    cf_calls: int = 0                              # expected real Cloudflare calls (budget estimate)
    note: str = ""


SCENARIOS: list[Scenario] = [
    Scenario("1", "Primary success", "q01", expect_provider="groq_120b", groq_calls=1,
             note="no injection"),
    Scenario("2", "Real secondary after an injected primary 429", "q02", inject={"groq_120b": ("429", 3)},
             expect_provider="cf_120b", expect_fired=["groq_120b"], cf_calls=1,
             note="TPM-style 429 with retry-after 3 on groq_120b"),
    Scenario("3", "Real third provider after injected 429 and 503", "q04",
             inject={"groq_120b": ("429", 20), "cf_120b": ("503",)},
             expect_provider="groq_20b", expect_fired=["groq_120b", "cf_120b"], groq_calls=1,
             note="429 (retry-after 20) on groq_120b, 503 on cf_120b; the longer hint lets scenario 4 observe the skip"),
    Scenario("4a", "Cooldown: next request skips the cooled providers", "q05", wait_for=(),
             expect_provider="groq_20b", groq_calls=1,
             expect_events=[("groq_120b", "skipped_cooldown"), ("cf_120b", "skipped_cooldown")],
             note="no injection, no wait after scenario 3"),
    Scenario("4b", "Recovery: groq_120b used again after Retry-After", "q06", wait_for=("groq_120b",),
             expect_provider="groq_120b", groq_calls=1, note="waits only for groq_120b"),
    Scenario("5", "Invalid structured output from groq_120b", "q07", inject={"groq_120b": ("invalid",)},
             expect_provider="cf_120b", expect_fired=["groq_120b"], cf_calls=1,
             expect_events=[("groq_120b", "invalid_output")],
             note="wrapper returns non-JSON content in a 200 reply"),
    Scenario("6", "All providers unavailable", "q01",
             inject={"groq_120b": ("429", 5), "cf_120b": ("503",), "groq_20b": ("429", 5)},
             expect="unavailable", expect_fired=list(CHAIN), note="injected failure on all three providers"),
    Scenario("7a", "Isolation: beacon answered by cf_120b", "x01", inject={"groq_120b": ("429", 3)},
             expect_provider="cf_120b", expect_fired=["groq_120b"], cf_calls=1),
    Scenario("7b", "Isolation: beacon answered by groq_20b", "x02",
             inject={"groq_120b": ("429", 3), "cf_120b": ("429", 3)},
             expect_provider="groq_20b", expect_fired=["groq_120b", "cf_120b"], groq_calls=1),
    Scenario("8", "Voice: edge-tts, ffmpeg, /audio/stt, answer, /tts/stream", "q03", voice=True,
             expect_provider="groq_120b", groq_calls=1),
]


# Re-run of scenarios 3, 4a and 4b (``--rerun-4a``). In the first run scenario 4a hit a genuine
# groq_20b TPM 429 because it came about 10 s after scenario 3 on the same 8000 TPM pool. Here the
# cooldown is carried by injected 80 s hints on groq_120b and cf_120b, and 4a waits 60 s so that the
# groq_20b window refills while both injected cooldowns are still running.
RERUN_SCENARIOS: list[Scenario] = [
    Scenario("3r", "Real third provider after injected 429 on both (re-run)", "q04",
             inject={"groq_120b": ("429", 80), "cf_120b": ("429", 80)},
             expect_provider="groq_20b", expect_fired=["groq_120b", "cf_120b"], groq_calls=1,
             note="429 (retry-after 80) on groq_120b and cf_120b"),
    Scenario("4ar", "Cooldown: next request skips the cooled providers (re-run)", "q05", wait_for=(), pause_s=60.0,
             expect_provider="groq_20b", groq_calls=1,
             expect_events=[("groq_120b", "skipped_cooldown"), ("cf_120b", "skipped_cooldown")],
             note="no injection; 60 s pause so the groq_20b window refills"),
    Scenario("4br", "Recovery: groq_120b used again after Retry-After (re-run)", "q06", wait_for=("groq_120b",),
             expect_provider="groq_120b", groq_calls=1, note="waits only for groq_120b"),
]


# ---------------------------------------------------------------------------
# Injection and metering proxy
# ---------------------------------------------------------------------------

def _req() -> httpx.Request:
    return httpx.Request("POST", "https://injected.local/chat/completions")


def injected_error(action: tuple) -> Exception:
    """A real openai error over a local httpx response. No provider message, no org id."""
    kind = action[0]
    if kind == "429":
        hint = str(int(action[1]))
        resp = httpx.Response(429, request=_req(), headers={"retry-after": hint, "x-ratelimit-remaining-tokens": "0"})
        return openai.RateLimitError("Rate limit reached on tokens per minute (TPM), injected by the harness.",
                                     response=resp, body=None)
    resp = httpx.Response(503, request=_req())
    return openai.InternalServerError("Service unavailable, injected by the harness.", response=resp, body=None)


def invalid_reply() -> types.SimpleNamespace:
    msg = types.SimpleNamespace(content="Sorry, here is some plain prose and not the JSON contract.")
    choice = types.SimpleNamespace(message=msg, finish_reason="stop")
    return types.SimpleNamespace(choices=[choice], usage=None)


def _daily(exc: BaseException) -> bool:
    try:
        from rag.provider_health import is_daily_limit_message
        return bool(is_daily_limit_message(str(getattr(exc, "message", "") or exc)))
    except Exception:
        return False


class Ledger:
    """Shared state for all proxies: armed injections, fired injections and real-call records."""

    def __init__(self) -> None:
        self.armed: dict[str, tuple] = {}
        self.fired: list[str] = []
        self.calls: list[dict] = []     # real provider calls (and genuine errors)
        self.daily_limit_provider: str | None = None
        self.daily_limit_providers: set[str] = set()   # every provider that named a daily limit

    def clear_request(self) -> None:
        self.fired = []
        self.calls = []

    def arm(self, inject: dict) -> None:
        self.armed = dict(inject)

    def disarm(self) -> None:
        self.armed = {}


class _RawProxy:
    def __init__(self, raw, on_parse) -> None:
        self._raw = raw
        self._on_parse = on_parse
        self.headers = raw.headers

    def parse(self):
        resp = self._raw.parse()
        self._on_parse(resp)
        return resp


class _Raw:
    """Raw-response stand-in for an injected non-JSON reply."""

    def __init__(self, resp) -> None:
        self.headers = {}
        self._resp = resp

    def parse(self):
        return self._resp


class ChainProxy:
    """Wraps one provider client. Exposes ``chat.completions.with_raw_response.create`` like the SDK."""

    def __init__(self, pid: str, real, ledger: Ledger) -> None:
        self.pid, self.real, self.ledger = pid, real, ledger
        proxy = self

        async def create(**kw):
            return await proxy._call(**kw)

        async def plain_create(**kw):
            raw = await proxy._call(**kw)
            return raw.parse()

        raw_ns = types.SimpleNamespace(create=create)
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=plain_create, with_raw_response=raw_ns))

    async def _call(self, **kw):
        led = self.ledger
        action = led.armed.pop(self.pid, None)
        if action is not None:
            led.fired.append(self.pid)
            if action[0] == "invalid":
                return _Raw(invalid_reply())
            raise injected_error(action)
        started = time.perf_counter()
        rec = {"provider": self.pid}
        led.calls.append(rec)
        try:
            raw = await self.real.chat.completions.with_raw_response.create(**kw)
        except Exception as exc:
            rec.update(latency_s=round(time.perf_counter() - started, 3), error=type(exc).__name__,
                       status=getattr(exc, "status_code", None), daily_limit=_daily(exc))
            if rec["daily_limit"]:
                led.daily_limit_provider = self.pid
                led.daily_limit_providers.add(self.pid)
            raise
        rec["latency_s"] = round(time.perf_counter() - started, 3)
        neurons = None
        try:
            neurons = float(raw.headers.get("cf-ai-neurons")) if raw.headers.get("cf-ai-neurons") else None
        except (TypeError, ValueError):
            neurons = None
        rec["neurons"] = neurons

        def on_parse(resp):
            usage = getattr(resp, "usage", None)
            rec["tokens"] = getattr(usage, "total_tokens", None)
            rec["prompt_tokens"] = getattr(usage, "prompt_tokens", None)
            rec["completion_tokens"] = getattr(usage, "completion_tokens", None)

        return _RawProxy(raw, on_parse)


def install_proxies(engine, ledger: Ledger) -> None:
    """Replace each chain client of *engine* with a ChainProxy (real client inside)."""
    for pid, client in list(engine._chain_clients.items()):
        if not isinstance(client, ChainProxy):
            engine._chain_clients[pid] = ChainProxy(pid, client, ledger)


# ---------------------------------------------------------------------------
# Telemetry
# ---------------------------------------------------------------------------

_KV = re.compile(r"(\w+)=(\S+)")


def parse_log_line(msg: str) -> dict | None:
    """Parse the engine's telemetry lines into a dict with a ``kind``. Other lines return None."""
    for kind, prefix in (("llm_call", "llm_call "), ("llm_chain", "llm_chain "),
                         ("preflight", "preflight decision="), ("disabled", "llm_provider_disabled ")):
        if msg.startswith(prefix):
            out = {k: v for k, v in _KV.findall(msg)}
            out["kind"] = kind
            return out
    return None


class ChainTelemetry(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.records: list[dict] = []
        self._logger = logging.getLogger("rag.engine")
        self._old = self._logger.level

    def emit(self, record: logging.LogRecord) -> None:
        parsed = parse_log_line(record.getMessage())
        if parsed:
            self.records.append(parsed)

    def __enter__(self):
        self._logger.addHandler(self)
        self._logger.setLevel(logging.INFO)
        quiet_http_logs()
        return self

    def __exit__(self, *_exc):
        self._logger.removeHandler(self)
        self._logger.setLevel(self._old)


def summarize_telemetry(records: list[dict]) -> list[str]:
    out = []
    for r in records:
        if r["kind"] == "llm_call":
            out.append(f"{r.get('provider')}/{r.get('outcome')}/{r.get('fallback_reason')}/{r.get('latency_ms')}ms")
        elif r["kind"] == "llm_chain":
            out.append(f"chain:{r.get('outcome')} attempts={r.get('attempts')} providers={r.get('providers')}")
        elif r["kind"] == "preflight":
            out.append(f"preflight:{r.get('provider')}={r.get('decision')}({r.get('reason')})")
        elif r["kind"] == "disabled":
            out.append(f"disabled:{r.get('provider')} status={r.get('status')}")
    return out


# ---------------------------------------------------------------------------
# Evaluation (pure)
# ---------------------------------------------------------------------------

def answered_by(records: list[dict]) -> str | None:
    hits = [r.get("provider") for r in records if r["kind"] == "llm_call" and r.get("outcome") == "answered"]
    return hits[-1] if hits else None


def genuine_failures(records: list[dict], fired: list[str]) -> list[dict]:
    """Failed or invalid llm_call attempts that were NOT produced by an injection of this request."""
    remaining = list(fired)
    out = []
    for r in records:
        if r["kind"] != "llm_call" or r.get("outcome") not in ("failed", "invalid_output"):
            continue
        if r.get("provider") in remaining:
            remaining.remove(r.get("provider"))
            continue
        out.append({"provider": r.get("provider"), "outcome": r.get("outcome"), "reason": r.get("fallback_reason")})
    return out


def evaluate(sc: Scenario, rec: dict) -> tuple[bool, list[str]]:
    """PASS or FAIL against the scenario's expectation, with the reasons for a FAIL."""
    why: list[str] = []
    if sc.expect == "unavailable":
        if rec["http_status"] not in (429, 503):
            why.append(f"expected 429 or 503, got {rec['http_status']}")
        ra = rec.get("retry_after_s")
        if not (isinstance(ra, int) and ra >= 1):
            why.append(f"missing or invalid Retry-After ({ra!r})")
        if rec.get("has_answer_body"):
            why.append("response carried answer content")
        if rec.get("real_calls"):
            why.append(f"real provider calls were made: {rec['real_calls']}")
    else:
        if rec["http_status"] != 200:
            why.append(f"HTTP {rec['http_status']}")
        elif rec.get("status") not in ("answered", "partial"):
            why.append(f"answer status {rec.get('status')!r}")
        if not rec.get("verified_claims"):
            why.append("no verified claims")
        if sc.expect_provider and rec.get("answered_by") != sc.expect_provider:
            why.append(f"answered by {rec.get('answered_by')!r}, expected {sc.expect_provider!r}")
        if rec.get("citations_in_asked_repo") is not True:
            why.append("cited SHAs not all in the asked repository")
        if rec.get("retrieved_other_repo"):
            why.append("retrieved commits from another repository")
        if sc.voice:
            v = rec.get("voice") or {}
            if v.get("stt_status") != 200:
                why.append(f"STT HTTP {v.get('stt_status')}")
            t = rec.get("tts") or {}
            if not (t.get("status") == 200 and str(t.get("content_type", "")).startswith("audio/mpeg")
                    and (t.get("bytes") or 0) >= MIN_TTS_BYTES):
                why.append(f"TTS check failed: {t}")
    for pid in sc.expect_fired:
        if pid not in rec.get("injected_fired", []):
            why.append(f"injection on {pid} did not fire")
    events = {(r.get("provider"), r.get("outcome")) for r in rec.get("telemetry_raw", []) if r["kind"] == "llm_call"}
    for ev in sc.expect_events:
        if tuple(ev) not in events:
            why.append(f"telemetry lacks {ev[0]}/{ev[1]}")
    if rec.get("genuine_failures"):
        why.append(f"genuine provider failure: {rec['genuine_failures']}")
    return (not why), why


def neuron_guard(used: float, observed_max: float | None, cf_calls: int) -> bool:
    """True when the scenario's Cloudflare calls still fit under the 60 percent cap."""
    per_call = max(observed_max or 0.0, NEURON_EST_PER_CALL)
    return used + per_call * cf_calls <= NEURON_CAP


def groq_guard(spent: int, groq_calls: int, budget: int = GROQ_BUDGET) -> bool:
    return spent + GROQ_EST_PER_CALL * groq_calls <= budget


def wait_cleared(health, ids, sleep=time.sleep, cap: float = MAX_WAIT_S) -> float:
    """Sleep until every id's cooldown has expired (capped). No reset. Returns seconds slept."""
    need = max([health.remaining(i) for i in ids] or [0.0])
    if need <= 0:
        return 0.0
    secs = min(cap, need + 0.5)
    sleep(secs)
    return secs


# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------

def scrub(text: str, secrets: list) -> str:
    """*secrets* holds ``(value, replacement)`` pairs; the CF account id maps to ``<account_id>``."""
    for value, repl in secrets:
        if value and len(value) >= 6:
            text = text.replace(value, repl)
    text = re.sub(r"(/accounts/)[0-9A-Za-z]{16,}", r"\1" + ACCOUNT_PLACEHOLDER, text)
    text = re.sub(r"\b[0-9a-f]{32}\b", ACCOUNT_PLACEHOLDER, text)
    text = re.sub(r"\bgsk_[A-Za-z0-9]+", "<redacted>", text)
    return text


# ---------------------------------------------------------------------------
# Live run
# ---------------------------------------------------------------------------

def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()


def ask(client, sc: Scenario, question: str, repo_name: str, repo_id: str, ctx, ledger: Ledger,
        tele: ChainTelemetry, health) -> dict:
    ledger.clear_request()
    tele.records.clear()
    ledger.arm(sc.inject)
    t = time.perf_counter()
    resp = client.post("/rag/answer", json={"question": question, "repo_id": repo_id})
    latency = round(time.perf_counter() - t, 3)
    ledger.disarm()
    raw = list(tele.records)
    rec: dict = {"http_status": resp.status_code, "latency_s": latency, "telemetry_raw": raw,
                 "telemetry": summarize_telemetry(raw), "injected_fired": list(ledger.fired),
                 "answered_by": answered_by(raw), "real_calls": [c["provider"] for c in ledger.calls],
                 "provider_calls": [dict(c) for c in ledger.calls]}
    ra = resp.headers.get("retry-after")
    rec["retry_after_s"] = int(ra) if ra and ra.isdigit() else ra
    rec["genuine_failures"] = genuine_failures(raw, ledger.fired)
    rec["groq_tokens"] = sum(c.get("tokens") or 0 for c in ledger.calls if c["provider"].startswith("groq"))
    neu = [c["neurons"] for c in ledger.calls if c.get("neurons") is not None]
    rec["neurons"] = round(sum(neu), 3) if neu else None
    rec["cooldowns_after_s"] = {i: round(health.remaining(i), 1) for i in CHAIN}
    if resp.status_code == 200:
        body = resp.json()
        retrieved, cited = list(body.get("retrieved_shas", [])), list(body.get("cited_shas", []))
        rec.update(status=body.get("status"), verified_claims=len(body.get("claims", [])),
                   dropped_claims=len(body.get("dropped", [])),
                   dropped_reasons=[d.get("reason") for d in body.get("dropped", [])],
                   citations=[ctx.key_of.get(s, s[:10]) for s in cited],
                   citations_in_asked_repo=all(ctx.repo_of.get(s) == repo_name for s in cited) and bool(cited),
                   cited_in_retrieved=all(s in retrieved for s in cited),
                   retrieved_other_repo=sum(ctx.repo_of.get(s) != repo_name for s in retrieved),
                   answer=body.get("text"))
    else:
        try:
            body = resp.json()
        except Exception:
            body = {}
        rec["has_answer_body"] = bool(isinstance(body, dict) and (body.get("claims") or body.get("text")))
        rec["error_class"] = "rate_limited" if resp.status_code == 429 else "unavailable"
    return rec


def run(ns: argparse.Namespace) -> dict:
    os.chdir(BACKEND)
    os.environ["LLM_PROVIDERS"] = ",".join(CHAIN)
    os.environ["LLM_ANSWER_CACHE"] = "0"
    tmp = Path(tempfile.mkdtemp(prefix="nc_chain_"))
    store_dir = tmp / "store"
    if (BACKEND / "chroma_data").resolve() in (store_dir.resolve(), *store_dir.resolve().parents):
        raise SystemExit("refusing to use backend/chroma_data")
    os.environ["CHROMA_PERSIST_DIR"] = str(store_dir)
    os.environ["REPO_ALLOWED_ROOTS"] = str(tmp / "repos")
    pool = RERUN_SCENARIOS if ns.rerun_4a else SCENARIOS
    scenarios = [s for s in pool if not ns.only or s.sid in ns.only]
    try:
        repos = build_fixture_repos(tmp / "repos")
        sha_by_key = {k: v for r in repos.values() for k, v in r.sha_by_key.items()}
        ctx = scoring.Context(
            repo_of={sha: name for name, r in repos.items() for sha in r.key_by_sha},
            key_of={sha: key for r in repos.values() for sha, key in r.key_by_sha.items()},
            evidence={r.sha_by_key[k]: txt for r in repos.values() for k, txt in r.evidence_text.items()},
            store_shas=set(sha_by_key.values()))
        import main
        from fastapi.testclient import TestClient
        from rag.provider_health import shared_health
        quiet_http_logs()
        s = main.settings
        secrets = [(getattr(s, "cf_account_id", None), ACCOUNT_PLACEHOLDER),
                   (getattr(s, "cf_api_token", None), "<redacted>"),
                   (getattr(s, "groq_api_key", None), "<redacted>"),
                   (getattr(s, "llm_fallback_api_key", None), "<redacted>")]
        secrets = [x for x in secrets if x[0]]
        chain_ids = [p.id for p in __import__("rag.providers", fromlist=["resolve_chain"]).resolve_chain(s)]
        if tuple(chain_ids) != CHAIN:
            raise SystemExit(f"chain did not resolve to {CHAIN}: got {chain_ids}")
        health = shared_health()
        health.reset()
        questions = rss.all_questions()
        ffmpeg, conv = rss.find_converter()
        voice_audio, voice_note = None, ""
        voice_sc = next((x for x in scenarios if x.voice), None)
        if voice_sc and ffmpeg:
            try:
                voice_audio = rss.make_webm(ffmpeg, questions[voice_sc.qid]["question"], s.tts_voice, tmp, "v")
                if not voice_audio.startswith(b"\x1a\x45\xdf\xa3"):
                    voice_note, voice_audio = "converted audio lacks the EBML magic", None
            except Exception as exc:
                voice_note = f"audio preparation failed ({type(exc).__name__})"
        elif voice_sc:
            voice_note = "no ffmpeg found"

        ledger = Ledger()
        results: list[dict] = []
        stop_reason = "all scenarios ran"
        groq_spent, neurons_used, neuron_max = 0, 0.0, None
        t0 = time.perf_counter()
        with TestClient(main.app, raise_server_exceptions=False) as client, ChainTelemetry() as tele:
            repo_ids = {}
            for name, repo in repos.items():
                r = client.post("/ingest", json={"repo_path": str(repo.path)})
                if r.status_code != 200:
                    raise SystemExit(f"ingest {name} failed: HTTP {r.status_code}")
                repo_ids[name] = r.json()["repo_id"]
                install_proxies(main.resolve_engine(repo_ids[name]), ledger)
            print("ingested", sorted(repo_ids), "chain", chain_ids, flush=True)

            for sc in scenarios:
                q = questions[sc.qid]
                if not groq_guard(groq_spent, sc.groq_calls + (1 if sc.voice else 0)):
                    results.append({"sid": sc.sid, "name": sc.name, "result": "SKIPPED", "why": ["Groq token budget"]})
                    continue
                if not neuron_guard(neurons_used, neuron_max, sc.cf_calls):
                    results.append({"sid": sc.sid, "name": sc.name, "result": "SKIPPED",
                                    "why": [f"Cloudflare neuron cap {NEURON_CAP} would be exceeded"]})
                    continue
                waited = wait_cleared(health, sc.wait_for, sleep=time.sleep) if sc.wait_for else 0.0
                if sc.pause_s:
                    time.sleep(sc.pause_s)
                    waited += sc.pause_s
                voice_info = None
                question = q["question"]
                if sc.voice:
                    if voice_audio is None:
                        results.append({"sid": sc.sid, "name": sc.name, "result": "SKIPPED", "why": [voice_note or "no audio"]})
                        continue
                    voice_info = rss.transcribe(client, voice_audio)
                    if voice_info.get("stt_status") != 200 or not voice_info.get("transcript"):
                        rec = {"http_status": voice_info.get("stt_status"), "voice": voice_info, "telemetry": [],
                               "telemetry_raw": [], "injected_fired": [], "genuine_failures": []}
                        results.append({"sid": sc.sid, "name": sc.name, "question_id": sc.qid, "result": "FAIL",
                                        "why": [f"STT HTTP {voice_info.get('stt_status')}"], **{k: v for k, v in rec.items() if k != "telemetry_raw"}})
                        continue
                    question = voice_info["transcript"]
                rec = ask(client, sc, question, q["repo"], repo_ids[q["repo"]], ctx, ledger, tele, health)
                if voice_info is not None:
                    rec["voice"] = dict(voice_info, transcript_matches=rss._norm(voice_info["transcript"]) == rss._norm(q["question"]))
                    if rec["http_status"] == 200 and rec.get("answer"):
                        t = time.perf_counter()
                        tr = client.post("/tts/stream", json={"text": rec["answer"][:1000]})
                        rec["tts"] = {"status": tr.status_code, "content_type": tr.headers.get("content-type"),
                                      "bytes": len(tr.content), "latency_s": round(time.perf_counter() - t, 3)}
                ok, why = evaluate(sc, rec)
                groq_spent += rec["groq_tokens"]
                if rec.get("neurons"):
                    neurons_used += rec["neurons"]
                    neuron_max = max(neuron_max or 0.0, rec["neurons"])
                out = {k: v for k, v in rec.items() if k != "telemetry_raw"}
                out.update(sid=sc.sid, name=sc.name, question_id=sc.qid, repo=q["repo"], note=sc.note,
                           injected=[f"{p}:{'/'.join(str(x) for x in a)}" for p, a in sc.inject.items()],
                           waited_before_s=round(waited, 1), result="PASS" if ok else "FAIL", why=why)
                results.append(out)
                print(f"  {sc.sid:<3} {out['result']} http={rec['http_status']} by={rec.get('answered_by')} "
                      f"lat={rec['latency_s']}s groq_tokens={rec['groq_tokens']} neurons={rec['neurons']} {why or ''}", flush=True)
                if ns.partial:
                    Path(ns.partial).write_text(scrub(json.dumps(results, indent=1, default=str), secrets), encoding="utf-8")
                if ledger.daily_limit_provider:
                    stop_reason = f"daily limit named by {ledger.daily_limit_provider}; stopped"
                    break
        wall = round(time.perf_counter() - t0, 1)
        coverage = provider_coverage(results)
        return {"generated_at": _now(), "git_commit": _git("rev-parse", "--short", "HEAD"),
                "git_dirty": bool(_git("status", "--porcelain")), "chain": list(CHAIN), "cache": "off",
                "converter": conv, "stop_reason": stop_reason, "wall_s": wall,
                "budget": {"groq_tokens_spent": groq_spent, "groq_budget": GROQ_BUDGET,
                           "cf_neurons_used": round(neurons_used, 2), "cf_neuron_cap": NEURON_CAP,
                           "cf_neuron_allowance": NEURON_ALLOWANCE},
                "provider_coverage": coverage, "scenarios": results,
                "summary": summarize(results), "_secrets": secrets}
    finally:
        try:
            from audio import receiver
            receiver.set_engine_resolver(None)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def provider_coverage(results: list[dict]) -> dict:
    """Per provider: number of PASSED scenarios that it answered with verified claims."""
    cov = {p: 0 for p in CHAIN}
    for r in results:
        if r.get("result") == "PASS" and r.get("answered_by") in cov:
            cov[r["answered_by"]] += 1
    return cov


def summarize(results: list[dict]) -> dict:
    ran = [r for r in results if r.get("result") in ("PASS", "FAIL")]
    injected = sum(len(r.get("injected_fired", [])) for r in ran)
    genuine = [{"sid": r["sid"], **g} for r in ran for g in r.get("genuine_failures", [])]
    lat = [r["latency_s"] for r in ran if r.get("http_status") == 200 and "latency_s" in r]
    return {"scenarios": len(results), "ran": len(ran), "passed": sum(r["result"] == "PASS" for r in ran),
            "failed": [r["sid"] for r in ran if r["result"] == "FAIL"],
            "skipped": [r["sid"] for r in results if r.get("result") == "SKIPPED"],
            "injected_failures_fired": injected, "genuine_failures": genuine,
            "latency_p50_s": rss.percentile(lat, 50), "latency_p95_s": rss.percentile(lat, 95)}


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def render_markdown(res: dict) -> str:
    s, b = res["summary"], res["budget"]
    L = [f"# Phase 11 chain acceptance ({res['generated_at']})", "",
         "Observed numbers from one live run on one machine and day. Real provider calls are marked genuine; "
         "faults created by the harness are marked injected. The app was `main.app` through `TestClient` with a temporary "
         "Chroma store (`ledgerd` and `beacon` fixtures), one persistent `shared_health()` and no cooldown reset after start "
         "(the runner only waited for cooldowns to expire). The answer cache was off. `backend/chroma_data/` was not used.", "",
         "## Run", "",
         f"- Commit `{res['git_commit']}` (uncommitted Phase 11 code present: {res['git_dirty']})",
         f"- Chain: {', '.join(res['chain'])}; stop reason: {res['stop_reason']}; wall time {res['wall_s']} s",
         f"- Groq tokens spent {b['groq_tokens_spent']} of {b['groq_budget']}; Cloudflare neurons used {b['cf_neurons_used']} "
         f"(cap {b['cf_neuron_cap']} of {b['cf_neuron_allowance']} per day)",
         f"- Passed {s['passed']} of {s['ran']} scenarios run; failed {s['failed'] or 'none'}; skipped {s['skipped'] or 'none'}",
         f"- Injected failures fired: {s['injected_failures_fired']}; genuine provider failures: {s['genuine_failures'] or 'none'}",
         f"- Latency of HTTP 200 answers: p50 {s['latency_p50_s']} s, p95 {s['latency_p95_s']} s (n small)",
         f"- Verified live answers per provider (passed scenarios): {res['provider_coverage']}", "",
         "## Scenarios", "",
         "| # | scenario | HTTP | status | answered by | verified | dropped | cited in asked repo | latency s | Groq tokens | neurons | injected | result |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["scenarios"]:
        L.append(f"| {r['sid']} | {r['name']} | {r.get('http_status', '-')} | {r.get('status') or '-'} | "
                 f"{r.get('answered_by') or '-'} | {r.get('verified_claims', '-')} | {r.get('dropped_claims', '-')} | "
                 f"{r.get('citations_in_asked_repo', '-')} | {r.get('latency_s', '-')} | {r.get('groq_tokens', '-')} | "
                 f"{r.get('neurons') if r.get('neurons') is not None else '-'} | {', '.join(r.get('injected', [])) or 'none'} | "
                 f"**{r['result']}** |")
    L += ["", "## Detail", ""]
    for r in res["scenarios"]:
        L += [f"### {r['sid']}. {r['name']} ({r['result']})", ""]
        if r["result"] == "SKIPPED":
            L += [f"- Skipped: {r['why']}", ""]
            continue
        L += [f"- Question `{r.get('question_id')}` on `{r.get('repo')}`; {r.get('note') or ''}",
              f"- Injected (fired): {r.get('injected_fired') or 'none'}; genuine failures: {r.get('genuine_failures') or 'none'}",
              f"- Real provider calls: {r.get('real_calls')}; waited before {r.get('waited_before_s')} s",
              f"- Retry-After: {r.get('retry_after_s')}; cooldowns after (s): {r.get('cooldowns_after_s')}",
              f"- Citations: {r.get('citations')}; retrieved from another repo: {r.get('retrieved_other_repo')}; "
              f"dropped reasons: {r.get('dropped_reasons')}",
              f"- Telemetry: {'; '.join(r.get('telemetry', [])) or '-'}"]
        if r.get("voice"):
            v = r["voice"]
            L.append(f"- Voice: STT HTTP {v.get('stt_status')} in {v.get('stt_latency_s')} s; transcript matches intended text: "
                     f"{v.get('transcript_matches')}; TTS {r.get('tts')}")
        if r["why"]:
            L.append(f"- FAIL reasons: {r['why']}")
        L.append("")
    L += ["## Limits", "",
          "- Single samples. Injected failures never reached the network; the answering provider in each scenario was a real call.",
          "- Scenario 4 uses a 20 s injected hint (not 3 s) on groq_120b so the next request can observe the skip while the real Cloudflare and Groq calls run.",
          "- A scenario that needed a provider skipped for budget is marked SKIPPED, not PASS.",
          "- Cloudflare neurons are the sum of the `cf-ai-neurons` response header over real calls.", ""]
    return "\n".join(L)


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Phase 11 live chain acceptance.")
    ap.add_argument("--list", action="store_true", help="print the scenarios and exit (no network)")
    ap.add_argument("--only", default="", help="comma-separated scenario ids")
    ap.add_argument("--rerun-4a", action="store_true", help="run the 3r, 4ar and 4br re-run scenarios instead")
    ap.add_argument("--tag", default=TAG)
    ap.add_argument("--partial", default=None)
    ns = ap.parse_args(argv)
    ns.only = [x.strip() for x in ns.only.split(",") if x.strip()]
    if ns.rerun_4a and ns.tag == TAG:
        ns.tag = TAG + "_rerun_4a"
    return ns


def main(argv=None) -> None:
    ns = parse_args(argv)
    if ns.list:
        for sc in SCENARIOS:
            print(sc.sid, sc.name, sc.qid, sc.inject, sc.expect_provider or sc.expect)
        return
    RESULTS.mkdir(exist_ok=True)
    if ns.partial is None:
        ns.partial = str(RESULTS / f"{ns.tag}.partial.json")
    res = run(ns)
    secrets = res.pop("_secrets", [])
    (RESULTS / f"{ns.tag}.json").write_text(scrub(json.dumps(res, indent=1, ensure_ascii=False, default=str), secrets), encoding="utf-8")
    (RESULTS / f"{ns.tag}.md").write_text(scrub(render_markdown(res), secrets), encoding="utf-8")
    try:
        Path(ns.partial).unlink()
    except OSError:
        pass
    print(f"wrote {ns.tag}.json and .md; summary {res['summary']}", flush=True)


if __name__ == "__main__":
    main()
