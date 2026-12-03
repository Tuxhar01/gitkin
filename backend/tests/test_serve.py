# Phase 17 task 103: Root_App (serve.py): healthz, /api mount, static files, SPA fallback, security headers.
# No network and no provider calls.

from __future__ import annotations

import importlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import audio.receiver as receiver
import serve
import tts.router as tts_router
from tests.phase2_support import make_store, patch_embeddings
from tests.test_demo_mode import (AUTH_ENV, _load_main, _reset_receiver, demo_store)  # noqa: F401  (fixtures)

ORIGIN = AUTH_ENV["DEMO_PUBLIC_ORIGIN"]
PASSWORD = AUTH_ENV["DEMO_PASSWORD"]
INDEX = "<!doctype html><html><body><div id='root'></div></body></html>"


class FakeTTS:
    async def stream_speech(self, text):
        async def gen():
            yield b"ID3"
            yield b"mp3"
        return gen()


@pytest.fixture()
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(INDEX, encoding="utf-8")
    (d / "assets" / "x.js").write_text("console.log(1)", encoding="utf-8")
    (d / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    return d


def _root(main, dist_dir, base_url="http://testserver"):
    client = TestClient(serve.create_app(main.app, dist_dir), raise_server_exceptions=False, base_url=base_url)
    return client


@pytest.fixture()
def local_root(tmp_path, monkeypatch, dist):
    patch_embeddings(monkeypatch)
    main = _load_main(monkeypatch, tmp_path, demo_env=None)
    main.store = make_store(tmp_path)
    return _root(main, dist)


@pytest.fixture()
def demo_root(demo_store, tmp_path, monkeypatch, dist):
    main = _load_main(monkeypatch, tmp_path, demo_env={"DEMO_MODE": "1", "DEMO_STORE_DIR": str(demo_store.dir), **AUTH_ENV})
    client = _root(main, dist, base_url=ORIGIN)
    client.alpha_id = demo_store.alpha.repo_id
    return client


# ---------------------------------------------------------------------------
# healthz
# ---------------------------------------------------------------------------

def test_healthz_ready_in_local_mode(local_root):
    r = local_root.get("/api/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok", "ready": True}


def test_healthz_ready_in_demo_mode_without_a_session(demo_root):
    r = demo_root.get("/api/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok", "ready": True}


def test_healthz_not_ready_reveals_nothing(tmp_path, monkeypatch, dist):
    missing = tmp_path / "no_such_store"
    main = _load_main(monkeypatch, tmp_path, demo_env={"DEMO_MODE": "1", "DEMO_STORE_DIR": str(missing), **AUTH_ENV})
    client = _root(main, dist, base_url=ORIGIN)
    r = client.get("/api/healthz")
    assert r.status_code == 503 and r.json() == {"status": "not_ready", "ready": False}
    assert str(missing) not in r.text and "store" not in r.text.lower()
    assert client.get("/api/repos").status_code == 503      # the mounted API still refuses
    assert client.get("/some/spa/route").status_code == 200  # the UI shell is still served


def test_healthz_reports_starting_until_the_lifespan_finished(local_root):
    local_root.app.state.phase = "starting"
    r = local_root.get("/api/healthz")
    assert r.status_code == 503 and r.json() == {"status": "starting", "ready": False}


# ---------------------------------------------------------------------------
# Mount
# ---------------------------------------------------------------------------

def test_local_mode_api_works_under_the_mount(local_root):
    r = local_root.get("/api/repos")
    assert r.status_code == 200 and r.json() == {"repos": []}


def test_demo_auth_works_under_the_mount(demo_root):
    assert demo_root.get("/api/repos").status_code == 401
    status = demo_root.get("/api/demo/status")                       # the exemption still matches under /api
    assert status.status_code == 200 and status.json()["authenticated"] is False
    assert demo_root.post("/api/demo/login", json={"password": PASSWORD}).status_code == 403   # no Origin
    login = demo_root.post("/api/demo/login", json={"password": PASSWORD}, headers={"Origin": ORIGIN})
    assert login.status_code == 200
    repos = demo_root.get("/api/repos")
    assert repos.status_code == 200 and [x["repo_id"] for x in repos.json()["repos"]] == [demo_root.alpha_id]
    assert "path" not in repos.json()["repos"][0]


def test_demo_guards_see_the_stripped_path_under_the_mount(demo_root):
    demo_root.post("/api/demo/login", json={"password": PASSWORD}, headers={"Origin": ORIGIN})
    assert demo_root.post("/api/ingest", json={"repo_path": "C:\\x"}, headers={"Origin": ORIGIN}).status_code == 403
    foreign = demo_root.get(f"/api/repos/0123456789abcdef/commits/{'a' * 40}")
    assert foreign.status_code == 404


def test_unknown_api_path_is_json_404(local_root, demo_root):
    for client in (local_root,):
        r = client.get("/api/nope")
        assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
        assert "<html" not in r.text.lower()
    demo_root.post("/api/demo/login", json={"password": PASSWORD}, headers={"Origin": ORIGIN})
    r = demo_root.get("/api/nope/deeper")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")


def test_bare_api_path_is_never_html(local_root):
    r = local_root.get("/api", follow_redirects=True)
    assert "<html" not in r.text.lower()


def test_tts_stream_passes_through_the_mount(local_root):
    receiver.set_tts_service(FakeTTS())
    tts_router.set_tts_service(FakeTTS())
    r = local_root.post("/api/tts/stream", json={"text": "hi"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content == b"ID3mp3"
    with local_root.stream("GET", "/api/tts/stream", params={"text": "hi"}) as s:
        assert b"".join(s.iter_bytes()) == b"ID3mp3"
        assert s.headers["x-content-type-options"] == "nosniff"


def test_mounted_app_lifespan_runs_under_the_root_lifespan(dist):
    events: list[str] = []
    inner = FastAPI()

    @inner.on_event("startup")
    def _start():
        events.append("start")

    @inner.on_event("shutdown")
    def _stop():
        events.append("stop")

    with TestClient(serve.create_app(inner, dist)) as client:
        assert events == ["start"] and client.app.state.phase == "up"
    assert events == ["start", "stop"]


def test_main_app_defines_no_startup_handlers():
    import main
    assert not main.app.router.on_startup and not main.app.router.on_shutdown


# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------

def test_spa_fallback_returns_index_for_unknown_non_api_paths(local_root):
    for path in ("/", "/some/spa/route", "/repo/abc"):
        r = local_root.get(path)
        assert r.status_code == 200 and r.text == INDEX and r.headers["content-type"].startswith("text/html")
        assert r.headers["cache-control"] == "no-cache"


def test_hashed_assets_get_long_cache_headers(local_root):
    r = local_root.get("/assets/x.js")
    assert r.status_code == 200 and r.text == "console.log(1)"
    assert "max-age=31536000" in r.headers["cache-control"] and "immutable" in r.headers["cache-control"]


def test_missing_asset_and_missing_file_are_404_not_html(local_root):
    for path in ("/assets/missing.js", "/missing.png"):
        r = local_root.get(path)
        assert r.status_code == 404 and "<html" not in r.text.lower()


def test_root_level_files_are_served_and_traversal_is_refused(local_root, dist):
    assert local_root.get("/favicon.svg").text == "<svg/>"
    (dist.parent / "secret.txt").write_text("secret", encoding="utf-8")
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt"):
        r = local_root.get(path)
        assert "secret" != r.text


def test_non_get_outside_api_is_not_served(local_root):
    assert local_root.post("/some/spa/route").status_code == 405


def test_missing_dist_does_not_break_the_api(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    main = _load_main(monkeypatch, tmp_path, demo_env=None)
    main.store = make_store(tmp_path)
    client = _root(main, tmp_path / "no_dist")
    assert client.get("/api/healthz").status_code == 200
    assert client.get("/api/repos").status_code == 200
    r = client.get("/")
    assert r.status_code == 503 and r.json() == {"detail": "Frontend build is not available."}
    assert str(tmp_path) not in r.text


def test_frontend_dist_env_selects_the_directory(monkeypatch, dist):
    monkeypatch.setenv("FRONTEND_DIST", str(dist))
    assert serve.default_dist_dir() == dist.resolve()


# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------

def test_security_headers_on_static_and_api_responses(local_root):
    for path in ("/", "/assets/x.js", "/api/healthz", "/api/nope"):
        h = local_root.get(path).headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "same-origin"
        assert h["x-frame-options"] == "DENY"
        csp = h["content-security-policy"]
        for part in ("default-src 'self'", "media-src 'self' blob:", "img-src 'self' data: blob:",
                     "connect-src 'self'", "frame-ancestors 'none'"):
            assert part in csp
        assert "unsafe-eval" not in csp and "script-src 'self'" in csp


def test_serve_module_exposes_app():
    assert isinstance(importlib.import_module("serve").app, FastAPI)
