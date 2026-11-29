# Phase 4: STT / TTS endpoints, turn store, commit forensics endpoint and diff highlighting.
# Groq (Whisper) and edge-tts are mocked; no network is used.

from __future__ import annotations

import importlib
import re
import string
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import audio.receiver as receiver
import tts.router as tts_router
import tts.service as tts_service
from audio.transcription import TranscriptionUpstreamError
from rag.forensics import highlight, parse_diff
from rag.turns import MAX_TURNS, TurnStore
from tests.phase2_support import (alpha_commits, bravo_commits, build_and_ingest, make_store, patch_embeddings)
from tts.service import TTSUpstreamError

WEBM = receiver.WEBM_MAGIC + b"\x00" * 16
NO_SUCH_SHA = "f" * 40


async def _chunks(*parts: bytes):
    for p in parts:
        yield p


# ---------------------------------------------------------------------------
# App fixture: the real main.app on a per-test Chroma store, with mocked upstreams
# ---------------------------------------------------------------------------

@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "api_store"))
    patch_embeddings(monkeypatch)
    import main
    main = importlib.reload(main)
    main.store = make_store(tmp_path)
    main.turns = TurnStore()
    receiver.set_turn_store(main.turns)
    a_repo, a_info, _ = build_and_ingest(main.store, tmp_path, "alpha", alpha_commits())
    b_repo, b_info, _ = build_and_ingest(main.store, tmp_path, "bravo", bravo_commits(), epoch_offset=3600)
    client = TestClient(main.app, raise_server_exceptions=False)
    client.main, client.alpha, client.alpha_id = main, a_repo, a_info.repo_id
    client.bravo, client.bravo_id = b_repo, b_info.repo_id
    try:
        yield client
    finally:
        receiver.set_engine_resolver(None)
        receiver.set_turn_store(None)
        receiver.set_tts_service(None)  # type: ignore[arg-type]
        tts_router.set_tts_service(None)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# POST /audio/stt
# ---------------------------------------------------------------------------

def _stt(client, payload: bytes):
    return client.post("/audio/stt", files={"file": ("a.webm", payload, "audio/webm")})


def test_stt_returns_transcript(api, monkeypatch):
    mock = AsyncMock(return_value="Why did storage change?")
    monkeypatch.setattr(receiver, "transcribe", mock)
    r = _stt(api, WEBM)
    assert r.status_code == 200 and r.json() == {"question": "Why did storage change?"}
    assert mock.await_args.args[0] == WEBM  # raw bytes pass through unmodified


def test_stt_empty_payload_is_400(api):
    assert _stt(api, b"").status_code == 400


def test_stt_non_webm_is_400(api):
    assert _stt(api, b"\xff\xfe\x00\x01" + b"\x00" * 8).status_code == 400


def test_stt_upstream_failure_is_502(api, monkeypatch):
    monkeypatch.setattr(receiver, "transcribe", AsyncMock(side_effect=TranscriptionUpstreamError("boom")))
    assert _stt(api, WEBM).status_code == 502


# ---------------------------------------------------------------------------
# POST /tts/stream
# ---------------------------------------------------------------------------

def _mock_tts(**kwargs) -> MagicMock:
    svc = MagicMock()
    svc.stream_speech = AsyncMock(**kwargs)
    tts_router.set_tts_service(svc)
    return svc


def test_tts_stream_returns_audio_mpeg(api):
    svc = _mock_tts(return_value=_chunks(b"ID3", b"\xff\xfb\x90"))
    r = api.post("/tts/stream", json={"text": "The ghost speaks."})
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg")
    assert r.content == b"ID3\xff\xfb\x90"
    assert svc.stream_speech.await_args.args[0] == "The ghost speaks."


def test_tts_stream_rejects_text_over_6000_chars(api):
    svc = _mock_tts(return_value=_chunks(b"x"))
    assert api.post("/tts/stream", json={"text": "a" * 6001}).status_code == 422
    svc.stream_speech.assert_not_awaited()
    assert api.post("/tts/stream", json={"text": "a" * 6000}).status_code == 200


def test_tts_stream_empty_text_is_422(api):
    _mock_tts(return_value=_chunks(b"x"))
    assert api.post("/tts/stream", json={"text": ""}).status_code == 422


def test_tts_stream_upstream_failure_is_502_without_leaking_detail(api):
    _mock_tts(side_effect=TTSUpstreamError("secret upstream detail"))
    r = api.post("/tts/stream", json={"text": "hello"})
    assert r.status_code == 502 and "secret" not in r.text


def test_tts_stream_real_service_failure_before_first_byte_is_502(api, monkeypatch):
    class BrokenCommunicate:
        def __init__(self, *_a, **_k):
            pass

        async def stream(self):
            raise ConnectionError("edge-tts unreachable")
            yield {}  # pragma: no cover

    monkeypatch.setattr(tts_service.edge_tts, "Communicate", BrokenCommunicate)
    tts_router.set_tts_service(tts_service.TTS_Service(voice="en-GB-RyanNeural"))
    assert api.post("/tts/stream", json={"text": "hello"}).status_code == 502


# ---------------------------------------------------------------------------
# GET /turns/{turn_id}
# ---------------------------------------------------------------------------

def test_turn_fresh_is_200(api):
    tid = api.main.turns.put({"repo_id": api.alpha_id, "question": "q", "claims": []})
    r = api.get(f"/turns/{tid}")
    assert r.status_code == 200 and r.json()["turn_id"] == tid and r.json()["question"] == "q"


def test_turn_unknown_or_malformed_is_404(api):
    assert api.get("/turns/" + "0" * 16).status_code == 404
    assert api.get("/turns/not-a-turn-id").status_code == 404


def test_turn_expires_after_ttl(api):
    now = [1000.0]
    api.main.turns = TurnStore(ttl_s=60, clock=lambda: now[0])
    tid = api.main.turns.put({"repo_id": None})
    now[0] += 59
    assert api.get(f"/turns/{tid}").status_code == 200
    now[0] += 2
    assert api.get(f"/turns/{tid}").status_code == 404


def test_turn_store_evicts_oldest_beyond_capacity(api):
    store = api.main.turns
    ids = [store.put({"n": i}) for i in range(MAX_TURNS + 1)]
    assert api.get(f"/turns/{ids[0]}").status_code == 404  # oldest evicted
    assert api.get(f"/turns/{ids[1]}").status_code == 200
    assert api.get(f"/turns/{ids[-1]}").status_code == 200


# ---------------------------------------------------------------------------
# GET /repos/{repo_id}/commits/{sha}
# ---------------------------------------------------------------------------

def _all_lines(detail: dict) -> list[dict]:
    return [ln for f in detail["files"] for h in f["hunks"] for ln in h["lines"]]


def _alpha_turn(api, repo_id=None) -> tuple[str, str]:
    sha = api.alpha.sha_by_key["a1"]
    tid = api.main.turns.put({
        "repo_id": repo_id or api.alpha_id,
        "claims": [{"text": "The ledger lives in alpha.db.", "basis": "documented", "commits": [sha],
                    "quote": 'DB_PATH = "alpha.db"'}],
        "cited_shas": [sha], "retrieved_shas": [sha],
        "evidence": {sha: {"excerpt": 'DB_PATH = "alpha.db"'}},
    })
    return sha, tid


def test_commit_detail_without_turn(api):
    sha = api.alpha.sha_by_key["a1"]
    r = api.get(f"/repos/{api.alpha_id}/commits/{sha}")
    assert r.status_code == 200
    d = r.json()
    assert d["sha"] == sha and d["short_sha"] == sha[:7] and d["author"] == "Alice Moss"
    assert d["message"].startswith("Use SQLite for ledger storage")
    assert d["files"][0]["path"] == "alpha/storage.py"
    assert d["highlighted_lines"] == 0 and d["evidence"] is None
    assert not any(ln.get("highlight") for ln in _all_lines(d))


def test_commit_malformed_sha_is_400(api):
    for bad in ["abc", "A" * 40, "g" * 40, "a" * 39, "a" * 41]:
        assert api.get(f"/repos/{api.alpha_id}/commits/{bad}").status_code == 400


def test_commit_unknown_repo_is_404(api):
    assert api.get(f"/repos/{'0' * 16}/commits/{NO_SUCH_SHA}").status_code == 404


def test_commit_unknown_sha_is_404(api):
    assert api.get(f"/repos/{api.alpha_id}/commits/{NO_SUCH_SHA}").status_code == 404


def test_commit_sha_from_other_repo_is_404(api):
    b1 = api.bravo.sha_by_key["b1"]
    assert api.get(f"/repos/{api.alpha_id}/commits/{b1}").status_code == 404


def test_commit_same_repo_turn_highlights_and_returns_evidence(api):
    sha, tid = _alpha_turn(api)
    r = api.get(f"/repos/{api.alpha_id}/commits/{sha}", params={"turn_id": tid})
    assert r.status_code == 200
    d = r.json()
    marked = [ln for ln in _all_lines(d) if ln.get("highlight")]
    assert d["highlighted_lines"] == len(marked) >= 1
    assert all("alpha.db" in ln["text"] for ln in marked)
    ev = d["evidence"]
    assert ev["turn_id"] == tid and ev["cited"] is True and ev["retrieved"] is True
    assert ev["claims"] == [{"text": "The ledger lives in alpha.db.", "basis": "documented",
                             "quote": 'DB_PATH = "alpha.db"'}]
    assert ev["excerpt"] == 'DB_PATH = "alpha.db"'


def test_commit_turn_not_citing_this_commit_has_no_highlights(api):
    _, tid = _alpha_turn(api)
    a2 = api.alpha.sha_by_key["a2"]
    d = api.get(f"/repos/{api.alpha_id}/commits/{a2}", params={"turn_id": tid}).json()
    assert d["highlighted_lines"] == 0
    assert d["evidence"]["cited"] is False and d["evidence"]["claims"] == []


def test_commit_cross_repo_turn_does_not_highlight(api):
    sha, tid = _alpha_turn(api, repo_id=api.bravo_id)  # turn belongs to bravo
    d = api.get(f"/repos/{api.alpha_id}/commits/{sha}", params={"turn_id": tid}).json()
    assert d["highlighted_lines"] == 0
    assert not any(ln.get("highlight") for ln in _all_lines(d))
    assert d["evidence"] is None


def test_commit_unknown_turn_id_degrades_to_plain_detail(api):
    sha = api.alpha.sha_by_key["a1"]
    r = api.get(f"/repos/{api.alpha_id}/commits/{sha}", params={"turn_id": "0" * 16})
    assert r.status_code == 200 and r.json()["evidence"] is None


# ---------------------------------------------------------------------------
# parse_diff / highlight units
# ---------------------------------------------------------------------------

DIFF = "\n".join([
    "diff --git a/old.py b/new.py",
    "rename from old.py",
    "rename to new.py",
    "@@ -1,2 +1,3 @@",
    " keep this line",
    "-removed line here",
    "+added line here",
    "diff --git a/b.txt b/b.txt",
    "new file",
    "@@ -0,0 +1 @@",
    "+hello world",
])


def test_parse_diff_files_hunks_and_kinds():
    files = parse_diff(DIFF, {"new.py": "renamed", "b.txt": "added"})
    assert [(f["path"], f["old_path"], f["status"]) for f in files] == [
        ("new.py", "old.py", "renamed"), ("b.txt", None, "added")]
    first = files[0]["hunks"][0]
    assert first["header"].startswith("@@")
    assert [(ln["kind"], ln["text"]) for ln in first["lines"]] == [
        ("ctx", "keep this line"), ("del", "removed line here"), ("add", "added line here")]
    assert files[1]["hunks"][0]["lines"] == [{"kind": "add", "text": "hello world"}]
    assert files[0]["lines_total"] == 3 and not files[0]["truncated"]


def test_parse_diff_without_file_header_uses_placeholder_file():
    files = parse_diff("@@ -1 +1 @@\n+only line here")
    assert files[0]["path"] == "(changes)" and files[0]["hunks"][0]["lines"][0]["kind"] == "add"


def test_parse_diff_empty_input():
    assert parse_diff("") == [] and parse_diff(None) == []  # type: ignore[arg-type]


def test_parse_diff_caps_lines_per_file():
    body = "\n".join(f"+line number {i}" for i in range(450))
    f = parse_diff("diff --git a/x b/x\n@@ -0,0 +1,450 @@\n" + body)[0]
    assert sum(len(h["lines"]) for h in f["hunks"]) == 400
    assert f["lines_total"] == 450 and f["truncated"] is True


def test_highlight_marks_matching_lines_only():
    files = parse_diff(DIFF)
    n = highlight(files, ["added line here"])
    marked = [ln["text"] for f in files for h in f["hunks"] for ln in h["lines"] if ln.get("highlight")]
    assert n == 1 and marked == ["added line here"]


def test_highlight_ignores_comment_leader_and_case_and_ellipsis_pieces():
    files = parse_diff("diff --git a/x b/x\n@@ -0,0 +1,2 @@\n+# Retry the Write\n+return None")
    assert highlight(files, ["retry the write ... return none"]) == 2


def test_highlight_no_quotes_or_short_quotes_marks_nothing():
    files = parse_diff(DIFF)
    assert highlight(files, []) == 0
    assert highlight(files, ["a", "xy"]) == 0
    assert highlight(files, [None, 5]) == 0  # type: ignore[list-item]
    assert not any(ln.get("highlight") for f in files for h in f["hunks"] for ln in h["lines"])


# ---------------------------------------------------------------------------
# Property 12: highlight soundness
# ---------------------------------------------------------------------------

@st.composite
def _diffs_with_excerpts(draw):
    """Files of uniquely numbered lines (no line is a substring of another) and a subset to quote."""
    n_files = draw(st.integers(1, 3))
    lines: list[str] = []
    out = []
    counter = 0
    for fi in range(n_files):
        out.append(f"diff --git a/f{fi}.py b/f{fi}.py")
        for _ in range(draw(st.integers(1, 2))):
            out.append(f"@@ -{counter},1 +{counter},1 @@")
            for _ in range(draw(st.integers(1, 6))):
                word = draw(st.text(alphabet=string.ascii_lowercase, min_size=0, max_size=8))
                text = f"line{counter:04d} {word}".strip()
                marker = draw(st.sampled_from(["+", "-", " "]))
                out.append(marker + text)
                lines.append(text)
                counter += 1
    chosen = draw(st.lists(st.sampled_from(lines), unique=True, max_size=len(lines)))
    return "\n".join(out), lines, chosen


# Feature: necrocommit, Property 12: highlight soundness
# **Validates: Requirements 9.3**
@settings(max_examples=100, deadline=None)
@given(_diffs_with_excerpts())
def test_property_12_highlight_soundness(case):
    diff, all_lines, excerpts = case
    files = parse_diff(diff)
    marked_count = highlight(files, excerpts)
    parsed = [ln for f in files for h in f["hunks"] for ln in h["lines"]]
    assert [ln["text"] for ln in parsed] == all_lines
    marked = {ln["text"] for ln in parsed if ln.get("highlight")}
    assert marked == set(excerpts)  # every mark traces to an excerpt, none are missed or extra
    assert marked_count == len(marked)


# ---------------------------------------------------------------------------
# Property 13: malformed SHA rejection
# ---------------------------------------------------------------------------

_PATH_SAFE = string.ascii_letters + string.digits + "-_"
_HEX = "0123456789abcdef"
_malformed_sha = st.one_of(
    st.text(alphabet=_PATH_SAFE, min_size=1, max_size=80),
    st.text(alphabet=_HEX, min_size=1, max_size=80),
    st.text(alphabet="0123456789ABCDEF", min_size=40, max_size=40),
    st.text(alphabet=_HEX + "g", min_size=40, max_size=40),
).filter(lambda s: re.fullmatch(r"[0-9a-f]{40}", s) is None)


# Feature: necrocommit, Property 13: malformed SHA rejection
# **Validates: Requirements 9.4**
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(sha=_malformed_sha)
def test_property_13_malformed_sha_rejected(api, sha):
    assert api.get(f"/repos/{api.alpha_id}/commits/{sha}").status_code == 400
