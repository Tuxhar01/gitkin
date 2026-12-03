# Phase 17 task 101: judge authentication (signed session cookie, auth middleware, Origin check, throttle).
# No network and no provider calls.

from __future__ import annotations

import logging
import re

import pytest
from fastapi import FastAPI
from fastapi import Request
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
from starlette.routing import Route

from demo import auth as demo_auth, config as demo
from tests.test_demo_mode import (AUTH_ENV, _client, _load_main, _reset_receiver, demo_store)  # noqa: F401  (fixtures)

PASSWORD = AUTH_ENV["DEMO_PASSWORD"]
ORIGIN = AUTH_ENV["DEMO_PUBLIC_ORIGIN"]
SECRET = AUTH_ENV["DEMO_SESSION_SECRET"].encode()


@pytest.fixture()
def api(demo_store, tmp_path, monkeypatch):
    """Unauthenticated demo client (no cookie, no Origin header)."""
    main = _load_main(monkeypatch, tmp_path, demo_env={"DEMO_MODE": "1", "DEMO_STORE_DIR": str(demo_store.dir), **AUTH_ENV})
    client = _client(main)
    client.main = main
    return client


def _login(client, password=PASSWORD, origin=ORIGIN):
    return client.post("/demo/login", json={"password": password}, headers={"Origin": origin} if origin else {})


def _cookie_value(response) -> str:
    m = re.match(r"gitkin_demo=([^;]+)", response.headers["set-cookie"])
    assert m
    return m.group(1)


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

def test_token_round_trip():
    token = demo_auth.issue_token(SECRET, 3600, now=1000)
    sid = demo_auth.verify_token(SECRET, token, now=1001)
    assert sid and len(sid) >= 20
    assert demo_auth.verify_token(SECRET, token, now=1000 + 3600) is None          # expired exactly at expiry
    assert demo_auth.verify_token(b"x" * 32, token, now=1001) is None              # wrong secret


@pytest.mark.parametrize("bad", ["", ".", "abc", "a.b.c", "a." + "b" * 43, "Ã©.Ã©", "x" * 2000])
def test_malformed_tokens_are_rejected(bad):
    assert demo_auth.verify_token(SECRET, bad) is None


_sid = st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_", min_size=1, max_size=32)


@settings(max_examples=100, deadline=None)
@given(sid=_sid, issued=st.integers(0, 2_000_000_000), ttl=st.integers(1, 10**6), data=st.data())
def test_token_property_round_trip_tamper_and_expiry(sid, issued, ttl, data):
    """**Validates: Requirements 101.4, 101.7**"""
    token = demo_auth.sign_token(SECRET, sid, issued, issued + ttl)
    assert demo_auth.verify_token(SECRET, token, now=issued) == sid
    assert demo_auth.verify_token(SECRET, token, now=issued + ttl) is None
    assert demo_auth.verify_token(SECRET, token, now=issued + ttl + data.draw(st.integers(0, 10**6))) is None
    i = data.draw(st.integers(0, len(token) - 1))
    replacement = data.draw(st.characters(min_codepoint=33, max_codepoint=126).filter(lambda c: c != token[i]))
    assert demo_auth.verify_token(SECRET, token[:i] + replacement + token[i + 1:], now=issued) is None


# ---------------------------------------------------------------------------
# Settings fail closed
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("key,value", [
    ("DEMO_PASSWORD", None), ("DEMO_PASSWORD", "short"), ("DEMO_PASSWORD", "x" * 15),
    ("DEMO_SESSION_SECRET", None), ("DEMO_SESSION_SECRET", "s" * 31),
    ("DEMO_PUBLIC_ORIGIN", None), ("DEMO_PUBLIC_ORIGIN", "gitkin.onrender.com"),
    ("DEMO_PUBLIC_ORIGIN", "https://gitkin.onrender.com/path"), ("DEMO_PUBLIC_ORIGIN", "http://gitkin.onrender.com"),
    ("DEMO_PUBLIC_ORIGIN", "http://localhost:8000"),                       # http needs DEMO_COOKIE_INSECURE=1
    ("DEMO_SESSION_TTL_S", "abc"), ("DEMO_SESSION_TTL_S", "5"),
])
def test_invalid_auth_settings_are_not_ready_without_leaking_values(key, value):
    env = dict(AUTH_ENV)
    if value is None:
        env.pop(key)
    else:
        env[key] = value
    status, cfg = demo.load_auth_settings(env)
    assert status.ready is False and cfg is None
    assert key in status.reason
    for secret_value in (AUTH_ENV["DEMO_PASSWORD"], AUTH_ENV["DEMO_SESSION_SECRET"]):
        assert secret_value not in status.reason


def test_valid_auth_settings_and_local_insecure_cookie_option():
    status, cfg = demo.load_auth_settings(AUTH_ENV)
    assert status.ready and cfg.ttl_s == 43200 and cfg.cookie_secure is True and cfg.public_origin == ORIGIN
    local = {**AUTH_ENV, "DEMO_PUBLIC_ORIGIN": "http://localhost:8000", "DEMO_COOKIE_INSECURE": "1"}
    status, cfg = demo.load_auth_settings(local)
    assert status.ready and cfg.cookie_secure is False
    remote = {**AUTH_ENV, "DEMO_COOKIE_INSECURE": "1", "DEMO_PUBLIC_ORIGIN": "http://gitkin.example.test"}
    assert demo.load_auth_settings(remote)[0].ready is False       # the escape hatch is for localhost only


@pytest.mark.parametrize("missing", ["DEMO_PASSWORD", "DEMO_SESSION_SECRET", "DEMO_PUBLIC_ORIGIN"])
def test_service_is_not_ready_when_a_setting_is_missing(demo_store, tmp_path, monkeypatch, missing):
    env = {"DEMO_MODE": "1", "DEMO_STORE_DIR": str(demo_store.dir), **AUTH_ENV}
    env.pop(missing)
    main = _load_main(monkeypatch, tmp_path, demo_env=env)
    client = _client(main)
    assert demo.demo_ready() is False and main.store is None
    assert client.get("/repos").status_code == 503
    assert client.post("/demo/login", json={"password": PASSWORD}, headers={"Origin": ORIGIN}).status_code == 503
    status = client.get("/demo/status")
    assert status.status_code == 200 and status.json() == {"demo": True, "ready": False, "authenticated": False}


# ---------------------------------------------------------------------------
# Login, logout, status
# ---------------------------------------------------------------------------

def test_wrong_password_is_401_and_sets_no_cookie(api):
    for body in ({"password": "nope"}, {"password": ""}, {"password": 5}, {}, [], {"password": "x" * 500}):
        demo_auth.reset_throttle()
        r = api.post("/demo/login", json=body, headers={"Origin": ORIGIN})
        assert r.status_code == 401 and "set-cookie" not in r.headers
    demo_auth.reset_throttle()
    r = api.post("/demo/login", content=b"not json", headers={"Origin": ORIGIN})
    assert r.status_code == 401 and "set-cookie" not in r.headers


def test_right_password_sets_a_hardened_cookie(api):
    r = _login(api)
    assert r.status_code == 200 and r.json() == {"authenticated": True}
    cookie = r.headers["set-cookie"]
    lowered = cookie.lower()
    assert cookie.startswith("gitkin_demo=")
    for attr in ("httponly", "secure", "samesite=strict", "path=/", "max-age=43200"):
        assert attr in lowered, attr
    assert PASSWORD not in cookie and PASSWORD not in r.text
    assert demo_auth.verify_token(SECRET, _cookie_value(r)) is not None


def test_logout_clears_the_cookie(api):
    token = _cookie_value(_login(api))
    r = api.post("/demo/logout", headers={"Origin": ORIGIN, "Cookie": f"gitkin_demo={token}"})
    assert r.status_code == 200
    cleared = r.headers["set-cookie"].lower()
    assert "gitkin_demo=" in cleared and ("max-age=0" in cleared or "1970" in cleared)


def test_status_is_open_and_shows_repo_only_when_authenticated(api):
    anon = api.get("/demo/status")
    assert anon.status_code == 200 and anon.json() == {"demo": True, "ready": True, "authenticated": False}
    token = _cookie_value(_login(api))
    body = api.get("/demo/status", headers={"Cookie": f"gitkin_demo={token}"}).json()
    assert body["authenticated"] is True
    repo = body["repo"]
    assert set(repo) == {"repo_id", "name", "commit_count", "source", "sha"}
    assert repo["repo_id"] == demo.allowed_repo_id() and repo["name"] == "alpha"
    assert "demo_store" not in str(body)
    bad = api.get("/demo/status", headers={"Cookie": "gitkin_demo=garbage"}).json()
    assert bad["authenticated"] is False and "repo" not in bad


# ---------------------------------------------------------------------------
# Every protected route
# ---------------------------------------------------------------------------

OPEN = {"/demo/login", "/demo/status", "/healthz"}


def _routes(app):
    """(method, path) for every route: the OpenAPI paths (covers included routers) plus plain Routes (docs)."""
    found = set()
    for template, ops in app.openapi()["paths"].items():
        for method in ops:
            found.add((method.upper(), re.sub(r"\{[^}]+\}", "0123456789abcdef", template)))
    for route in app.routes:
        if isinstance(route, Route):
            found.update((m, route.path) for m in (route.methods or set()) - {"HEAD", "OPTIONS"})
    return sorted(found)


def test_every_protected_route_needs_the_cookie(api):
    token = _cookie_value(_login(api))
    routes = [(m, p) for m, p in _routes(api.main.app) if p not in OPEN]
    assert len(routes) >= 15 and {("POST", "/ingest"), ("GET", "/tts/stream"), ("POST", "/audio/stt"), ("POST", "/demo/logout")} <= set(routes)
    for method, path in routes:
        body = {"json": {}} if method != "GET" else {}
        denied = api.request(method, path, headers={"Origin": ORIGIN}, **body)
        assert denied.status_code == 401 and denied.json() == {"detail": "Authentication required"}, (method, path)
        passed = api.request(method, path, headers={"Origin": ORIGIN, "Cookie": f"gitkin_demo={token}"}, **body)
        assert passed.status_code != 401, (method, path)
    # An unknown path is also denied before routing.
    assert api.get("/definitely-not-a-route").status_code == 401


def test_invalid_or_expired_cookies_are_401(api):
    expired = demo_auth.issue_token(SECRET, 60, now=1)
    forged = demo_auth.issue_token(b"z" * 40, 3600)
    for value in (expired, forged, "garbage", ""):
        assert api.get("/repos", headers={"Cookie": f"gitkin_demo={value}"}).status_code == 401
    assert api.get("/repos", headers={"Cookie": "\x00;;=="}).status_code == 401


def test_auth_runs_before_the_demo_guards(api):
    assert api.post("/ingest", json={"repo_path": "x"}, headers={"Origin": ORIGIN}).status_code == 401
    token = _cookie_value(_login(api))
    r = api.post("/ingest", json={"repo_path": "x"}, headers={"Origin": ORIGIN, "Cookie": f"gitkin_demo={token}"})
    assert r.status_code == 403 and "demo" in r.json()["detail"].lower()


def test_session_id_is_attached_to_the_request(api):
    seen = {}

    @api.main.app.get("/_probe_session")
    async def probe(request: Request):
        seen["sid"] = request.state.demo_session_id
        return {}

    token = _cookie_value(_login(api))
    r = api.get("/_probe_session", headers={"Cookie": f"gitkin_demo={token}"})
    assert r.status_code == 200 and seen["sid"] == demo_auth.verify_token(SECRET, token)


def test_app_mounted_under_api_is_protected_too(api):
    root = FastAPI()
    root.mount("/api", api.main.app)
    client = TestClient(root, raise_server_exceptions=False)
    assert client.get("/api/repos").status_code == 401
    assert client.get("/api/demo/status").json()["demo"] is True
    r = client.post("/api/demo/login", json={"password": PASSWORD}, headers={"Origin": ORIGIN})
    assert r.status_code == 200
    token = _cookie_value(r)
    assert client.get("/api/repos", headers={"Cookie": f"gitkin_demo={token}"}).status_code == 200
    assert client.post("/api/ingest", json={"repo_path": "x"}, headers={"Origin": ORIGIN}).status_code == 401


# ---------------------------------------------------------------------------
# Origin check
# ---------------------------------------------------------------------------

def test_login_requires_the_public_origin(api):
    assert _login(api, origin="https://evil.example").status_code == 403
    assert _login(api, origin="null").status_code == 403
    assert _login(api, origin=None).status_code == 403                      # neither Origin nor Referer
    assert _login(api, origin=ORIGIN + ".evil.example").status_code == 403
    ok = api.post("/demo/login", json={"password": PASSWORD}, headers={"Referer": ORIGIN + "/some/page?q=1"})
    assert ok.status_code == 200                                            # Referer fallback
    bad = api.post("/demo/login", json={"password": PASSWORD}, headers={"Referer": "https://evil.example/"})
    assert bad.status_code == 403
    both = api.post("/demo/login", json={"password": PASSWORD}, headers={"Origin": "https://evil.example", "Referer": ORIGIN + "/"})
    assert both.status_code == 403                                          # Origin wins over Referer


def test_state_changing_requests_with_a_bad_origin_get_403_even_with_a_session(api):
    token = _cookie_value(_login(api))
    cookie = {"Cookie": f"gitkin_demo={token}"}
    for method in ("POST", "DELETE", "PUT", "PATCH"):
        for headers in ({**cookie}, {**cookie, "Origin": "https://evil.example"}):
            r = api.request(method, "/rag/answer", headers=headers, json={})
            assert r.status_code == 403, (method, headers)
    assert api.get("/repos", headers=cookie).status_code == 200            # GET needs no Origin


# ---------------------------------------------------------------------------
# Throttle
# ---------------------------------------------------------------------------

def test_five_failures_then_429_with_retry_after(api):
    for _ in range(5):
        assert _login(api, "wrong-password").status_code == 401
    r = _login(api, "wrong-password")
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert _login(api).status_code == 429                                   # even the right password waits


def test_successful_logins_are_not_counted_as_failures(api):
    for _ in range(4):
        assert _login(api, "wrong-password").status_code == 401
    for _ in range(10):
        assert _login(api).status_code == 200
    assert _login(api, "wrong-password").status_code == 401                 # 5th failure
    assert _login(api, "wrong-password").status_code == 429


def test_global_limit_blocks_every_client(api):
    demo_auth.throttle = demo_auth.LoginThrottle(per_key=100, global_limit=3)
    for _ in range(3):
        assert _login(api, "wrong-password").status_code == 401
    r = _login(api)
    assert r.status_code == 429 and "retry-after" in r.headers


def test_throttle_window_expires_and_memory_is_bounded():
    t = demo_auth.LoginThrottle(per_key=2, global_limit=100, window_s=10)
    t.record_failure("a", now=0)
    t.record_failure("a", now=1)
    assert t.retry_after("a", now=2) > 0 and t.retry_after("b", now=2) == 0
    assert t.retry_after("a", now=12) == 0
    small = demo_auth.LoginThrottle(per_key=2, global_limit=10_000, window_s=10, max_keys=5)
    for i in range(50):
        small.record_failure(f"k{i}", now=0)
    assert len(small._keys) <= 5


# ---------------------------------------------------------------------------
# Logging and local mode
# ---------------------------------------------------------------------------

def test_password_and_token_never_reach_the_logs(api, caplog):
    caplog.set_level(logging.DEBUG)
    wrong = "wrong-password-value-123"
    _login(api, wrong)
    ok = _login(api)
    token = _cookie_value(ok)
    api.get("/repos", headers={"Cookie": f"gitkin_demo={token}"})
    api.post("/demo/login", json={"password": PASSWORD}, headers={"Origin": "https://evil.example"})
    text = caplog.text
    assert "demo login failed" in text and "demo login ok" in text
    for forbidden in (PASSWORD, wrong, token, AUTH_ENV["DEMO_SESSION_SECRET"], "testclient"):
        assert forbidden not in text


def test_local_mode_has_no_auth_and_no_demo_login(tmp_path, monkeypatch):
    main = _load_main(monkeypatch, tmp_path, demo_env=None)
    client = TestClient(main.app, raise_server_exceptions=False)
    assert main.DEMO_MODE is False
    assert client.get("/demo/status").json() == {"demo": False}
    assert client.post("/demo/login", json={"password": PASSWORD}).status_code == 404
    assert client.post("/demo/logout").status_code == 404
    assert client.get("/repos").status_code == 200                          # no cookie needed
    assert all(type(m).__name__ != "Middleware" or m.cls.__name__ not in ("DemoAuthMiddleware", "DemoGuardMiddleware")
               for m in main.app.user_middleware)
