# Phase 3: multi-commit timelines, chronological order and non-causal discipline.

from __future__ import annotations

import asyncio
import json

from hypothesis import given, settings
from hypothesis import strategies as st

from audio.metadata import (METADATA_HEADER_BUDGET, TIMELINE_HEADER, TRUNCATED_HEADER, build_voice_headers,
                            decode_header_value, header_bytes)
from rag.contract import normalize, verify
from rag.engine import RAG_Engine
from rag.retrieval import identifiers, parse_time
from rag.timeline import ORDER_NOTE, STAGES, build_timeline, classify
from tests.phase2_support import contract_reply, engine_settings, stub_client
from tests.test_phase3_retrieval import fixture_store  # noqa: F401  (module-scoped fixture)


def test_stage_classification_uses_only_what_the_commit_records():
    assert classify('Revert "Enable async writes"', {}) == ("reverted", "message")
    assert classify("Remove the Redis cache", {"cache.py": "deleted"}) == ("removed", "message")
    assert classify("Tidy", {"old.py": "deleted"}) == ("removed", "file_status")
    assert classify("Replace the in-memory cache with Redis", {}) == ("replaced", "message")
    assert classify("Move storage from a JSON file to SQLite", {}) == ("replaced", "message")
    assert classify("Fix off-by-one in entries pagination", {}) == ("fixed", "message")
    assert classify("Add in-memory balance cache", {}) == ("introduced", "message")
    assert classify("Tweak worker settings", {"gunicorn.conf.py": "added"}) == ("introduced", "file_status")
    assert classify("Tweak worker settings", {"gunicorn.conf.py": "modified"}) == ("modified", "diff")


def _meta(ts: str, subject: str, status: dict | None = None) -> dict:
    return {"timestamp": ts, "message": subject, "author_name": "Ada", "file_status": json.dumps(status or {})}


SHAS = [c * 40 for c in "abcdef"]


def test_timeline_is_chronological_across_utc_offsets_and_never_causal():
    meta = {SHAS[0]: _meta("2024-01-02T10:00:00+05:00", "Fix bug"),       # 05:00 UTC
            SHAS[1]: _meta("2024-01-02T01:00:00-06:00", "Add cache"),     # 07:00 UTC
            SHAS[2]: _meta("2024-01-02T04:00:00+00:00", "Remove cache")}  # 04:00 UTC
    claims = [{"text": "x", "basis": "documented", "commits": [SHAS[1]], "quote": "q1"},
              {"text": "y", "basis": "inferred", "commits": [SHAS[0], SHAS[2]], "quote": "q2"}]
    tl = build_timeline(claims, meta)
    assert [e["sha"] for e in tl] == [SHAS[2], SHAS[0], SHAS[1]]
    assert [e["order"] for e in tl] == [1, 2, 3]
    assert [e["basis"] for e in tl] == ["inferred", "inferred", "documented"]
    assert all(set(e) == {"sha", "short_sha", "timestamp", "author", "subject", "files", "stage", "stage_source",
                          "basis", "claims", "quotes", "order"} for e in tl)
    assert "not mean one change caused another" in ORDER_NOTE


@given(order=st.permutations(range(6)), days=st.lists(st.integers(0, 3000), min_size=6, max_size=6))
@settings(max_examples=100, deadline=None)
def test_timeline_order_is_independent_of_claim_order(order, days):
    meta = {s: _meta(f"20{10 + d // 365:02d}-01-01T00:00:00+00:00", "Change") for s, d in zip(SHAS, days)}
    claims = [{"text": str(i), "basis": "documented", "commits": [SHAS[i]], "quote": "q"} for i in order]
    tl = build_timeline(claims, meta)
    times = [parse_time(e["timestamp"]) for e in tl]
    assert times == sorted(times)
    assert {e["stage"] for e in tl} <= set(STAGES)
    assert {e["sha"] for e in tl} == set(SHAS)


# ---------------------------------------------------------------------------
# Causal discipline across commits
# ---------------------------------------------------------------------------

EARLY, LATE = "e" * 40, "f" * 40
EVID = {EARLY: normalize("Message: Add transfer endpoint value = float(amount)"),
        LATE: normalize("Message: Store amounts as integer cents value = int(Decimal(amount) * 100)")}
CHRONO = {EARLY: 1.0, LATE: 2.0}


def _run(claim_text, late_message, early_message="Add transfer endpoint"):
    raw = json.dumps({"claims": [{"text": claim_text, "basis": "documented", "commits": [EARLY, LATE],
                                  "quote": "value = float(amount)"}]})
    return verify(raw, [EARLY, LATE], EVID, {EARLY: early_message, LATE: late_message}, chronology=CHRONO)


def test_order_alone_never_documents_a_cause():
    r = _run("The float parsing led to the switch to integer cents.", "Store amounts as integer cents")
    assert r.claims[0]["basis"] == "inferred" and r.claims[0]["text"].startswith("It looks like")


def test_later_commit_message_can_document_the_link():
    r = _run("The float parsing led to the switch to integer cents.",
             "Fix rounding drift in transfers: floats lost cents, so store integer cents")
    assert r.claims[0]["basis"] == "documented"


def test_a_reason_in_the_earlier_commit_does_not_explain_the_later_one():
    r = _run("The float parsing led to the switch to integer cents.", "Store amounts as integer cents",
             early_message="Add transfer endpoint because customers asked for transfers")
    assert r.claims[0]["basis"] == "inferred"


_CAUSAL = ["led to", "as a result", "which caused", "because of", "therefore", "prompted", "in response to"]


# Feature: necrocommit, Property 18: chronological order never becomes a documented cause
@given(phrase=st.sampled_from(_CAUSAL), late=st.sampled_from(["Store amounts as integer cents", "Tweak settings",
                                                              "Update docs", "Use Decimal for amounts"]))
@settings(max_examples=100, deadline=None)
def test_cross_commit_causal_claims_need_a_written_reason(phrase, late):
    r = _run(f"The float parsing {phrase} the switch to integer cents.", late)
    assert all(c["basis"] == "inferred" for c in r.claims)


def test_identifiers_extracted_from_questions():
    assert identifiers("Which commit added the X-Request-ID header?") == ["x-request-id"]
    assert identifiers("When did REQUEST_TIMEOUT become 30 and requestTimeout change?") == ["request_timeout", "requesttimeout"]
    assert identifiers("How did API key handling change?") == []


# ---------------------------------------------------------------------------
# End to end: a history answer produces an ordered, labeled timeline
# ---------------------------------------------------------------------------

def test_history_answer_returns_ordered_labeled_timeline(fixture_store, tmp_path):  # noqa: F811
    repo, _, col, chunks = fixture_store["ledgerd"]
    s = repo.sha_by_key
    reply = contract_reply([
        {"text": "Redis was later dropped in favour of an index.", "basis": "documented", "commits": [s["a10"]],
         "quote": "Remove the Redis cache"},
        {"text": "An in-memory balance cache was added first.", "basis": "documented", "commits": [s["a07"]],
         "quote": "Add in-memory balance cache"},
        {"text": "Stale balances were cleared after each transfer.", "basis": "documented", "commits": [s["a08"]],
         "quote": "Invalidate the balance cache after each transfer"},
        {"text": "That staleness led to the move to Redis.", "basis": "documented", "commits": [s["a08"], s["a09"]],
         "quote": "Replace the in-memory cache with Redis"},
    ], unknown=["The commits I was shown don't record any benchmark."], status="partial")
    engine = RAG_Engine(engine_settings(tmp_path), col, client=stub_client(reply), chunks=chunks)
    result = asyncio.run(engine.answer("How did ledgerd's balance caching evolve, from when it was introduced to today?"))
    keys = [repo.key_by_sha[e["sha"]] for e in result.timeline]
    assert result.history and keys == ["a07", "a08", "a09", "a10"]
    assert [e["stage"] for e in result.timeline] == ["introduced", "modified", "replaced", "removed"]
    # a09 is cited only by the cross-commit causal claim, which a08's message does not document as a cause of a09.
    by_key = {repo.key_by_sha[e["sha"]]: e for e in result.timeline}
    assert by_key["a09"]["basis"] == "inferred" and by_key["a07"]["basis"] == "documented"
    assert result.unknowns == ["The commits I was shown don't record any benchmark."]
    assert result.status == "partial"


def test_timeline_header_fits_budget_and_reports_truncation():
    entry = {"order": 1, "sha": "a" * 40, "stage": "introduced", "basis": "documented",
             "timestamp": "2024-01-02T00:00:00+00:00"}
    small = build_voice_headers("q", "a", [], timeline=[entry])
    assert json.loads(decode_header_value(small[TIMELINE_HEADER]))[0]["stage"] == "introduced"
    assert small[TRUNCATED_HEADER] == "0"
    big = build_voice_headers("q" * 3000, "a" * 20000, [], timeline=[{**entry, "order": i} for i in range(200)])
    assert header_bytes({k: v for k, v in big.items() if k != "Cache-Control"}) <= METADATA_HEADER_BUDGET
    assert big[TRUNCATED_HEADER] == "1"