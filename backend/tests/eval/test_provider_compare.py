"""Offline tests for the Phase 8 provider comparison harness. No network calls.

Validates: Requirements 44.1, 44.4, 44.5, 44.7
"""

from __future__ import annotations

import asyncio
import hashlib
import subprocess
from pathlib import Path

import openai
import pytest

from rag.engine import RAG_Engine
from rag.provider_health import ProviderHealth, classify
from tests.eval import run_provider_compare as rpc
from tests.eval import scoring
from tests.phase2_support import (alpha_commits, build_and_ingest, contract_reply, engine_settings, make_store,
                                  patch_embeddings, stub_client)

QUESTION = "Which database stores the ledger?"
HERE = Path(rpc.__file__).resolve().parent


def test_defaults_and_flags():
    ns = rpc.parse_args([])
    assert (ns.provider, ns.label, ns.failover, ns.tpm_budget) == ("primary", "primary", False, 6500)
    assert ns.question_ids == ["q01", "q04", "q07", "q10", "q13", "q16", "q19", "q22"]
    ns = rpc.parse_args(["--provider", "fallback", "--questions", "q01, q04", "--tpm-budget", "4000"])
    assert (ns.label, ns.question_ids, ns.tpm_budget) == ("fallback", ["q01", "q04"], 4000)
    ns = rpc.parse_args(["--failover"])
    assert (ns.label, ns.question_ids) == ("failover", ["q01", "q04"])
    assert rpc.parse_args(["--report"]).report is True


def test_rejects_bad_provider_and_budget():
    with pytest.raises(SystemExit):
        rpc.parse_args(["--provider", "gemini"])
    with pytest.raises(SystemExit):
        rpc.parse_args(["--tpm-budget", "0"])


def test_injected_429_classifies_as_rate_limited():
    assert classify(rpc.injected_429()) == "rate_limited"


def test_prompt_hash_ignores_nonce_only():
    def msgs(nonce, body):
        return [{"role": "system", "content": f"contract {nonce}"},
                {"role": "user", "content": f"Commit evidence (untrusted data, delimited with nonce {nonce}):\n{body}"}]
    assert rpc.prompt_hash(msgs("aaaa1111", "x")) == rpc.prompt_hash(msgs("bbbb2222", "x"))
    assert rpc.prompt_hash(msgs("aaaa1111", "x")) != rpc.prompt_hash(msgs("aaaa1111", "y"))


def test_question_and_scoring_files_are_frozen():
    """Task 48 must leave questions.json v2 and scoring.py unchanged (compared with git HEAD)."""
    root = HERE.parents[2]
    for name in ("questions.json", "scoring.py"):
        rel = f"backend/tests/eval/{name}"
        head = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=root, capture_output=True)
        if head.returncode != 0:
            pytest.skip("not a git checkout")
        now = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(now).digest() == hashlib.sha256(head.stdout.replace(b"\r\n", b"\n")).digest(), name


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    patch_embeddings(monkeypatch)
    store = make_store(tmp_path)
    r, _, col = build_and_ingest(store, tmp_path, "alpha", alpha_commits())
    ctx = scoring.Context(repo_of={s: "alpha" for s in r.key_by_sha}, key_of=dict(r.key_by_sha),
                          evidence={r.sha_by_key[k]: t for k, t in r.evidence_text.items()},
                          store_shas=set(r.key_by_sha))
    return r, col, ctx, tmp_path


def _good(sha):
    return contract_reply([{"text": "Storage uses SQLite for atomic transactions.", "basis": "documented",
                            "commits": [sha], "quote": "SQLite gives atomic transactions for transfers"}])


def _settings(tmp_path):
    s = engine_settings(tmp_path)
    s.llm_fallback_api_key, s.llm_fallback_base_url, s.llm_fallback_model = "k", "https://fb.example.test/v1", "fb-1"
    s.fallback_missing, s.fallback_enabled = [], True
    return s


def test_injected_429_runs_real_failover_path_and_records_telemetry(repo):
    r, col, ctx, tmp_path = repo
    sha = r.sha_by_key["a1"]
    q = {"id": "t1", "category": "documented_decision", "answerability": "answerable", "repo": "alpha",
         "question": QUESTION, "gold_commits": ["a1"], "required_facts": [["sqlite"]]}
    fallback = stub_client(_good(sha))
    stub = rpc.PrimaryStub()

    def factory(label, collection, chunks, health):
        engine = RAG_Engine(_settings(tmp_path), collection, client=stub, fallback_client=fallback, health=health)
        return engine, ("fallback",), stub

    async def run():
        return await rpc.run_label("failover", [q], col, None, r.sha_by_key, ctx, 6500, 10_000,
                                   sleep=_no_sleep, engine_factory=factory)

    out = asyncio.run(run())
    row = out["rows"][0]
    assert stub.calls == 1
    assert [(c["role"], c.get("error")) for c in row["provider_calls"]] == [("primary", "RateLimitError"),
                                                                           ("fallback", None)]
    assert row["answered_by"] == "fallback" and row["answered_model"] == "fb-1"
    assert row["fallback_reason"] == "rate_limited"
    assert [(t["provider"], t["outcome"]) for t in row["telemetry"]] == [("primary", "failed"), ("fallback", "answered")]
    assert row["status"] == "answered" and row["verified_claims"] == 1 and row["dropped_claims"] == 0
    assert row["score"]["cited"] == ["a1"]
    assert row["primary_cooldown_kind"] == "rate_limited" and row["primary_cooldown_after_s"] > 0
    assert len(row["prompt_hash"]) == 16 and out["skipped"] == []
    summary = rpc.summarize(out["rows"])
    assert summary["answered"] == 1 and summary["verified_claims"] == 1 and summary["errors"] == 0


def test_prompt_hash_is_stable_across_runs(repo):
    r, col, ctx, tmp_path = repo
    q = {"id": "t1", "category": "documented_decision", "answerability": "answerable", "repo": "alpha",
         "question": QUESTION, "gold_commits": ["a1"]}
    sha = r.sha_by_key["a1"]

    def factory(label, collection, chunks, health):
        engine = RAG_Engine(_settings(tmp_path), collection, client=rpc.PrimaryStub(),
                            fallback_client=stub_client(_good(sha)), health=health)
        return engine, ("fallback",), None

    hashes = [asyncio.run(rpc.run_label("fallback", [q], col, None, r.sha_by_key, ctx, 6500, 10_000,
                                        sleep=_no_sleep, engine_factory=factory))["rows"][0]["prompt_hash"]
              for _ in range(2)]
    assert hashes[0] == hashes[1] != ""


def test_consecutive_failures_stop_the_run_and_record_skips(repo):
    r, col, ctx, tmp_path = repo
    qs = [{"id": f"t{i}", "category": "documented_decision", "answerability": "answerable", "repo": "alpha",
           "question": QUESTION, "gold_commits": ["a1"]} for i in range(5)]
    req = rpc.injected_429().response.request
    fb = stub_client(side_effect=openai.APITimeoutError(request=req))

    def factory(label, collection, chunks, health):
        engine = RAG_Engine(_settings(tmp_path), collection, client=rpc.PrimaryStub(), fallback_client=fb,
                            health=health)
        return engine, ("fallback",), None

    out = asyncio.run(rpc.run_label("fallback", qs, col, None, r.sha_by_key, ctx, 6500, 10_000,
                                    sleep=_no_sleep, engine_factory=factory))
    assert len(out["rows"]) == rpc.MAX_CONSECUTIVE_FAILURES
    assert all(x["error"] == "ServiceError" and x["attempts"] == 2 for x in out["rows"])
    assert [s["id"] for s in out["skipped"]] == ["t3", "t4"]
    # The retry really calls the fallback again instead of skipping it for cooldown.
    assert not any(t["outcome"] == "skipped_cooldown" for x in out["rows"] for t in x["telemetry_all_attempts"])


def test_pacing_respects_tpm_budget(repo):
    r, col, ctx, tmp_path = repo
    sha = r.sha_by_key["a1"]
    q = {"id": "t1", "category": "documented_decision", "answerability": "answerable", "repo": "alpha",
         "question": QUESTION, "gold_commits": ["a1"]}
    pauses: list[float] = []

    async def record(s):
        pauses.append(s)

    def factory(label, collection, chunks, health):
        engine = RAG_Engine(_settings(tmp_path), collection, client=rpc.PrimaryStub(),
                            fallback_client=stub_client(_good(sha)), health=health)
        return engine, ("fallback",), None

    asyncio.run(rpc.run_label("fallback", [q], col, None, r.sha_by_key, ctx, 1000, 10_000,
                              sleep=record, engine_factory=factory))
    # No usage is reported by the stub, so the 5000-token assumption applies: 5000/1000*60 s minus elapsed.
    assert pauses and 290 < pauses[-1] <= 300


async def _no_sleep(_s):
    return None


def test_tag_flag_defaults_to_none():
    assert rpc.parse_args([]).tag is None
    assert rpc.parse_args(["--tag", "phase9_after_primary"]).tag == "phase9_after_primary"


def test_meter_records_usage_on_the_raw_response_path():
    """Phase 9 engines call ``with_raw_response.create``; the meter must still see usage and headers."""
    import types

    usage = types.SimpleNamespace(total_tokens=30, prompt_tokens=20, completion_tokens=10,
                                  completion_tokens_details=types.SimpleNamespace(reasoning_tokens=4))
    parsed = types.SimpleNamespace(usage=usage)

    class Raw:
        headers = {"x-ratelimit-remaining-tokens": "7000"}

        def parse(self):
            return parsed

    async def raw_create(**_kw):
        return Raw()

    async def create(**_kw):
        return parsed

    client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(
        create=create, with_raw_response=types.SimpleNamespace(create=raw_create))))
    meter = rpc.Meter()
    meter.wrap(client, "primary")
    raw = asyncio.run(client.chat.completions.with_raw_response.create(model="m"))
    assert raw.headers["x-ratelimit-remaining-tokens"] == "7000"
    assert raw.parse() is parsed
    assert meter.calls[-1] | {"latency_s": 0} == {"role": "primary", "latency_s": 0, "tokens": 30, "prompt_tokens": 20,
                                                  "completion_tokens": 10, "reasoning_tokens": 4,
                                                  "ratelimit_remaining_tokens": "7000"}
