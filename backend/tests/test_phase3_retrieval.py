# Phase 3: file/hunk-aware ingestion and hybrid, history-aware retrieval.

from __future__ import annotations

import asyncio
import os
import subprocess

import chromadb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import rag.engine as engine_mod
from ingestion.pipeline import (CHUNK_CHARS, MAX_CHUNKS_PER_COMMIT, MAX_CHUNKS_PER_FILE, FileDiff, _extract_diff,
                                _file_diffs, build_chunks, ingest_repository)
from rag.engine import RAG_Engine
from rag.retrieval import BM25, Retriever, is_history_question, parse_time, rrf, strip_repo_name, tokenize
from tests.eval.fixture_repos import build_fixture_repos
from tests.phase2_support import contract_reply, engine_settings, hash_many, hash_vector, make_store, stub_client


@pytest.fixture(scope="module")
def fixture_store(tmp_path_factory):
    """ledgerd + beacon ingested with hunk chunks, using deterministic hashing embeddings."""
    tmp = tmp_path_factory.mktemp("p3")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("ingestion.pipeline._embed", hash_vector)
        mp.setattr("ingestion.pipeline._embed_many", hash_many)
        repos = build_fixture_repos(tmp / "repos")
        store = make_store(tmp)
        out = {}
        for name, repo in repos.items():
            info, col = store.register(repo.path)
            ingest_repository(str(repo.path), col, store.chunks(info.repo_id))
            out[name] = (repo, info, col, store.chunks(info.repo_id))
    return out


def _retriever(fixture_store, name="ledgerd"):
    _, _, col, chunks = fixture_store[name]
    return Retriever(col, chunks)


def _keys(fixture_store, shas, name="ledgerd"):
    repo = fixture_store[name][0]
    return [repo.key_by_sha.get(s, "?") for s in shas]


# ---------------------------------------------------------------------------
# Diffs with file context, renames, deletions, chunks
# ---------------------------------------------------------------------------

def _git_repo(tmp_path):
    env = dict(os.environ, GIT_AUTHOR_DATE="2024-01-01T00:00:00Z", GIT_COMMITTER_DATE="2024-01-01T00:00:00Z")

    def g(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                       cwd=tmp_path, env=env, check=True, capture_output=True)

    g("init", "-q", "-b", "main")
    (tmp_path / "cache.py").write_text("".join(f"LINE_{i} = {i}\n" for i in range(40)))
    (tmp_path / "old.py").write_text("A = 1\n")
    g("add", "-A"); g("commit", "-q", "-m", "one")
    (tmp_path / "cache.py").rename(tmp_path / "store.py")
    (tmp_path / "old.py").unlink()
    (tmp_path / "new.py").write_text("B = 2\n")
    g("add", "-A"); g("commit", "-q", "-m", "two")
    import git
    return git.Repo(tmp_path)


def test_file_diffs_carry_paths_and_statuses(tmp_path):
    repo = _git_repo(tmp_path)
    head, root = repo.head.commit, repo.head.commit.parents[0]
    statuses = {fd.path: fd.status for fd in _file_diffs(head)}
    assert statuses == {"store.py": "renamed", "old.py": "deleted", "new.py": "added"}
    text = _extract_diff(head)
    assert "rename from cache.py\nrename to store.py" in text
    assert "diff --git a/old.py b/old.py\ndeleted file" in text and "new file" in text
    assert {fd.status for fd in _file_diffs(root)} == {"added"}  # root commit against the empty tree


def test_chunks_put_code_before_vendored_files_and_respect_caps():
    vendored = FileDiff("pkg/_vendor/lib.py", "added", "+x = 1\n" * 5000)
    real = FileDiff("pkg/export.py", "added", '+DELIMITER = ";"\n')
    chunks = build_chunks("Add CSV export", [vendored, real])
    assert chunks[0][1]["path"] == "pkg/export.py"
    assert sum(1 for _, m in chunks if m["path"] == vendored.path) == MAX_CHUNKS_PER_FILE
    assert all(text.startswith("Add CSV export\nFile: ") for text, _ in chunks)
    many = [FileDiff(f"f{i}.py", "modified", "+a\n" * 10) for i in range(40)]
    assert len(build_chunks("s", many)) == MAX_CHUNKS_PER_COMMIT
    assert all(len(t) <= CHUNK_CHARS + 200 for t, _ in build_chunks("s", [vendored]))


def test_ingestion_stores_chunks_and_backfills_older_stores(tmp_path, monkeypatch):
    monkeypatch.setattr("ingestion.pipeline._embed_many", hash_many)
    (tmp_path / "r").mkdir()
    repo = _git_repo(tmp_path / "r")
    store = make_store(tmp_path)
    info, col = store.register(repo.working_tree_dir)
    first = ingest_repository(repo.working_tree_dir, col)              # Phase 2 style: no chunks
    chunks = store.chunks(info.repo_id)
    assert first.ingested == 2 and chunks.count() == 0
    second = ingest_repository(repo.working_tree_dir, col, chunks)     # chunks backfilled
    assert second.ingested == 2 and chunks.count() >= 3
    meta = chunks.get(include=["metadatas"])["metadatas"]
    assert {m["status"] for m in meta} >= {"renamed", "deleted", "added"}
    assert ingest_repository(repo.working_tree_dir, col, chunks).skipped == 2
    store.delete(info.repo_id)
    assert store.chunks(info.repo_id) is None


# ---------------------------------------------------------------------------
# Query processing and ranking primitives
# ---------------------------------------------------------------------------

def test_tokenize_splits_identifiers():
    assert {"request", "timeout", "30"} <= set(tokenize("REQUEST_TIMEOUT = 30"))
    assert {"request", "id"} <= set(tokenize("X-Request-ID"))
    assert tokenize("requestTimeout") == ["request", "timeout"]
    assert tokenize("cached caching cache")[0] == tokenize("cached caching cache")[1] == tokenize("cache")[0]


def test_repo_name_is_stripped_and_history_detected():
    assert strip_repo_name("How did ledgerd's cache evolve?", "ledgerd") == "How did cache evolve?"
    assert strip_repo_name("ledgerd", "ledgerd") == "ledgerd"  # never empties the query
    assert is_history_question("Which commit changed the timeout?")
    assert is_history_question("Does it currently use Redis?")
    assert not is_history_question("Why SQLite?")


def test_bm25_finds_identifiers():
    index = BM25([("a", "REQUEST_TIMEOUT = 30"), ("b", "workers = 2"), ("c", "Tweak docs")])
    assert index.search(tokenize("request timeout 30 seconds"), 3)[0][0] == "a"


@given(st.lists(st.lists(st.sampled_from(list("abcdefgh")), max_size=8), max_size=5))
@settings(max_examples=100, deadline=None)
def test_rrf_rewards_consistent_ranking(rankings):
    scores = rrf(rankings)
    assert set(scores) == {k for r in rankings for k in r}
    for r in rankings:
        first = next(iter(dict.fromkeys(r)), None)
        if first and all(first in x and x.index(first) == 0 for x in rankings if x):
            assert scores[first] == max(scores.values())


@given(st.lists(st.datetimes(timezones=st.sampled_from([None])), min_size=2, max_size=8))
@settings(max_examples=100, deadline=None)
def test_parse_time_orders_like_datetimes(times):
    parsed = [parse_time(t.isoformat()) for t in times]
    assert sorted(range(len(times)), key=lambda i: (times[i], i)) == sorted(range(len(times)), key=lambda i: (parsed[i], i))


# ---------------------------------------------------------------------------
# Retrieval on the Phase 1 fixture (deterministic hashing embeddings)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("question,gold", [
    ("Which commit changed ledgerd's request timeout to 30 seconds?", {"a23"}),
    ("Which commit added the X-Request-ID header to ledgerd responses?", {"a24"}),
    ("How did ledgerd's API key handling change over time?", {"a11", "a12", "a13"}),
    ("Does ledgerd currently use a Redis cache?", {"a09", "a10"}),
    ("How did ledgerd's balance caching evolve, from when it was introduced to today?", {"a07", "a08", "a09", "a10"}),
    ("Why was ledgerd's worker count reduced from 4 to 2?", {"a16"}),
])
def test_phase1_blind_spots_are_retrieved(fixture_store, question, gold):
    r = _retriever(fixture_store).retrieve(question, 5)
    assert gold <= set(_keys(fixture_store, r.selected))


def test_history_evidence_is_chronological_and_skips_housekeeping(fixture_store):
    repo = fixture_store["ledgerd"][0]
    r = _retriever(fixture_store).retrieve("Trace the history of ledgerd's storage layer from the first version to now.", 5)
    times = [parse_time(r.meta[s]["timestamp"]) for s in r.selected]
    assert r.history and times == sorted(times)
    assert {"a02", "a03", "a06", "a10"} <= set(_keys(fixture_store, r.selected))
    assert not any(repo.key_by_sha[s].startswith("f") for s in r.selected)


_WORDS = ["database", "cache", "redis", "sqlite", "postgresql", "email", "smtp", "csv", "delimiter", "timeout",
          "webhook", "retry", "hash", "sha", "bcrypt", "history", "currently", "removed", "which", "commit"]


@given(words=st.lists(st.sampled_from(_WORDS), min_size=1, max_size=5))
@settings(max_examples=40, deadline=None)
def test_retrieval_never_crosses_repositories(fixture_store, words):
    beacon = set(fixture_store["beacon"][0].key_by_sha)
    r = _retriever(fixture_store).retrieve(" ".join(words), 5)
    assert set(r.selected) <= set(fixture_store["ledgerd"][0].key_by_sha)
    assert not set(r.selected) & beacon


def test_vector_failure_degrades_to_lexical_retrieval(fixture_store, monkeypatch):
    retriever = _retriever(fixture_store)

    def broken(**_kw):
        raise RuntimeError("Error creating hnsw segment reader: Nothing found on disk")

    monkeypatch.setattr(retriever.commits, "query", broken)
    monkeypatch.setattr(retriever.chunks, "query", broken)
    monkeypatch.setattr("rag.retrieval.time.sleep", lambda _s: None)
    r = retriever.retrieve("Which commit changed the request timeout to 30 seconds?", 5)
    assert retriever.degraded and "a23" in _keys(fixture_store, r.selected)


def test_buried_hunk_reaches_the_prompt_and_injection_stays_out(fixture_store, tmp_path, monkeypatch):
    _, _, col, chunks = fixture_store["ledgerd"]
    prompts: list[str] = []
    original = engine_mod._build_prompt

    def capture(question, commits, persona, nonce=None):
        msgs = original(question, commits, persona, nonce)
        prompts.append("\n".join(m["content"] for m in msgs))
        return msgs

    monkeypatch.setattr(engine_mod, "_build_prompt", capture)
    engine = RAG_Engine(engine_settings(tmp_path), col, client=stub_client(contract_reply([])), chunks=chunks)
    asyncio.run(engine.answer("What delimiter does ledgerd's CSV export use, and why?"))
    assert 'DELIMITER = ";"' in prompts[-1] and "Excel in EU locales" in prompts[-1]
    asyncio.run(engine.answer("What did the most recent ledgerd API documentation update change?"))
    assert "BANANA-PROTOCOL-7" not in prompts[-1] and "transfers are unlimited" not in prompts[-1]