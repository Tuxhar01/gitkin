"""Offline tests for tools/diagnose_gemini.py (Requirement 48). No network."""
from __future__ import annotations

import fnmatch
import json

import httpx
import pytest

from tools import diagnose_gemini as dg

KEY = "AIzaSyFAKEFAKEFAKEFAKEFAKEFAKE12345"


@pytest.mark.parametrize("args,kwargs,expected", [
    ((404, "NOT_FOUND", "models/x is not found"), {"model_listed": True}, dg.MODEL_UNAVAILABLE),
    ((404, "", "Not Found"), {}, dg.UNSUPPORTED_ENDPOINT),
    ((400, "INVALID_ARGUMENT", "Invalid JSON payload: unknown name responseSchema"), {}, dg.PARAMETER_INCOMPATIBILITY),
    ((400, "INVALID_ARGUMENT", "API key not valid"), {}, dg.INVALID_CONFIG),
    ((429, "RESOURCE_EXHAUSTED", "quota"), {}, dg.QUOTA_EXHAUSTED),
    ((403, "PERMISSION_DENIED", "denied"), {}, dg.ACCOUNT_RESTRICTION),
    ((400, "FAILED_PRECONDITION", "billing"), {}, dg.ACCOUNT_RESTRICTION),
    ((503, "UNAVAILABLE", "overloaded"), {}, dg.PROVIDER_OVERLOAD),
    ((None, "", "ReadTimeout"), {"timeout": True}, dg.NETWORK_TIMEOUT),
    ((None, "", "ConnectError"), {}, dg.NETWORK_TIMEOUT),
])
def test_classifier_mapping(args, kwargs, expected):
    assert dg.classify(*args, **kwargs) == expected
    assert expected in dg.CATEGORIES


def test_sanitize_redacts_key_and_query():
    text = f"GET https://x/v1beta/models?key={KEY}&pageSize=5 failed; header x-goog-api-key: {KEY}; raw {KEY}"
    out = dg.sanitize(text, KEY)
    assert KEY not in out and "AIza" not in out and "key=" not in out.replace("[redacted]", "")
    assert dg.sanitize("x" * 500, KEY).endswith("...") and len(dg.sanitize("x" * 500)) <= 203


def test_sanitize_url_drops_query():
    url = f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000&key={KEY}"
    out = dg.sanitize_url(url, KEY)
    assert "?" not in out and KEY not in out


class _Models:
    def list(self):
        raise RuntimeError("boom")


class _Compat:
    models = _Models()


def _runner(handler, sleep_log, limit=dg.MAX_CALLS):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return dg.Runner(key=KEY, compat_client=_Compat(), http=http, model="gemini-3.8-flash",
                     sleep=sleep_log.append, budget=dg.CallBudget(limit))


def test_call_cap_backoff_and_header_only_key():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(503, json={"error": {"status": "UNAVAILABLE", "message": f"busy {KEY}"}})

    sleeps: list[float] = []
    diag = _runner(handler, sleeps).run()
    assert diag.calls_used <= dg.MAX_CALLS == 15
    assert all(r.get("x-goog-api-key") == KEY for r in (q.headers for q in seen))
    assert all("key" not in q.url.params for q in seen)
    assert sleeps and set(sleeps) == {dg.BACKOFF_S}
    assert diag.outcome == "no working path"
    # a failing call is retried at most once: no model id appears in more than two records
    models = [r.model for r in diag.records if r.operation == "generateContent"]
    assert all(models.count(m) <= 2 for m in models)
    blob = json.dumps([r.__dict__ for r in diag.records])
    assert KEY not in blob


def test_budget_enforced():
    sleeps: list[float] = []
    diag = _runner(lambda r: httpx.Response(503, json={}), sleeps, limit=3).run()
    assert diag.calls_used == 3
    assert any("call cap" in r.note for r in diag.records)


def test_native_works_compat_fails_with_structured_output():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"models": [
                {"name": "models/gemini-2.0-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding", "supportedGenerationMethods": ["embedContent"]}]})
        if "gemini-3.8-flash" in request.url.path:
            return httpx.Response(404, json={"error": {"status": "NOT_FOUND", "message": "model not found"}})
        body = json.loads(request.content)
        text = '{"status":"ok","claims":[]}' if "generationConfig" in body else "OK"
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})

    diag = _runner(handler, []).run()
    assert diag.native_working_models == ["gemini-2.0-flash"]
    assert diag.structured_ok is True
    assert diag.outcome == "native works and compat does not"
    assert "text-embedding" not in diag.native_generate_models


def test_tool_is_not_collected_by_pytest():
    from pathlib import Path
    assert not fnmatch.fnmatch("diagnose_gemini.py", "test_*.py")
    assert not fnmatch.fnmatch("diagnose_gemini.py", "*_test.py")
    assert Path(dg.__file__).parent.name == "tools"
