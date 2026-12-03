# Phase 17 task 100: DEMO_MODE configuration, fail-closed validation and request guards.
# No network, no live provider calls. The Demo_Store is a tiny per-test Chroma store with hashing embeddings.

from __future__ import annotations

import importlib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import chromadb
import pytest
from fastapi.testclient import TestClient

import audio.receiver as receiver
import tts.router as tts_router
from demo import auth as demo_auth, config as demo
from ingestion.repos import RepoStore
from rag.engine import RAGResponse
from rag.turns import TurnStore
from tests.phase2_support import (HashEF, alpha_commits, bravo_commits, build_and_ingest, make_store,
                                  patch_embeddings)

FOREIGN_ID = "0123456789abcdef"
WEBM = receiver.WEBM_MAGIC + b"\x00" * 16
AUTH_ENV = {"DEMO_PASSWORD": "correct-horse-battery", "DEMO_SESSION_SECRET": "s" * 40,
            "DEMO_PUBLIC_ORIGIN": "https://gitkin.example.test"}


def _write_manifest(store_dir: Path, info, store: RepoStore, **override) -> dict:
    fields = dict(repo_url="https://example.invalid/alpha.git", sha="a" * 40, license="MIT",
                  commit_count=store.collection(info.repo_id).count(),
                  chunk_count=store.chunks(info.repo_id).count(), repo_id=info.repo_id,
                  embedding_model="test-hash")
    fields.update(override)
    return demo.write_manifest(store_dir / demo.MANIFEST_NAME, **fields)


@pytest.fixture()
def demo_store(tmp_path, monkeypatch):
    """A Demo_Store holding alpha (the Demo_Repo) and bravo (must stay unreachable) plus its manifest."""
    patch_embeddings(monkeypatch)
    store_dir = tmp_path / "demo_store"
    store_dir.mkdir()
    store = RepoStore(chromadb.PersistentClient(path=str(store_dir)), HashEF())
    _, alpha, _ = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    _, bravo, _ = build_and_ingest(store, tmp_path, "bravo", bravo_commits(), epoch_offset=3600)
    _write_manifest(store_dir, alpha, store)
    return type("DemoStore", (), {"dir": store_dir, "store": store, "alpha": alpha, "bravo": bravo})


def _load_main(monkeypatch, tmp_path, *, demo_env: dict | None):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "local_store"))
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.delenv("DEMO_STORE_DIR", raising=False)
    monkeypatch.delenv("DEMO_MANIFEST_PATH", raising=False)
    for k in ("DEMO_PASSWORD", "DEMO_SESSION_SECRET", "DEMO_PUBLIC_ORIGIN", "DEMO_SESSION_TTL_S", "DEMO_COOKIE_INSECURE"):
        monkeypatch.delenv(k, raising=False)
    for k, v in (demo_env or {}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr("ingestion.pipeline.get_embedding_function", lambda: HashEF())
    import main
    return importlib.reload(main)


def _client(main, authed: bool = False):
    main.turns = TurnStore()
    receiver.set_turn_store(main.turns)
    headers = {}
    if authed:  # task 101: demo routes need a session cookie; state-changing calls need the public Origin
        headers = {"Cookie": f"gitkin_demo={demo_auth.issue_token(AUTH_ENV['DEMO_SESSION_SECRET'].encode(), 3600)}",
                   "Origin": AUTH_ENV["DEMO_PUBLIC_ORIGIN"]}
    return TestClient(main.app, raise_server_exceptions=False, headers=headers)


@pytest.fixture(autouse=True)
def _reset_receiver():
    yield
    receiver.set_engine_resolver(None)
    receiver.set_turn_store(None)
    receiver.set_tts_service(None)  # type: ignore[arg-type]
    tts_router.set_tts_service(None)  # type: ignore[arg-type]


@pytest.fixture()
def demo_api(demo_store, tmp_path, monkeypatch):
    main = _load_main(monkeypatch, tmp_path, demo_env={"DEMO_MODE": "1", "DEMO_STORE_DIR": str(demo_store.dir), **AUTH_ENV})
    client = _client(main, authed=True)
    client.main, client.alpha_id, client.bravo_id = main, demo_store.alpha.repo_id, demo_store.bravo.repo_id
    return client


# ---------------------------------------------------------------------------
# Local mode is unchanged
# ---------------------------------------------------------------------------

def test_local_mode_ingest_list_delete_still_work(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    main = _load_main(monkeypatch, tmp_path, demo_env=None)
    main.store = make_store(tmp_path)
    client = _client(main)
    assert main.DEMO_MODE is False and demo.demo_ready()
    from tests.eval.fixture_repos import build_repo
    repo = build_repo("alpha", alpha_commits(), tmp_path / "repos")
    ingested = client.post("/ingest", json={"repo_path": str(repo.path)})
    assert ingested.status_code == 200
    repo_id = ingested.json()["repo_id"]
    listed = client.get("/repos").json()["repos"]
    assert [r["repo_id"] for r in listed] == [repo_id] and "path" in listed[0]
    assert client.delete(f"/repos/{repo_id}").status_code == 200


def test_demo_mode_false_values_are_off():
    for value in (None, "", "0", "false", "False", "no", "off"):
        assert demo.demo_enabled({} if value is None else {"DEMO_MODE": value}) is False
    for value in ("1", "true", "yes", "on", "garbage"):
        assert demo.demo_enabled({"DEMO_MODE": value}) is True  # unrecognised values fail closed


# ---------------------------------------------------------------------------
# Demo guards
# ---------------------------------------------------------------------------

def test_demo_ingest_and_delete_return_403(demo_api):
    r = demo_api.post("/ingest", json={"repo_path": "C:\\anything"})
    assert r.status_code == 403 and "demo" in r.json()["detail"].lower()
    r = demo_api.delete(f"/repos/{demo_api.alpha_id}")
    assert r.status_code == 403
    # The Demo_Repo is still there.
    assert [x["repo_id"] for x in demo_api.get("/repos").json()["repos"]] == [demo_api.alpha_id]


def test_demo_opens_only_the_demo_store(demo_api, demo_store):
    assert demo_api.main.DEMO_MODE is True and demo.demo_ready()
    assert demo.allowed_repo_id() == demo_store.alpha.repo_id


def test_demo_lists_only_the_demo_repo_without_path(demo_api):
    body = demo_api.get("/repos").json()
    assert [r["repo_id"] for r in body["repos"]] == [demo_api.alpha_id]
    assert "path" not in body["repos"][0]
    assert "demo_store" not in demo_api.get("/repos").text


def test_demo_disallowed_repo_id_returns_404(demo_api):
    for other in (demo_api.bravo_id, FOREIGN_ID, "not-a-repo-id"):
        assert demo_api.post("/rag/answer", json={"question": "why?", "repo_id": other}).status_code == 404
        assert demo_api.get(f"/repos/{other}/commits/{'a' * 40}").status_code == 404
    assert demo_api.get("/turns/0123456789abcdef").status_code == 404


def test_demo_transcribe_checks_repo_before_answering(demo_api, monkeypatch):
    monkeypatch.setattr(receiver, "transcribe", AsyncMock(return_value="why sqlite?"))
    r = demo_api.post("/audio/transcribe", data={"repo_id": demo_api.bravo_id},
                      files={"file": ("a.webm", WEBM, "audio/webm")})
    assert r.status_code == 404


def test_demo_commit_lookup_works_for_the_demo_repo_only(demo_api, demo_store):
    sha = demo_store.store.collection(demo_api.alpha_id).get()["ids"][0]
    ok = demo_api.get(f"/repos/{demo_api.alpha_id}/commits/{sha}")
    assert ok.status_code == 200
    assert demo_api.get(f"/repos/{demo_api.bravo_id}/commits/{sha}").status_code == 404


def test_demo_omitted_repo_id_resolves_to_the_demo_repo(demo_api, monkeypatch):
    seen: list[str] = []
    engine = MagicMock()
    engine.repo_id = demo_api.alpha_id
    engine.answer = AsyncMock(return_value=RAGResponse(text="ok", status="answered"))

    def fake_engine_for(repo_id):
        seen.append(repo_id)
        return engine

    monkeypatch.setattr(demo_api.main, "engine_for", fake_engine_for)
    r = demo_api.post("/rag/answer", json={"question": "why?"})
    assert r.status_code == 200 and seen == [demo_api.alpha_id]
    assert r.json()["repo_id"] == demo_api.alpha_id


def test_demo_turn_of_another_repo_is_404(demo_api):
    other = demo_api.main.turns.put({"turn_id": "x", "repo_id": FOREIGN_ID, "claims": []})
    token = demo_api.headers["Cookie"].split("=", 1)[1]        # task 102: turns belong to the asking session
    sid = demo_auth.verify_token(AUTH_ENV["DEMO_SESSION_SECRET"].encode(), token)
    own = demo_api.main.turns.put({"turn_id": "y", "repo_id": demo_api.alpha_id, "claims": [], "session_id": sid})
    assert demo_api.get(f"/turns/{other}").status_code == 404
    assert demo_api.get(f"/turns/{own}").status_code == 200


# ---------------------------------------------------------------------------
# Fail-closed validation
# ---------------------------------------------------------------------------

def _env(store_dir: Path, **extra) -> dict:
    return {"DEMO_MODE": "1", "DEMO_STORE_DIR": str(store_dir), **AUTH_ENV, **extra}


def test_validate_ready_for_a_consistent_store(demo_store):
    assert demo.validate_demo(demo_store.store, _env(demo_store.dir)).ready is True


def test_validate_fails_when_setting_or_store_dir_missing(demo_store, tmp_path):
    assert demo.validate_demo(demo_store.store, {"DEMO_MODE": "1"}).ready is False
    status = demo.validate_demo(demo_store.store, _env(tmp_path / "nope"))
    assert status.ready is False and "missing" in status.reason


def test_validate_fails_for_missing_or_bad_manifest(demo_store):
    manifest = demo_store.dir / demo.MANIFEST_NAME
    manifest.write_text("{not json", encoding="utf-8")
    assert demo.validate_demo(demo_store.store, _env(demo_store.dir)).ready is False
    manifest.write_text('{"repo_id": "0123456789abcdef"}', encoding="utf-8")
    assert demo.validate_demo(demo_store.store, _env(demo_store.dir)).ready is False
    manifest.unlink()
    assert demo.validate_demo(demo_store.store, _env(demo_store.dir)).ready is False


def test_validate_fails_on_count_mismatch_and_missing_collection(demo_store):
    count = demo_store.store.collection(demo_store.alpha.repo_id).count()
    _write_manifest(demo_store.dir, demo_store.alpha, demo_store.store, commit_count=count + 1)
    status = demo.validate_demo(demo_store.store, _env(demo_store.dir))
    assert status.ready is False and "count" in status.reason
    _write_manifest(demo_store.dir, demo_store.alpha, demo_store.store, repo_id=FOREIGN_ID)
    status = demo.validate_demo(demo_store.store, _env(demo_store.dir))
    assert status.ready is False and "collection" in status.reason


def test_validate_refuses_chroma_data_locations(demo_store, tmp_path):
    local = demo.CHROMA_DATA_DIR
    assert demo.validate_demo_config(_env(local))[0].ready is False
    assert demo.validate_demo_config(_env(local / "sub"))[0].ready is False
    same_as_env = demo.validate_demo_config(_env(demo_store.dir, CHROMA_PERSIST_DIR=str(demo_store.dir)))[0]
    assert same_as_env.ready is False


# ---------------------------------------------------------------------------
# Not-ready state
# ---------------------------------------------------------------------------

def test_not_ready_returns_503_and_never_opens_a_store(tmp_path, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a Chroma client must not be opened when the demo is not ready")

    monkeypatch.setattr(chromadb, "PersistentClient", forbidden)
    main = _load_main(monkeypatch, tmp_path, demo_env={"DEMO_MODE": "1", "DEMO_STORE_DIR": str(tmp_path / "absent"), **AUTH_ENV})
    client = _client(main)
    assert demo.demo_ready() is False and main.store is None
    checks = [client.get("/repos"), client.post("/ingest", json={"repo_path": "x"}),
              client.delete(f"/repos/{FOREIGN_ID}"), client.post("/rag/answer", json={"question": "q"}),
              client.get("/turns/0123456789abcdef"), client.get("/tts/stream", params={"text": "hi"}),
              client.post("/audio/stt", files={"file": ("a.webm", WEBM, "audio/webm")}),
              client.get(f"/repos/{FOREIGN_ID}/commits/{'a' * 40}")]
    for r in checks:
        assert r.status_code == 503 and r.json()["detail"] == "Demo is not ready"
        assert str(tmp_path) not in r.text


def test_not_ready_when_store_is_chroma_data(tmp_path, monkeypatch):
    monkeypatch.setattr(chromadb, "PersistentClient", lambda *a, **k: pytest.fail("must not open"))
    main = _load_main(monkeypatch, tmp_path, demo_env={"DEMO_MODE": "1", "DEMO_STORE_DIR": str(demo.CHROMA_DATA_DIR), **AUTH_ENV})
    assert _client(main).get("/repos").status_code == 503
    assert demo.demo_ready() is False


def test_not_ready_on_count_mismatch_at_startup(demo_store, tmp_path, monkeypatch):
    _write_manifest(demo_store.dir, demo_store.alpha, demo_store.store, commit_count=99)
    main = _load_main(monkeypatch, tmp_path, demo_env=_env(demo_store.dir))
    assert _client(main).get("/repos").status_code == 503
    assert demo.demo_ready() is False


def test_demo_settings_are_not_request_parameters(demo_api):
    r = demo_api.get("/repos", params={"DEMO_MODE": "0", "demo_store_dir": "C:\\x"},
                     headers={"X-Demo-Mode": "0"})
    assert r.status_code == 200 and [x["repo_id"] for x in r.json()["repos"]] == [demo_api.alpha_id]
