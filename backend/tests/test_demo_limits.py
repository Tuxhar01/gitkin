# Phase 17 task 102: quotas, concurrency, size and length caps, trusted client IP and session-scoped turns.
# No network, no provider calls: engines, transcription and TTS are stubs, and clocks are injected.

from __future__ import annotations

import asyncio
import inspect
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
from starlette.requests import Request
from starlette.responses import StreamingResponse

import audio.receiver as receiver
import rag.answer_cache as answer_cache
import rag.engine as engine_module
import tts.router as tts_router
from demo import auth as demo_auth, config as demo, limits as demo_limits
from demo.limits import (DemoBodyCapMiddleware, DemoLimitMiddleware, LimitSettings, Limiter, SlidingWindow,
                         SlotPool, load_limit_settings)
from rag.engine import RAGResponse
from rag.turns import TurnStore, turn_record
from tests.test_demo_mode import (AUTH_ENV, WEBM, _client, _load_main, _reset_receiver, demo_store)  # noqa: F401

ORIGIN = AUTH_ENV["DEMO_PUBLIC_ORIGIN"]
SECRET = AUTH_ENV["DEMO_SESSION_SECRET"].encode()


class FakeClock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _cookie(sid: str | None = None) -> dict:
    token = demo_auth.sign_token(SECRET, sid, 1, 2**31) if sid else demo_auth.issue_token(SECRET, 3600)
    return {"Cookie": f"gitkin_demo={token}", "Origin": ORIGIN}


class FakeTTS:
    async def stream_speech(self, text):
        async def gen():
            yield b"ID3"
            yield b"mp3"
        return gen()


def _stub_engine(client, cited: list[str] | None = None):
    engine = MagicMock()
    engine.repo_id = client.alpha_id
    engine.answer = AsyncMock(return_value=RAGResponse(text="ok", status="answered", cited_shas=cited or []))
    client.main.engine_for = lambda repo_id: engine
    return engine


@pytest.fixture()
def make_api(demo_store, tmp_path, monkeypatch):
    def build(**limit_env):
        env = {"DEMO_MODE": "1", "DEMO_STORE_DIR": str(demo_store.dir), **AUTH_ENV, **limit_env}
        main = _load_main(monkeypatch, tmp_path, demo_env=env)
        client = _client(main)
        client.main, client.alpha_id, client.store = main, demo_store.alpha.repo_id, demo_store
        clock = FakeClock()
        wall = FakeClock(86400.0 * 20000 + 100)
        demo_limits.configure(limiter=Limiter(demo_limits.current_settings(), clock=clock, wall=wall))
        client.clock, client.wall = clock, wall
        _stub_engine(client)
        receiver.set_tts_service(FakeTTS())
        tts_router.set_tts_service(FakeTTS())
        monkeypatch.setattr(receiver, "transcribe", AsyncMock(return_value="why sqlite?"))
        return client
    return build


def ask(client, headers, question="why?"):
    return client.post("/rag/answer", json={"question": question}, headers=headers)


# ---------------------------------------------------------------------------
# Limiter (unit, fake clocks)
# ---------------------------------------------------------------------------

def _limiter(**kw):
    clock, wall = FakeClock(), FakeClock(86400.0 * 20000 + 100)
    return Limiter(LimitSettings(**kw), clock=clock, wall=wall), clock, wall


def test_session_minute_limit_denies_with_retry_after_and_recovers():
    lim, clock, _ = _limiter(q_per_min=2)
    assert lim.consume("s", "ip", ("q",)) is None
    clock.t += 10
    assert lim.consume("s", "ip", ("q",)) is None
    denial = lim.consume("s", "ip", ("q",))
    assert denial and denial.scope == "session" and denial.period == "minute"
    assert denial.retry_after_s == 50                       # first event leaves the window at +60 s
    assert "question limit reached, try again in 50 seconds" in denial.message
    clock.t += 49
    assert lim.consume("s", "ip", ("q",)).retry_after_s == 1
    clock.t += 1
    assert lim.consume("s", "ip", ("q",)) is None            # recovered after the window


def test_session_daily_limit_message_and_recovery():
    lim, clock, _ = _limiter(q_per_min=100, q_per_day=3)
    for _ in range(3):
        assert lim.consume("s", "ip", ("q",)) is None
    denial = lim.consume("s", "ip", ("q",))
    assert denial.period == "day" and denial.retry_after_s == 86400
    assert "daily question limit reached, try again in 24 hours" in denial.message
    clock.t += 86400
    assert lim.consume("s", "ip", ("q",)) is None


def test_ip_limit_is_a_secondary_cap_across_sessions():
    lim, _, _ = _limiter(q_per_min=2, ip_factor=1)
    assert lim.consume("a", "1.2.3.4", ("q",)) is None
    assert lim.consume("b", "1.2.3.4", ("q",)) is None
    denial = lim.consume("c", "1.2.3.4", ("q",))              # new session, same IP
    assert denial and denial.scope == "ip"
    assert lim.consume("c", "5.6.7.8", ("q",)) is None        # another IP is unaffected


def test_global_daily_budget_and_utc_rollover():
    lim, _, wall = _limiter(q_per_min=100, q_per_day=100, global_q_per_day=2, ip_factor=10)
    assert lim.consume("a", "i1", ("q",)) is None and lim.consume("b", "i2", ("q",)) is None
    denial = lim.consume("c", "i3", ("q",))
    assert denial and denial.scope == "global" and denial.period == "day"
    assert denial.retry_after_s == 86400 - 100 and "budget is used up" in denial.message
    assert lim.global_used("q") == 2                          # a denial charges nothing
    wall.t += 86400 - 100                                     # next UTC day
    assert lim.consume("c", "i3", ("q",)) is None and lim.global_used("q") == 1


def test_combined_kinds_are_all_or_nothing():
    lim, _, _ = _limiter(tts_per_min=1)
    assert lim.consume("s", "ip", ("tts",)) is None
    assert lim.consume("s", "ip", ("q", "stt", "tts")) is not None
    assert lim.global_used("q") == 0 and lim.global_used("stt") == 0   # nothing charged for the refused request


@settings(max_examples=150, deadline=None)
@given(limit=st.integers(1, 6), window=st.integers(1, 120),
       gaps=st.lists(st.integers(0, 90), min_size=1, max_size=60))
def test_sliding_window_never_admits_more_than_limit(limit, window, gaps):
    """**Validates: Requirements 102.1, 102.3** (Property: a sliding window never admits more than its limit)."""
    w, now, admitted = SlidingWindow(limit, window), 0.0, []
    for gap in gaps:
        now += gap
        wait = w.wait(now)
        if wait == 0:
            w.add(now)
            admitted.append(now)
        else:
            assert wait <= window                              # Retry-After never exceeds the window
            probe = SlidingWindow(limit, window)               # wait() prunes, so probe a copy at the later time
            probe.events.extend(w.events)
            assert probe.wait(now + wait) == 0                 # and it is accurate: waiting that long admits
    for t in admitted:
        assert sum(1 for a in admitted if t - window < a <= t) <= limit


def test_defaults_and_env_overrides_and_invalid_values():
    d = load_limit_settings({})
    assert (d.q_per_min, d.q_per_day, d.stt_per_min, d.stt_per_day, d.tts_per_min, d.tts_per_day) == (5, 30, 4, 20, 8, 60)
    assert (d.global_q_per_day, d.global_stt_per_day, d.global_tts_per_day) == (100, 60, 150)
    assert (d.llm_concurrency, d.audio_concurrency, d.max_question_chars, d.max_tts_chars) == (2, 2, 500, 1500)
    assert d.max_audio_bytes == 2 * 1024 * 1024
    o = load_limit_settings({"DEMO_Q_PER_MIN": "9", "DEMO_GLOBAL_Q_PER_DAY": "0", "DEMO_STT_PER_DAY": "abc"})
    assert o.q_per_min == 9 and o.global_q_per_day == 100 and o.stt_per_day == 20


# ---------------------------------------------------------------------------
# Limits over HTTP
# ---------------------------------------------------------------------------

def test_http_session_limit_returns_429_with_retry_after_then_recovers(make_api):
    api = make_api(DEMO_Q_PER_MIN="2")
    h = _cookie("sess-a")
    assert ask(api, h).status_code == 200 and ask(api, h).status_code == 200
    r = ask(api, h)
    assert r.status_code == 429 and r.headers["Retry-After"] == "60"
    body = r.json()
    assert body["retry_after_s"] == 60 and "Demo question limit reached, try again in 1 minute" in body["detail"]
    assert ask(api, _cookie("sess-b")).status_code == 200      # other sessions are not affected
    api.clock.t += 60
    assert ask(api, h).status_code == 200


def test_http_ip_limit_applies_across_sessions(make_api):
    api = make_api(DEMO_Q_PER_MIN="2", DEMO_IP_FACTOR="1")
    assert ask(api, _cookie("a")).status_code == 200 and ask(api, _cookie("b")).status_code == 200
    r = ask(api, _cookie("c"))
    assert r.status_code == 429 and r.json()["scope"] == "ip" and "Retry-After" in r.headers


def test_http_global_budget(make_api):
    api = make_api(DEMO_GLOBAL_Q_PER_DAY="2", DEMO_IP_FACTOR="50")
    assert ask(api, _cookie("a")).status_code == 200 and ask(api, _cookie("b")).status_code == 200
    r = ask(api, _cookie("c"))
    assert r.status_code == 429 and r.json()["scope"] == "global" and int(r.headers["Retry-After"]) > 0


def test_stt_and_tts_have_their_own_budgets_and_voice_turn_charges_all_three(make_api):
    api = make_api(DEMO_STT_PER_MIN="1", DEMO_IP_FACTOR="50")
    h = _cookie("s")
    audio = {"file": ("a.webm", WEBM, "audio/webm")}
    assert api.post("/audio/stt", files=audio, headers=h).status_code == 200
    r = api.post("/audio/stt", files=audio, headers=h)
    assert r.status_code == 429 and "transcription limit" in r.json()["detail"]
    assert ask(api, h).status_code == 200                     # questions are a separate budget
    r = api.post("/audio/transcribe", files=audio, headers=h)  # needs an STT unit too, so refused
    assert r.status_code == 429
    limiter = demo_limits.current_limiter()
    assert limiter.global_used("q") == 1 and limiter.global_used("tts") == 0


def test_tts_endpoint_is_limited(make_api):
    api = make_api(DEMO_TTS_PER_MIN="1", DEMO_IP_FACTOR="50")
    h = _cookie("s")
    assert api.get("/tts/stream", params={"text": "hi"}, headers=h).status_code == 200
    r = api.post("/tts/stream", json={"text": "hi"}, headers=h)
    assert r.status_code == 429 and "speech limit" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Client IP and spoofing
# ---------------------------------------------------------------------------

def _request(xff: list[str] | None, peer: str = "10.0.0.7") -> Request:
    headers = [(b"x-forwarded-for", v.encode()) for v in (xff or [])]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "client": (peer, 1234)})


def test_client_ip_ignores_headers_when_trust_proxy_is_off(monkeypatch):
    monkeypatch.delenv("DEMO_TRUST_PROXY", raising=False)
    assert demo_auth.client_ip(_request(["6.6.6.6"])) == "10.0.0.7"
    monkeypatch.setenv("DEMO_TRUST_PROXY", "off")
    assert demo_auth.client_ip(_request(["6.6.6.6"])) == "10.0.0.7"
    monkeypatch.setenv("DEMO_TRUST_PROXY", "yes")            # unknown values are off
    assert demo_auth.client_ip(_request(["6.6.6.6"])) == "10.0.0.7"


def test_client_ip_render_mode_uses_the_rightmost_entry(monkeypatch):
    monkeypatch.setenv("DEMO_TRUST_PROXY", "render")
    assert demo_auth.client_ip(_request(["203.0.113.9"])) == "203.0.113.9"
    assert demo_auth.client_ip(_request(["1.1.1.1, 2.2.2.2, 203.0.113.9"])) == "203.0.113.9"   # spoofed left entries
    assert demo_auth.client_ip(_request(["1.1.1.1", "203.0.113.9"])) == "203.0.113.9"          # repeated header lines
    assert demo_auth.client_ip(_request(["2001:db8::1"])) == "2001:db8::1"
    assert demo_auth.client_ip(_request(None)) == "10.0.0.7"                 # no header: socket peer
    assert demo_auth.client_ip(_request(["not-an-ip"])) == "10.0.0.7"        # unparseable: socket peer


def test_spoofed_forwarded_for_cannot_bypass_session_limit_in_either_mode(make_api, monkeypatch):
    for mode in ("off", "render"):
        monkeypatch.setenv("DEMO_TRUST_PROXY", mode)
        api = make_api(DEMO_Q_PER_MIN="2", DEMO_IP_FACTOR="50")
        h = _cookie("same-session")
        codes = [ask(api, {**h, "X-Forwarded-For": f"9.9.9.{i}, 8.8.8.{i}"}).status_code for i in range(4)]
        assert codes == [200, 200, 429, 429], mode


def test_off_mode_ip_bucket_ignores_spoofed_header(make_api, monkeypatch):
    monkeypatch.setenv("DEMO_TRUST_PROXY", "off")
    api = make_api(DEMO_Q_PER_MIN="1", DEMO_IP_FACTOR="1")
    assert ask(api, {**_cookie("a"), "X-Forwarded-For": "1.1.1.1"}).status_code == 200
    r = ask(api, {**_cookie("b"), "X-Forwarded-For": "2.2.2.2"})   # a different claimed IP does not help
    assert r.status_code == 429 and r.json()["scope"] == "ip"


# ---------------------------------------------------------------------------
# Concurrency slots
# ---------------------------------------------------------------------------

def test_slot_pool_refuses_immediately_when_full_and_reuses_released_slots():
    async def run():
        pool = SlotPool(2)
        assert pool.try_acquire() and pool.try_acquire()
        assert pool.try_acquire() is False and pool.in_use == 2
        pool.release()
        assert pool.try_acquire() is True
    asyncio.run(run())


async def _drive(app, scope, body=b"", disconnect_after_first_chunk=False):
    sent: list[dict] = []
    first = {"type": "http.request", "body": body, "more_body": False}
    gate = asyncio.Event()

    async def receive():
        if first is not None and not getattr(receive, "used", False):
            receive.used = True
            return first
        if disconnect_after_first_chunk:
            await gate.wait()
        else:
            await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if disconnect_after_first_chunk and message["type"] == "http.response.body":
            gate.set()

    await app(scope, receive, send)
    return sent


def _scope(path="/tts/stream", method="POST", sid="s1"):
    return {"type": "http", "method": method, "path": path, "headers": [], "query_string": b"",
            "client": ("1.2.3.4", 1), "state": {"demo_session_id": sid}}


def _streaming_app(chunks: int, started: asyncio.Event | None = None, hold: asyncio.Event | None = None):
    async def app(scope, receive, send):
        async def gen():
            for i in range(chunks):
                if started is not None:
                    started.set()
                if hold is not None:
                    await hold.wait()
                yield b"x" * 10
                await asyncio.sleep(0)
        await StreamingResponse(gen(), media_type="audio/mpeg")(scope, receive, send)
    return app


def test_busy_pool_returns_503_and_slot_is_released_after_stream_completes(monkeypatch):
    demo_limits.configure(LimitSettings(audio_concurrency=1, tts_per_min=1000, ip_factor=10))
    _, audio_pool = demo_limits.pools()

    async def run():
        started, hold = asyncio.Event(), asyncio.Event()
        slow = DemoLimitMiddleware(_streaming_app(2, started, hold))
        first = asyncio.create_task(_drive(slow, _scope(sid="a")))
        await started.wait()
        assert audio_pool.in_use == 1
        busy = await _drive(DemoLimitMiddleware(_streaming_app(1)), _scope(sid="b"))
        assert busy[0]["status"] == 503 and (b"retry-after", b"5") in busy[0]["headers"]
        assert b"Kin is busy" in busy[1]["body"]
        assert audio_pool.in_use == 1                         # the refused request took nothing
        hold.set()
        done = await first
        assert done[0]["status"] == 200 and audio_pool.in_use == 0
        again = await _drive(DemoLimitMiddleware(_streaming_app(1)), _scope(sid="c"))
        assert again[0]["status"] == 200 and audio_pool.in_use == 0
    asyncio.run(run())


def test_slot_is_released_when_the_client_aborts_the_stream():
    demo_limits.configure(LimitSettings(audio_concurrency=1, tts_per_min=1000, ip_factor=10))
    _, audio_pool = demo_limits.pools()

    async def run():
        await asyncio.wait_for(_drive(DemoLimitMiddleware(_streaming_app(1000)), _scope(),
                                      disconnect_after_first_chunk=True), timeout=10)
        assert audio_pool.in_use == 0
    asyncio.run(run())


def test_slot_is_released_when_the_app_raises():
    demo_limits.configure(LimitSettings(llm_concurrency=1, q_per_min=1000, ip_factor=10))
    llm_pool, _ = demo_limits.pools()

    async def boom(scope, receive, send):
        raise RuntimeError("provider exploded")

    async def run():
        with pytest.raises(RuntimeError):
            await _drive(DemoLimitMiddleware(boom), _scope("/rag/answer"), b'{"question": "hi"}')
        assert llm_pool.in_use == 0
    asyncio.run(run())


def test_busy_llm_pool_over_http_gives_503(make_api):
    api = make_api(DEMO_LLM_CONCURRENCY="1")
    llm_pool, _ = demo_limits.pools()
    assert llm_pool.try_acquire()
    r = ask(api, _cookie("s"))
    assert r.status_code == 503 and r.headers["Retry-After"] == "5" and "Kin is busy" in r.json()["detail"]
    llm_pool.release()
    assert ask(api, _cookie("s")).status_code == 200 and llm_pool.in_use == 0


def test_tts_stream_over_http_releases_its_slot(make_api):
    api = make_api(DEMO_AUDIO_CONCURRENCY="1")
    _, audio_pool = demo_limits.pools()
    r = api.get("/tts/stream", params={"text": "hello"}, headers=_cookie("s"))
    assert r.status_code == 200 and r.content == b"ID3mp3" and audio_pool.in_use == 0


# ---------------------------------------------------------------------------
# Size and length caps
# ---------------------------------------------------------------------------

def test_json_body_over_cap_by_content_length_gives_413(make_api):
    api = make_api()
    r = api.post("/rag/answer", content=b'{"question": "' + b"a" * 20000 + b'"}',
                 headers={**_cookie("s"), "Content-Type": "application/json"})
    assert r.status_code == 413
    assert demo_limits.current_limiter().global_used("q") == 0


def test_chunked_json_body_over_cap_gives_413(make_api):
    api = make_api()

    def chunks():
        yield b'{"question": "'
        for _ in range(40):
            yield b"a" * 1024
        yield b'"}'

    r = api.post("/rag/answer", content=chunks(), headers={**_cookie("s"), "Content-Type": "application/json"})
    assert r.status_code == 413


def test_chunked_body_is_cut_off_without_reading_the_remainder():
    cap = 16 * 1024
    demo_limits.configure(LimitSettings(max_json_bytes=cap))
    delivered = 0
    total_chunks = 10_000

    async def run():
        nonlocal delivered
        sent: list[dict] = []
        n = 0

        async def receive():
            nonlocal n, delivered
            n += 1
            delivered += 1024
            return {"type": "http.request", "body": b"a" * 1024, "more_body": n < total_chunks}

        async def send(m):
            sent.append(m)

        async def reader(scope, rcv, snd):
            while True:
                msg = await rcv()
                if not msg.get("more_body"):
                    break

        scope = {"type": "http", "method": "POST", "path": "/rag/answer", "headers": [], "query_string": b""}
        await DemoBodyCapMiddleware(reader)(scope, receive, send)
        return sent

    sent = asyncio.run(run())
    assert sent[0]["status"] == 413
    assert delivered <= cap + 1024                            # stopped one chunk after the cap, not 10 MB


def test_audio_body_over_2mb_gives_413_by_content_length(make_api):
    api = make_api()
    big = WEBM + b"\x00" * (3 * 1024 * 1024)
    r = api.post("/audio/stt", files={"file": ("a.webm", big, "audio/webm")}, headers=_cookie("s"))
    assert r.status_code == 413 and receiver.transcribe.await_count == 0


def test_audio_just_over_cap_is_refused_by_the_route_without_transcribing(make_api):
    api = make_api()
    cap = demo_limits.current_settings().max_audio_bytes
    almost = WEBM + b"\x00" * (cap - len(WEBM) + 10)           # passes the body cap (overhead allowance), not the file cap
    r = api.post("/audio/stt", files={"file": ("a.webm", almost, "audio/webm")}, headers=_cookie("s"))
    assert r.status_code == 413 and receiver.transcribe.await_count == 0
    ok = WEBM + b"\x00" * (cap - len(WEBM))
    assert api.post("/audio/stt", files={"file": ("a.webm", ok, "audio/webm")}, headers=_cookie("s")).status_code == 200


def test_over_long_question_is_rejected_before_spending_quota(make_api):
    api = make_api()
    h = _cookie("s")
    assert ask(api, h, "q" * 501).status_code == 413
    assert ask(api, h, "q" * 500).status_code == 200
    assert demo_limits.current_limiter().global_used("q") == 1


def test_over_long_tts_text_is_rejected_for_post_and_get(make_api):
    api = make_api()
    h = _cookie("s")
    assert api.post("/tts/stream", json={"text": "t" * 1501}, headers=h).status_code == 413
    assert api.get("/tts/stream", params={"text": "t" * 1501}, headers=h).status_code == 413
    assert api.post("/tts/stream", json={"text": "t" * 1500}, headers=h).status_code == 200
    assert demo_limits.current_limiter().global_used("tts") == 1


def test_stt_timeout_is_enforced_in_demo_mode(make_api, monkeypatch):
    api = make_api(DEMO_STT_TIMEOUT_S="1")

    async def hang(_audio):
        await asyncio.sleep(30)

    monkeypatch.setattr(receiver, "transcribe", hang)
    r = api.post("/audio/stt", files={"file": ("a.webm", WEBM, "audio/webm")}, headers=_cookie("s"))
    assert r.status_code == 502 and "unavailable" in r.json()["detail"]


def test_tts_total_timeout_bounds_a_stalled_stream():
    from tts.service import TTS_Service, TTSUpstreamError
    import tts.service as svc

    class Stalled:
        def __init__(self, *a, **k): pass

        async def stream(self):
            yield {"type": "audio", "data": b"first"}
            await asyncio.sleep(30)
            yield {"type": "audio", "data": b"never"}

    async def run():
        orig = svc.edge_tts.Communicate
        svc.edge_tts.Communicate = Stalled
        try:
            stream = await TTS_Service(total_timeout_s=0.3).stream_speech("hi")
            return [c async for c in stream]
        finally:
            svc.edge_tts.Communicate = orig

    assert asyncio.run(asyncio.wait_for(run(), timeout=10)) == [b"first"]


# ---------------------------------------------------------------------------
# Session-scoped turns
# ---------------------------------------------------------------------------

def _first_sha(api):
    return api.store.store.collection(api.alpha_id).get()["ids"][0]


def test_turn_belongs_to_the_asking_session_only(make_api):
    api = make_api(DEMO_IP_FACTOR="50")
    sha = _first_sha(api)
    _stub_engine(api, cited=[sha])
    turn_id = ask(api, _cookie("judge-a")).json()["turn_id"]
    assert api.main.turns.get(turn_id)["session_id"] == "judge-a"
    own = api.get(f"/turns/{turn_id}", headers=_cookie("judge-a"))
    assert own.status_code == 200 and own.json()["question"] == "why?" and "session_id" not in own.json()
    other = api.get(f"/turns/{turn_id}", headers=_cookie("judge-b"))
    assert other.status_code == 404 and other.json()["detail"] == "Unknown or expired turn."


def test_commit_turn_id_from_another_session_gives_no_evidence(make_api):
    api = make_api(DEMO_IP_FACTOR="50")
    sha = _first_sha(api)
    _stub_engine(api, cited=[sha])
    turn_id = ask(api, _cookie("judge-a")).json()["turn_id"]
    url = f"/repos/{api.alpha_id}/commits/{sha}"
    mine = api.get(url, params={"turn_id": turn_id}, headers=_cookie("judge-a"))
    assert mine.status_code == 200 and mine.json()["evidence"] is not None and mine.json()["evidence"]["cited"] is True
    theirs = api.get(url, params={"turn_id": turn_id}, headers=_cookie("judge-b"))
    assert theirs.status_code == 200 and theirs.json()["evidence"] is None


def test_turn_without_a_session_id_is_never_visible_in_demo_mode(make_api):
    api = make_api()
    turn_id = api.main.turns.put({"repo_id": api.alpha_id, "claims": []})   # no owner recorded
    assert api.get(f"/turns/{turn_id}", headers=_cookie("anyone")).status_code == 404


def test_voice_turn_is_recorded_with_the_session_and_is_private(make_api):
    api = make_api(DEMO_IP_FACTOR="50")
    r = api.post("/audio/transcribe", files={"file": ("a.webm", WEBM, "audio/webm")}, headers=_cookie("judge-a"))
    assert r.status_code == 200
    turn_id = r.headers["X-Turn-Id"]
    assert api.get(f"/turns/{turn_id}", headers=_cookie("judge-a")).status_code == 200
    assert api.get(f"/turns/{turn_id}", headers=_cookie("judge-b")).status_code == 404


def test_audio_and_tts_routes_take_no_turn_id():
    """No audio is stored per turn, and neither the TTS nor the STT route can be pointed at a turn."""
    for fn in (tts_router.tts_stream, tts_router.tts_stream_post, receiver.speech_to_text, receiver.transcribe_audio):
        assert not any("turn" in name for name in inspect.signature(fn).parameters)
    assert "audio" not in turn_record("q", RAGResponse(text="t"), "r", "s")


def test_answer_cache_holds_no_session_data():
    assert "session" not in inspect.getsource(answer_cache).lower().replace("no user or session id", "")
    for source in (inspect.getsource(engine_module.RAG_Engine),):
        assert "demo_session" not in source and "session_id" not in source


# ---------------------------------------------------------------------------
# Local mode is unchanged
# ---------------------------------------------------------------------------

def test_turn_record_has_no_session_id_unless_given():
    assert "session_id" not in turn_record("q", RAGResponse(text="t"), "repo")
    assert turn_record("q", RAGResponse(text="t"), "repo", "sid")["session_id"] == "sid"


def test_local_mode_has_no_quota_caps_or_session_checks(tmp_path, monkeypatch):
    main = _load_main(monkeypatch, tmp_path, demo_env=None)
    assert main.DEMO_MODE is False
    names = {m.cls.__name__ for m in main.app.user_middleware}
    assert not names & {"DemoLimitMiddleware", "DemoBodyCapMiddleware", "DemoAuthMiddleware"}
    client = _client(main)
    for _ in range(8):                                       # beyond every demo per-minute cap
        assert client.post("/rag/answer", json={"question": "q" * 900}).status_code == 200
    big = {"question": "x", "pad": "p" * 40000}
    assert client.post("/rag/answer", json=big).status_code == 200
    turn_id = main.turns.put({"repo_id": "r", "claims": []})  # no session needed locally
    assert client.get(f"/turns/{turn_id}").status_code == 200
    assert demo_limits.demo_audio_cap(receiver.MAX_UPLOAD_BYTES) == 25 * 1024 * 1024
