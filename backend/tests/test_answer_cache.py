# Phase 11 (task 71): verified-answer cache. Stub clients only; no network calls.
# Validates: Requirements 63.1-63.10

from __future__ import annotations

import asyncio
import logging
import threading
import types

import pytest

from rag.answer_cache import (AnswerCache, contract_version, is_cacheable, normalize_question, shared_cache,
                              shas_hash)
from rag.contract import REFUSAL_TEXT
from rag.engine import RAG_Engine, RAGResponse
from rag.provider_health import ProviderHealth
from tests.phase2_support import (alpha_commits, bravo_commits, build_and_ingest, contract_reply, engine_settings,
                                  make_store, patch_embeddings, stub_client)

QUESTION = "Which database stores the ledger? zebra-marmalade-77"


def good(sha: str) -> str:
    return contract_reply([{"text": "Storage uses SQLite for atomic transactions.", "basis": "documented",
                            "commits": [sha], "quote": "SQLite gives atomic transactions for transfers"}])


def bad(sha: str) -> str:
    return contract_reply([{"text": "Storage uses Oracle.", "basis": "documented", "commits": [sha],
                            "quote": "Oracle gives magical transactions for everything"}])


def resp(**kw) -> RAGResponse:
    base = dict(text="t", cited_shas=["a" * 40], status="answered",
                claims=[{"text": "c", "basis": "documented", "commits": ["a" * 40], "quote": "q"}])
    base.update(kw)
    return RAGResponse(**base)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    store = make_store(tmp_path)
    a, _, col_a = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    b, _, col_b = build_and_ingest(store, tmp_path, "bravo", bravo_commits())
    return a.sha_by_key["a1"], col_a, col_b


def engine_with(tmp_path, col, stub, cache):
    return RAG_Engine(engine_settings(tmp_path), col, client=stub, health=ProviderHealth(), answer_cache=cache)


def ask(engine, q=QUESTION):
    return asyncio.run(engine.answer(q))


def calls(stub) -> int:
    return stub.chat.completions.create.call_count


# ----- key components -----

def test_question_normalisation():
    assert normalize_question("  What   DB?? ") == normalize_question("what db")
    assert normalize_question("a b") != normalize_question("a c")


def test_key_changes_with_each_component():
    c = AnswerCache()
    base = c.key("r1", 5, "q", ["s1", "s2"])
    assert c.key("r1", 5, "Q ?", ["s2", "s1", "s1"]) == base           # normalised question, sorted SHAs
    assert len({base, c.key("r2", 5, "q", ["s1", "s2"]), c.key("r1", 6, "q", ["s1", "s2"]),
                c.key("r1", 5, "other", ["s1", "s2"]), c.key("r1", 5, "q", ["s1"]),
                c.key("r1", 5, "q", ["s1", "s2"], contract="x")}) == 6
    c.invalidate_repo("r1")
    assert c.key("r1", 5, "q", ["s1", "s2"]) != base                   # revision counter
    assert shas_hash(["b", "a"]) == shas_hash(["a", "b"]) and len(contract_version()) == 16


# ----- cacheability -----

def test_only_verified_answers_are_cacheable():
    assert is_cacheable(resp()) and is_cacheable(resp(status="partial"))
    assert not is_cacheable(resp(status="unknown")) and not is_cacheable(resp(status="not_ingested"))
    assert not is_cacheable(resp(fallback=True)) and not is_cacheable(resp(claims=[]))
    assert not is_cacheable(resp(claims=[{"text": "c", "basis": "unverified", "commits": [], "quote": None}]))
    c = AnswerCache()
    assert not c.put("k", "r", resp(status="unknown")) and len(c) == 0


def test_hit_returns_independent_copy_without_turn_or_repo():
    c = AnswerCache()
    stored = resp(turn_id="deadbeefdeadbeef", repo_id="r")
    assert c.put("k", "r", stored)
    first = c.get("k")
    assert first.turn_id == "" and first.repo_id == ""
    first.claims.clear()
    assert c.get("k").claims and stored.turn_id == "deadbeefdeadbeef"


# ----- bounds -----

def test_ttl_expiry():
    now = [0.0]
    c = AnswerCache(ttl_s=10, clock=lambda: now[0])
    c.put("k", "r", resp())
    now[0] = 9.9
    assert c.get("k") is not None
    now[0] = 10.1
    assert c.get("k") is None and len(c) == 0


def test_lru_eviction_order():
    c = AnswerCache(max_entries=2)
    c.put("a", "r", resp())
    c.put("b", "r", resp())
    c.get("a")                      # a is now most recent
    c.put("c", "r", resp())         # evicts b
    assert c.get("b") is None and c.get("a") is not None and c.get("c") is not None and len(c) == 2


def test_thread_safety():
    c = AnswerCache(max_entries=50)
    errors: list[Exception] = []

    def work(n):
        try:
            for i in range(300):
                k = f"k{(n * 7 + i) % 80}"
                c.put(k, f"r{n % 3}", resp())
                c.get(k)
                if i % 100 == 0:
                    c.invalidate_repo(f"r{n % 3}")
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(c) <= 50


# ----- engine integration -----

def test_default_is_off_and_every_question_calls_the_provider(world, tmp_path):
    sha, col, _ = world
    stub = stub_client(good(sha))
    engine = RAG_Engine(engine_settings(tmp_path), col, client=stub, health=ProviderHealth())
    assert engine._cache is None
    ask(engine), ask(engine)
    assert calls(stub) == 2


def test_hit_skips_provider_logs_and_keeps_answer(world, tmp_path, caplog):
    sha, col, _ = world
    stub, cache = stub_client(good(sha)), AnswerCache()
    engine = engine_with(tmp_path, col, stub, cache)
    first = ask(engine)
    with caplog.at_level(logging.INFO, logger="rag.engine"):
        second = ask(engine, QUESTION.upper())
    assert calls(stub) == 1 and cache.hits == 1
    assert second.claims == first.claims and second.cited_shas == [sha]
    assert any("llm_cache hit" in r.getMessage() and getattr(r, "cache_hit", None) is True for r in caplog.records)
    assert not any("llm_call" in r.getMessage() for r in caplog.records)   # not logged as a provider success
    assert "cache_hit" not in RAGResponse.__dataclass_fields__             # no new public field


def test_no_cross_repo_hit(world, tmp_path):
    sha, col_a, col_b = world
    cache = AnswerCache()
    stub = stub_client(good(sha))
    ask(engine_with(tmp_path, col_a, stub, cache))
    other = stub_client(contract_reply([]))
    ask(engine_with(tmp_path, col_b, other, cache))
    assert calls(other) == 1 and cache.hits == 0


def test_invalidated_by_reingest_and_delete(world, tmp_path):
    sha, col, _ = world
    stub, cache = stub_client(good(sha)), AnswerCache()
    engine = engine_with(tmp_path, col, stub, cache)
    ask(engine)
    assert cache.invalidate_repo(engine.repo_id) == 1     # what /ingest and DELETE /repos/{id} call
    ask(engine)
    assert calls(stub) == 2 and cache.hits == 0


def test_main_routes_invalidate_cache(monkeypatch):
    import main
    seen = []
    monkeypatch.setattr(main.store, "delete", lambda rid: True)
    monkeypatch.setattr(main, "shared_cache", lambda s=None: types.SimpleNamespace(
        invalidate_repo=lambda rid: seen.append(rid)))
    assert main.delete_repo("0123456789abcdef") == {"deleted": "0123456789abcdef"}
    assert seen == ["0123456789abcdef"]


def test_failures_and_unverified_are_never_stored(world, tmp_path):
    sha, col, _ = world
    cache = AnswerCache()
    ask(engine_with(tmp_path, col, stub_client(bad(sha)), cache))                    # all claims dropped: refusal
    ask(engine_with(tmp_path, col, stub_client("not json at all"), cache))           # unusable output
    assert len(cache) == 0
    refusal = ask(engine_with(tmp_path, col, stub_client(bad(sha)), cache))
    assert refusal.text == REFUSAL_TEXT and len(cache) == 0


def test_provider_error_is_not_stored(world, tmp_path):
    from errors import ServiceError
    import httpx
    import openai
    sha, col, _ = world
    cache = AnswerCache()
    err = openai.RateLimitError("x", response=httpx.Response(429, request=httpx.Request("POST", "https://x.test")),
                                body=None)
    with pytest.raises(ServiceError):
        ask(engine_with(tmp_path, col, stub_client(side_effect=err), cache))
    assert len(cache) == 0


def test_setting_enables_shared_cache(tmp_path):
    from config import Settings
    assert Settings(groq_api_key="k", _env_file=None).answer_cache_enabled is False
    on = Settings(groq_api_key="k", LLM_ANSWER_CACHE="true", _env_file=None)
    assert on.answer_cache_enabled is True and on.answer_cache_max_entries == 200 and on.answer_cache_ttl_s == 1800.0
    assert shared_cache(on) is shared_cache()
