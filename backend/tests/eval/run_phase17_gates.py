"""Phase 17 gates A, C and the real functional checks (task 105). MANUAL tool, never collected by pytest.

Run from backend/:  python -m tests.eval.run_phase17_gates --stages A,C,R

* A  security: fail-closed, tools/verify_hosted.py against a native serve:app with the test-only fake LLM,
     bundle and log secret scans.
* C  native resources: psutil RSS at 100 ms per phase with the fake LLM (DEMO_FAKE_LLM=1, simulated latency),
     real local MiniLM embeddings, real edge-tts. Native Windows process, no CPU cap, NOT a container.
* R  real functional checks: provider chain with real credentials, at most 4 questions and 1 voice round trip.

Credentials come from backend/.env through python-dotenv straight into the child environment and are never
printed or written. Results go to %TEMP%/gitkin_demo/gates/<stage>.json (no secrets).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import psutil
from dotenv import dotenv_values

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
DEMO_TMP = Path(tempfile.gettempdir()) / "gitkin_demo"
STORE, HOME = DEMO_TMP / "store", DEMO_TMP / "home"
OUT = DEMO_TMP / "gates"
DIST = ROOT / "frontend" / "dist"
SECRET_KEYS = ("GROQ_API_KEY", "CF_ACCOUNT_ID", "CF_API_TOKEN")
TEST_PASSWORD = "gate-" + secrets.token_urlsafe(18)
SESSION_SECRET = secrets.token_urlsafe(48)


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Sampler(threading.Thread):
    """RSS (process tree) every 100 ms, bucketed by the current phase label."""

    def __init__(self, pid: int) -> None:
        super().__init__(daemon=True)
        self.proc = psutil.Process(pid)
        self.phase = "start"
        self.stop = threading.Event()
        self.stats: dict[str, dict] = {}

    def _rss(self) -> int:
        total = 0
        for p in [self.proc, *self.proc.children(recursive=True)]:
            try:
                total += p.memory_info().rss
            except psutil.Error:
                pass
        return total

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                r = self._rss()
            except psutil.Error:
                break
            s = self.stats.setdefault(self.phase, {"peak": 0, "last": 0, "n": 0})
            s["peak"], s["last"], s["n"] = max(s["peak"], r), r, s["n"] + 1
            time.sleep(0.1)

    def set_phase(self, name: str) -> None:
        self.phase = name

    def table(self) -> dict:
        mb = lambda b: round(b / 1048576, 1)  # noqa: E731
        return {k: {"peak_mb": mb(v["peak"]), "end_mb": mb(v["last"]), "samples": v["n"]} for k, v in self.stats.items()}


class Server:
    def __init__(self, name: str, extra_env: dict, real_keys: bool = False, port: int | None = None) -> None:
        self.port = port or free_port()
        self.origin = f"http://localhost:{self.port}"
        self.log_path = OUT / f"{name}.server.log"
        env = {k: v for k, v in os.environ.items() if k not in SECRET_KEYS and not k.startswith(("DEMO_", "LLM_", "CF_"))}
        env.update({"USERPROFILE": str(HOME), "HOME": str(HOME), "PYTHONUNBUFFERED": "1",
                    "DEMO_MODE": "1", "DEMO_STORE_DIR": str(STORE), "DEMO_PUBLIC_ORIGIN": self.origin,
                    "DEMO_COOKIE_INSECURE": "1", "FRONTEND_DIST": str(DIST),
                    "LLM_ANSWER_CACHE": "0", "ANONYMIZED_TELEMETRY": "False"})
        env.update(extra_env)
        if real_keys:
            vals = dotenv_values(BACKEND / ".env")
            for k in SECRET_KEYS:
                if vals.get(k):
                    env[k] = vals[k]
        else:
            env.setdefault("GROQ_API_KEY", "not-a-real-key")
        self.env = env
        self.proc: subprocess.Popen | None = None
        self.sampler: Sampler | None = None

    def start(self) -> float:
        OUT.mkdir(parents=True, exist_ok=True)
        self.log = open(self.log_path, "wb")
        t0 = time.perf_counter()
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "serve:app", "--host", "127.0.0.1", "--port", str(self.port), "--workers", "1"],
            cwd=str(BACKEND), env=self.env, stdout=self.log, stderr=subprocess.STDOUT)
        self.sampler = Sampler(self.proc.pid)
        self.sampler.start()
        return t0

    def wait_ready(self, t0: float, timeout: float = 150.0, expect_ready: bool = True) -> float | None:
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server exited early with code {self.proc.returncode}")
            try:
                r = httpx.get(self.origin + "/api/healthz", timeout=2)
                if r.status_code == 200 or (not expect_ready and r.status_code == 503):
                    return time.perf_counter() - t0
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        return None

    def stop(self) -> int | None:
        if self.sampler:
            self.sampler.stop.set()
        code = None
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                code = self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True)
                code = self.proc.wait(timeout=10)
        if self.proc:
            for c in psutil.Process(os.getpid()).children(recursive=True):
                pass
        self.log.close()
        return code

    def log_text(self) -> str:
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def client(self) -> httpx.Client:
        c = httpx.Client(base_url=self.origin, timeout=90)
        r = c.post("/api/demo/login", json={"password": TEST_PASSWORD}, headers={"Origin": self.origin})
        assert r.status_code == 200, f"login failed {r.status_code}"
        return c


def port_free(port: int) -> bool:
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def base_env(**extra) -> dict:
    return {"DEMO_PASSWORD": TEST_PASSWORD, "DEMO_SESSION_SECRET": SESSION_SECRET, **extra}


def save(stage: str, data: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{stage}.json").write_text(json.dumps(data, indent=1), encoding="utf-8")


def run_verify(origin: str, extra_args: list[str]) -> dict:
    out_json = OUT / "verify.json"
    env = {**os.environ, "GITKIN_DEMO_PASSWORD": TEST_PASSWORD}
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "verify_hosted.py"), origin, "--json", str(out_json), *extra_args],
                       env=env, capture_output=True, text=True, timeout=300)
    data = json.loads(out_json.read_text(encoding="utf-8")) if out_json.exists() else {}
    assert TEST_PASSWORD not in p.stdout + p.stderr, "verify_hosted leaked the password"
    return {"exit_code": p.returncode, "stdout": p.stdout, **data}


def scan_text(text: str, needles: dict[str, str]) -> dict:
    return {name: (needle in text) for name, needle in needles.items() if needle}


def scan_bundle() -> dict:
    needles = ["gsk_", "AIza", "cfut_", "DEMO_PASSWORD", TEST_PASSWORD]
    hits = {n if n != TEST_PASSWORD else "<test password>": 0 for n in needles}
    files = 0
    for f in DIST.rglob("*"):
        if f.is_file():
            files += 1
            raw = f.read_bytes().decode("utf-8", "ignore")
            for n in needles:
                if n in raw:
                    hits[n if n != TEST_PASSWORD else "<test password>"] += 1
    return {"files_scanned": files, "hits": hits}


# ---------------------------------------------------------------------------
# Stage A
# ---------------------------------------------------------------------------

def stage_a() -> dict:
    res: dict = {}
    # fail-closed: no DEMO_PASSWORD
    s = Server("a_failclosed", {"DEMO_SESSION_SECRET": SESSION_SECRET, "DEMO_PASSWORD": ""})
    t0 = s.start()
    try:
        s.wait_ready(t0, 60, expect_ready=False)
        time.sleep(1.5)
        h = httpx.get(s.origin + "/api/healthz", timeout=5)
        rr = httpx.get(s.origin + "/api/repos", timeout=5)
        txt = s.log_text()
        res["fail_closed"] = {"healthz": h.status_code, "api_repos": rr.status_code,
                              "healthz_body": h.json(), "log_mentions_password_value": TEST_PASSWORD in txt}
    finally:
        s.stop()
    # verify_hosted against a native server with the test-only fake LLM
    s = Server("a_main", base_env(DEMO_FAKE_LLM="1"))
    t0 = s.start()
    try:
        s.wait_ready(t0)
        v = run_verify(s.origin, ["--real-questions", "0"])
        res["verify_hosted"] = {k: v[k] for k in ("exit_code", "checks", "stdout") if k in v}
        # a second run: the login throttle and the quota are per process, so only the exit code matters here
    finally:
        s.stop()
    log = s.log_text()
    keys = {k: dotenv_values(BACKEND / ".env").get(k) or "" for k in SECRET_KEYS}
    needles = {"password": TEST_PASSWORD, "session_secret": SESSION_SECRET, "cookie_name_with_value": "gitkin_demo=",
               **{f"{k}_value": v for k, v in keys.items() if len(v) >= 8}, "gsk_": "gsk_", "AIza": "AIza", "cfut_": "cfut_"}
    res["log_scan"] = {"bytes": len(log), "found": scan_text(log, needles),
                       "token_shaped_strings": len(re.findall(r"[A-Za-z0-9_-]{24,}\.[A-Za-z0-9_-]{40,}", log))}
    res["bundle_scan"] = scan_bundle()
    res["server_log_lines_llm_call"] = len(re.findall(r"llm_call", log))
    save("A", res)
    return res


# ---------------------------------------------------------------------------
# Stage C
# ---------------------------------------------------------------------------

LOREM = ("The history of this repository records how signing and serialisation changed over time. "
         "Each commit explains one small step, and the Kin reads them in order. ")


def stage_c() -> dict:
    res: dict = {"label": "native Windows process, no CPU cap, not a container; fake LLM with 1.5 s simulated latency; "
                          "real local MiniLM embeddings and real edge-tts"}
    s = Server("c_mock", base_env(DEMO_FAKE_LLM="1", DEMO_FAKE_LLM_DELAY_S="1.5", LLM_PROVIDERS="",
                                  DEMO_Q_PER_MIN="1000", DEMO_Q_PER_DAY="1000", DEMO_GLOBAL_Q_PER_DAY="5000",
                                  DEMO_TTS_PER_MIN="1000", DEMO_TTS_PER_DAY="1000", DEMO_GLOBAL_TTS_PER_DAY="5000"))
    t0 = s.start()
    smp = s.sampler
    try:
        smp.set_phase("1 start to ready")
        ready = s.wait_ready(t0)
        res["start_to_ready_s"] = round(ready, 1) if ready else None
        smp.set_phase("2 idle 10 s")
        time.sleep(10)
        c = s.client()
        o = {"Origin": s.origin}
        smp.set_phase("3 first query")
        t = time.perf_counter()
        r = c.post("/api/rag/answer", json={"question": "Why was the default SHA-512 fallback signer removed?"}, headers=o)
        res["first_query"] = {"http": r.status_code, "status": r.json().get("status"), "cited": len(r.json().get("cited_shas") or []),
                              "latency_s": round(time.perf_counter() - t, 2)}
        smp.set_phase("4 ten sequential queries")
        lat, codes = [], []
        qs = ["What did the commit that made Serializer generic change?", "How did the fallback signer evolve?",
              "What was deprecated about jws?", "What changed when simplejson was removed?", "Who added fallback signers?",
              "What did the timed serializer fallback do?", "What does the changelog entry for generic serializer say?",
              "Why was deprecated code removed?", "What did Signer accept as secret keys?", "What was the first commit?"]
        for q in qs:
            t = time.perf_counter()
            rr = c.post("/api/rag/answer", json={"question": q}, headers=o)
            lat.append(round(time.perf_counter() - t, 2))
            codes.append(rr.status_code)
        res["ten_sequential"] = {"codes": codes, "latency_s": lat}
        smp.set_phase("5 three concurrent queries")
        clients = [s.client() for _ in range(3)]

        def ask(cl):
            t = time.perf_counter()
            x = cl.post("/api/rag/answer", json={"question": "What did the commit that made Serializer generic change?"}, headers=o)
            return {"http": x.status_code, "latency_s": round(time.perf_counter() - t, 2), "retry_after": x.headers.get("retry-after")}

        with ThreadPoolExecutor(3) as ex:
            res["three_concurrent"] = list(ex.map(ask, clients))
        smp.set_phase("6 TTS stream ~1000 chars")
        text = (LOREM * 12)[:1000]
        t = time.perf_counter()
        total, first = 0, None
        try:
            with c.stream("GET", "/api/tts/stream", params={"text": text}) as x:
                for chunk in x.iter_bytes():
                    if first is None:
                        first = time.perf_counter() - t
                    total += len(chunk)
                status = x.status_code
            res["tts"] = {"http": status, "chars": len(text), "bytes": total, "first_byte_s": round(first or 0, 2),
                          "total_s": round(time.perf_counter() - t, 2)}
        except httpx.HTTPError as exc:
            res["tts"] = {"error": type(exc).__name__}
        smp.set_phase("7 idle after load 5 s")
        time.sleep(5)
    finally:
        res["rss"] = smp.table()
        res["exit_code"] = s.stop()
    res["rss_peak_overall_mb"] = max(v["peak_mb"] for v in res["rss"].values())
    res["target_mb"] = 450
    save("C", res)
    return res


# ---------------------------------------------------------------------------
# Stage R (real inference)
# ---------------------------------------------------------------------------

QUESTIONS = {
    "multi_commit": "How did the fallback signer feature evolve over time?",
    "basic_2": "What did the commit that made Serializer generic change?",
    "insufficient": "Which cloud provider hosts the project's production database?",
}
VOICE_QUESTION = "What did the deprecation of jws change?"


def make_webm(text: str, dest: Path) -> bytes:
    import edge_tts
    mp3 = dest / "q.mp3"
    asyncio.run(edge_tts.Communicate(text, "en-GB-RyanNeural").save(str(mp3)))
    webm = dest / "q.webm"
    ff = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(mp3), "-c:a", "libopus", "-ar", "16000", "-ac", "1", str(webm)],
                   check=True, timeout=60)
    return webm.read_bytes()


def stage_r() -> dict:
    res: dict = {"label": "real providers (chain groq_120b, cf_120b, groq_20b); native Windows process, no CPU cap"}
    s = Server("r_real", base_env(LLM_PROVIDERS="groq_120b,cf_120b,groq_20b", LLM_ANSWER_CACHE="0"), real_keys=True)
    t0 = s.start()
    smp = s.sampler
    try:
        smp.set_phase("1 start to ready")
        res["start_to_ready_s"] = round(s.wait_ready(t0) or -1, 1)
        smp.set_phase("2 verify_hosted (1 real question + probes, no burst)")
        v = run_verify(s.origin, ["--real-questions", "1", "--skip-quota-burst", "--timeout", "90"])
        res["verify_hosted"] = {k: v[k] for k in ("exit_code", "checks", "questions", "stdout") if k in v}
        c = s.client()
        o = {"Origin": s.origin}
        repo = c.get("/api/demo/status").json()["repo"]
        res["questions"] = []
        for key, q in QUESTIONS.items():
            smp.set_phase(f"3 real question {key}")
            t = time.perf_counter()
            r = c.post("/api/rag/answer", json={"question": q}, headers=o)
            dt = time.perf_counter() - t
            b = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            cited = b.get("cited_shas") or []
            found = [c.get(f"/api/repos/{repo['repo_id']}/commits/{x}").status_code == 200 for x in cited]
            res["questions"].append({"key": key, "http": r.status_code, "status": b.get("status"), "claims": len(b.get("claims") or []),
                                     "dropped": len(b.get("dropped") or []), "cited_shas": cited, "in_demo_repo": found,
                                     "unknowns": len(b.get("unknowns") or []), "latency_s": round(dt, 1),
                                     "retrieved": len(b.get("retrieved_shas") or [])})
        smp.set_phase("4 voice round trip")
        tmp = Path(tempfile.mkdtemp(prefix="gk_voice_"))
        try:
            webm = make_webm(VOICE_QUESTION, tmp)
        finally:
            pass
        t = time.perf_counter()
        total, first = 0, None
        with c.stream("POST", "/api/audio/transcribe", files={"file": ("q.webm", webm, "audio/webm")}, headers=o) as x:
            hdr = {k.lower(): v for k, v in x.headers.items()}
            for chunk in x.iter_bytes():
                if first is None:
                    first = time.perf_counter() - t
                total += len(chunk)
            status = x.status_code
        shutil.rmtree(tmp, ignore_errors=True)
        turn = c.get(f"/api/turns/{hdr['x-turn-id']}").json() if "x-turn-id" in hdr else {}
        cited = [x_ for cl in turn.get("claims", []) for x_ in cl.get("commits", [])]
        cited = list(dict.fromkeys(cited))
        from urllib.parse import unquote
        res["voice"] = {"http": status, "webm_bytes": len(webm), "tts_bytes": total, "first_byte_s": round(first or 0, 1),
                        "total_s": round(time.perf_counter() - t, 1), "answer_status": hdr.get("x-answer-status"),
                        "transcript_matches": VOICE_QUESTION.lower().rstrip("?") in unquote(hdr.get("x-transcript", "")).lower(),
                        "claims": len(turn.get("claims", [])), "cited_shas": cited,
                        "in_demo_repo": [c.get(f"/api/repos/{repo['repo_id']}/commits/{x_}").status_code == 200 for x_ in cited]}
        smp.set_phase("5 idle after")
        time.sleep(3)
    finally:
        res["rss"] = smp.table()
        res["exit_code"] = s.stop()
    log = s.log_text()
    calls = re.findall(r"llm_call provider=(\S+) model=(\S+) latency_ms=(\d+) fallback_reason=(\S+) outcome=(\S+)", log)
    res["llm_calls"] = [{"provider": a, "model": b_, "latency_ms": int(c_), "fallback_reason": d, "outcome": e} for a, b_, c_, d, e in calls]
    res["llm_chain_lines"] = re.findall(r"llm_chain outcome=(\S+) attempts=(\d+) elapsed_ms=(\d+) providers=(\S+)", log)
    keys = {k: dotenv_values(BACKEND / ".env").get(k) or "" for k in SECRET_KEYS}
    res["log_scan"] = scan_text(log, {"password": TEST_PASSWORD, "session_secret": SESSION_SECRET, "gitkin_demo=": "gitkin_demo=",
                                      **{k: v for k, v in keys.items() if len(v) >= 8}})
    res["port_released"] = port_free(s.port)
    save("R", res)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", default="A,C,R")
    args = ap.parse_args()
    for st in args.stages.split(","):
        out = {"A": stage_a, "C": stage_c, "R": stage_r}[st.strip().upper()]()
        print(f"stage {st} done: keys {sorted(out)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
