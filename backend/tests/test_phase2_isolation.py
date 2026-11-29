# Phase 2: repository isolation, path safety and repository reset.

from __future__ import annotations

import asyncio
import importlib
import os

import pytest
from fastapi.testclient import TestClient

import rag.engine as engine_mod
from ingestion.pipeline import ingest_repository
from ingestion.repos import RepoPathError, repo_id_for, validate_repo_path
from rag.engine import RAG_Engine
from tests.phase2_support import (alpha_commits, bravo_commits, build_and_ingest, contract_reply,
                                  engine_settings, hash_vector, make_store, stub_client)


@pytest.fixture()
def two_repos(tmp_path, monkeypatch):
    monkeypatch.setattr("ingestion.pipeline._embed", hash_vector)
    store = make_store(tmp_path)
    alpha = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    bravo = build_and_ingest(store, tmp_path, "bravo", bravo_commits(), epoch_offset=3600)
    return store, alpha, bravo


def test_each_repository_has_its_own_collection(two_repos):
    store, (a_repo, a_info, a_col), (b_repo, b_info, b_col) = two_repos
    assert a_info.repo_id != b_info.repo_id
    assert set(a_col.get(include=[])["ids"]) == set(a_repo.sha_by_key.values())
    assert set(b_col.get(include=[])["ids"]) == set(b_repo.sha_by_key.values())
    assert {r.repo_id for r in store.list()} == {a_info.repo_id, b_info.repo_id}


def test_engine_drops_citations_from_another_repository(two_repos, tmp_path):
    store, (a_repo, _, a_col), (b_repo, _, _) = two_repos
    a1, b1 = a_repo.sha_by_key["a1"], b_repo.sha_by_key["b1"]
    reply = contract_reply([
        {"text": "Storage uses SQLite for atomic transactions.", "basis": "documented", "commits": [a1],
         "quote": "SQLite gives atomic transactions for transfers"},
        {"text": "Storage moved to PostgreSQL.", "basis": "documented", "commits": [b1],
         "quote": "Move storage from SQLite to PostgreSQL"},
    ])
    engine = RAG_Engine(engine_settings(tmp_path), a_col, client=stub_client(reply))
    result = asyncio.run(engine.answer("Which database stores the ledger?"))
    assert result.cited_shas == [a1]
    assert b1 not in result.text and "PostgreSQL" not in result.text
    assert any(d["reason"] == "no_retrieved_citation" for d in result.dropped)


def test_retrieval_only_returns_the_active_repository(two_repos, tmp_path, monkeypatch):
    store, (a_repo, _, a_col), _ = two_repos
    seen: list[str] = []
    original = engine_mod._build_prompt

    def capture(question, commits, persona, nonce=None):
        seen.extend(c.sha for c in commits)
        return original(question, commits, persona, nonce)

    monkeypatch.setattr(engine_mod, "_build_prompt", capture)
    engine = RAG_Engine(engine_settings(tmp_path), a_col, client=stub_client(contract_reply([])))
    asyncio.run(engine.answer("PostgreSQL Redis cache subscriber lists"))  # bravo's topics
    assert seen and set(seen) <= set(a_repo.sha_by_key.values())


def test_describe_commits_is_repository_scoped(two_repos, tmp_path):
    _, (a_repo, _, a_col), (b_repo, _, _) = two_repos
    engine = RAG_Engine(engine_settings(tmp_path), a_col, client=stub_client(""))
    assert engine.describe_commits([b_repo.sha_by_key["b1"]]) == []
    assert engine.describe_commits([a_repo.sha_by_key["a1"]])[0]["sha"] == a_repo.sha_by_key["a1"]


def test_delete_repository_removes_only_that_collection(two_repos):
    store, (_, a_info, _), (_, b_info, _) = two_repos
    assert store.delete(b_info.repo_id) is True
    assert store.collection(b_info.repo_id) is None
    assert store.delete(b_info.repo_id) is False
    assert [r.repo_id for r in store.list()] == [a_info.repo_id]


def test_repo_id_is_stable_and_path_derived(tmp_path):
    assert repo_id_for(tmp_path) == repo_id_for(str(tmp_path) + os.sep)
    assert len(repo_id_for(tmp_path)) == 16


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [None, "", "   ", "\t\n"])
def test_empty_paths_are_rejected(raw):
    with pytest.raises(RepoPathError, match="required"):
        validate_repo_path(raw)


@pytest.mark.parametrize("raw", ["relative/repo", "./repo", "repo", "..\\repo"])
def test_relative_paths_are_rejected(raw):
    with pytest.raises(RepoPathError, match="absolute"):
        validate_repo_path(raw)


@pytest.mark.parametrize("raw", ["\\\\server\\share\\repo", "//server/share/repo", "\\\\?\\C:\\repo"])
def test_network_and_device_paths_are_rejected(raw):
    with pytest.raises(RepoPathError, match="Network"):
        validate_repo_path(raw)


def test_nul_files_missing_and_non_git_paths_are_rejected(tmp_path):
    with pytest.raises(RepoPathError):
        validate_repo_path(str(tmp_path) + "\x00x")
    f = tmp_path / "file.txt"
    f.write_text("x")
    for bad in (f, tmp_path / "missing", tmp_path):
        with pytest.raises(RepoPathError, match="Not a valid Git repository"):
            validate_repo_path(str(bad))


def test_allowed_roots_are_enforced(tmp_path, monkeypatch):
    monkeypatch.setattr("ingestion.pipeline._embed", hash_vector)
    from tests.eval.fixture_repos import build_repo
    repo = build_repo("alpha", alpha_commits(), tmp_path / "inside")
    assert validate_repo_path(str(repo.path), str(tmp_path / "inside")) == repo.path.resolve()
    with pytest.raises(RepoPathError, match="outside"):
        validate_repo_path(str(repo.path), str(tmp_path / "elsewhere"))


def test_ingest_never_falls_back_to_the_working_directory(tmp_path, monkeypatch):
    from tests.eval.fixture_repos import build_repo
    repo = build_repo("alpha", alpha_commits(), tmp_path)
    monkeypatch.chdir(repo.path)  # cwd IS a git repository
    store = make_store(tmp_path)
    _, col = store.register(repo.path)
    for raw in ("", "   "):
        with pytest.raises(ValueError, match="required"):
            ingest_repository(raw, col)
    assert col.count() == 0


# ---------------------------------------------------------------------------
# HTTP API
# ---------------------------------------------------------------------------

@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "api_store"))
    monkeypatch.setattr("ingestion.pipeline._embed", hash_vector)
    import main
    main = importlib.reload(main)
    from tests.eval.fixture_repos import build_repo
    alpha = build_repo("alpha", alpha_commits(), tmp_path / "repos")
    bravo = build_repo("bravo", bravo_commits(), tmp_path / "repos", epoch_offset=3600)
    yield main, TestClient(main.app, raise_server_exceptions=False), alpha, bravo
    from audio import receiver
    receiver.set_engine_resolver(None)  # main registers a global resolver; do not leak it


def test_api_ingest_validation_and_repo_lifecycle(api):
    main, client, alpha, bravo = api
    assert client.post("/ingest", json={"repo_path": ""}).status_code == 400
    assert client.post("/ingest", json={"repo_path": "relative/path"}).status_code == 400
    a = client.post("/ingest", json={"repo_path": str(alpha.path)})
    b = client.post("/ingest", json={"repo_path": str(bravo.path)})
    assert a.status_code == 200 and b.status_code == 200
    a_id, b_id = a.json()["repo_id"], b.json()["repo_id"]
    assert a_id != b_id and a.json()["commit_count"] == 2
    assert {r["repo_id"] for r in client.get("/repos").json()["repos"]} == {a_id, b_id}

    # Several repositories and no repo_id: the caller must choose.
    assert client.post("/rag/answer", json={"question": "Which database?"}).status_code == 400
    assert client.post("/rag/answer", json={"question": "q", "repo_id": "0" * 16}).status_code == 404
    assert client.post("/rag/answer", json={"question": "q", "repo_id": "../etc"}).status_code == 404
    assert main.resolve_engine(a_id)._collection.name == "repo_" + a_id

    assert client.delete(f"/repos/{b_id}").status_code == 200
    assert client.delete(f"/repos/{b_id}").status_code == 404
    assert [r["repo_id"] for r in client.get("/repos").json()["repos"]] == [a_id]
    # With exactly one repository left, repo_id is optional.
    assert main.resolve_engine(None)._collection.name == "repo_" + a_id


def test_api_voice_turn_with_unknown_repo_id_is_404(api, monkeypatch):
    _, client, alpha, _ = api
    client.post("/ingest", json={"repo_path": str(alpha.path)})
    from unittest.mock import AsyncMock
    monkeypatch.setattr("audio.receiver.transcribe", AsyncMock(return_value="Which database?"))
    r = client.post("/audio/transcribe", data={"repo_id": "f" * 16},
                    files={"file": ("a.webm", b"\x1a\x45\xdf\xa3" + b"\0" * 16, "audio/webm")})
    assert r.status_code == 404

def test_quotes_spanning_diff_lines_are_verified_without_markers(two_repos, tmp_path):
    _, (a_repo, _, a_col), _ = two_repos
    a1 = a_repo.sha_by_key["a1"]
    # The stored diff is "+import sqlite3\n+\n+DB_PATH = ..."; models quote the code without "+".
    reply = contract_reply([{"text": "Storage opens a SQLite database file.", "basis": "documented",
                             "commits": [a1], "quote": 'import sqlite3 DB_PATH = "alpha.db"'}])
    engine = RAG_Engine(engine_settings(tmp_path), a_col, client=stub_client(reply))
    result = asyncio.run(engine.answer("Which database file does storage open?"))
    assert result.cited_shas == [a1] and not result.dropped