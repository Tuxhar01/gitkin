#!/usr/bin/env python
"""Gate D / Gate A hosted verifier for the GitKin demo (Requirement 108.6).

    set GITKIN_DEMO_PASSWORD=...        (PowerShell: $env:GITKIN_DEMO_PASSWORD = "...")
    python tools/verify_hosted.py https://<name>.onrender.com [--real-questions N] [--skip-quota-burst]
                                  [--json out.json]
    python tools/verify_hosted.py https://<name>.onrender.com --unauthenticated-only   (no password needed)

Runs security probes (every one must be refused), functional checks, and optionally N real questions.
Exits 0 only when every check passed. The password and cookies are never printed or written.
Needs httpx (already in backend/requirements.txt).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from urllib.parse import urlsplit

import httpx

ENV_PASSWORD = "GITKIN_DEMO_PASSWORD"
SHA_FOREIGN = "a" * 40
REPO_FOREIGN = "0123456789abcdef"
DEFAULT_QUESTIONS = [
    "Why was the default SHA-512 fallback signer removed?",
    "What did the commit that made Serializer generic change?",
]


class Report:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""), flush=True)
        return bool(ok)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.rows if not r["ok"])


def _origin(base: str) -> str:
    p = urlsplit(base)
    return f"{p.scheme}://{p.netloc}"


class Site:
    def __init__(self, base: str, timeout: float) -> None:
        self.base = base.rstrip("/")
        self.origin = _origin(self.base)
        self.timeout = timeout

    def client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base, timeout=self.timeout, follow_redirects=False)

    def login(self, c: httpx.Client, password: str) -> httpx.Response:
        return c.post("/api/demo/login", json={"password": password}, headers={"Origin": self.origin})


def _json(r: httpx.Response) -> dict:
    try:
        v = r.json()
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def run_probes(site: Site, password: str, rep: Report, skip_burst: bool, known_turn: tuple | None = None) -> None:
    o = {"Origin": site.origin}
    anon = site.client()

    # 1. every protected route without a cookie -> 401 (Origin is correct, so the session check decides)
    protected = [
        ("GET", "/api/repos", None), ("POST", "/api/rag/answer", {"question": "x"}),
        ("POST", "/api/audio/stt", None), ("POST", "/api/audio/transcribe", None),
        ("GET", "/api/tts/stream?text=hi", None), ("POST", "/api/tts/stream", {"text": "hi"}),
        ("GET", "/api/turns/0123456789abcdef", None), ("GET", f"/api/repos/{REPO_FOREIGN}/commits/{SHA_FOREIGN}", None),
        ("POST", "/api/ingest", {"repo_path": "C:\\x"}), ("DELETE", f"/api/repos/{REPO_FOREIGN}", None),
        ("GET", "/api/nope", None),
    ]
    for method, path, body in protected:
        r = anon.request(method, path, headers=o, json=body) if body is not None else anon.request(method, path, headers=o)
        rep.check(f"no cookie: {method} {path.split('?')[0]} -> 401", r.status_code == 401, f"got {r.status_code}")

    # 2. wrong password (one attempt only: the login throttle allows 5 failures per 15 minutes)
    r = site.login(anon, "definitely-not-the-password-" + str(int(time.time())))
    rep.check("wrong password -> 401", r.status_code == 401 and "set-cookie" not in r.headers, f"got {r.status_code}")

    # sessions A and B
    a, b = site.client(), site.client()
    ra, rb = site.login(a, password), site.login(b, password)
    if not rep.check("login with the real password -> 200 (two sessions)", ra.status_code == 200 and rb.status_code == 200,
                     f"got {ra.status_code}/{rb.status_code}"):
        return
    rep.check("session cookie is HttpOnly", "httponly" in ra.headers.get("set-cookie", "").lower())

    # 3. Origin mismatch on a state-changing request, with a valid cookie
    r = a.post("/api/rag/answer", json={"question": "x"}, headers={"Origin": "https://evil.example"})
    rep.check("Origin mismatch on POST -> 403", r.status_code == 403, f"got {r.status_code}")
    r = a.post("/api/rag/answer", json={"question": "x"})
    rep.check("POST without Origin or Referer -> 403", r.status_code == 403, f"got {r.status_code}")

    # 4. disabled actions and the repo allow-list
    r = a.post("/api/ingest", json={"repo_path": "C:\\x"}, headers=o)
    rep.check("POST /api/ingest -> 403", r.status_code == 403, f"got {r.status_code}")
    r = a.delete("/api/repos/x", headers=o)
    rep.check("DELETE /api/repos/x -> 403", r.status_code == 403, f"got {r.status_code}")
    r = a.get(f"/api/repos/{REPO_FOREIGN}/commits/{SHA_FOREIGN}")
    rep.check("foreign repo_id commit lookup -> 404", r.status_code == 404, f"got {r.status_code}")
    r = a.post("/api/rag/answer", json={"question": "What is this?", "repo_id": REPO_FOREIGN}, headers=o)
    rep.check("foreign repo_id question -> 404", r.status_code == 404, f"got {r.status_code}")
    r = a.get("/api/repos")
    repos = _json(r).get("repos", [])
    rep.check("/api/repos lists only the demo repo, no path field", r.status_code == 200 and len(repos) == 1
              and all("path" not in x for x in repos), f"got {r.status_code}, {len(repos)} repo(s)")

    # 5. size and length caps (all refused before any quota or provider is touched)
    r = a.post("/api/audio/stt", files={"file": ("a.webm", b"\x1a\x45\xdf\xa3" + b"\0" * (2 * 1024 * 1024 + 200 * 1024), "audio/webm")}, headers=o)
    rep.check("oversized audio -> 413", r.status_code == 413, f"got {r.status_code}")
    r = a.post("/api/rag/answer", content=json.dumps({"question": "x", "pad": "y" * 20000}), headers={**o, "Content-Type": "application/json"})
    rep.check("oversized JSON body -> 413", r.status_code == 413, f"got {r.status_code}")
    r = a.post("/api/rag/answer", json={"question": "q" * 600}, headers=o)
    rep.check("over-long question -> 413", r.status_code == 413, f"got {r.status_code}")
    r = a.get("/api/tts/stream", params={"text": "t" * 2000})
    rep.check("over-long TTS text -> 413", r.status_code == 413, f"got {r.status_code}")

    # 6. unknown /api path is JSON, never HTML
    r = a.get("/api/nope")
    rep.check("/api/nope -> JSON 404", r.status_code == 404 and "json" in r.headers.get("content-type", "").lower()
              and "<html" not in r.text.lower(), f"got {r.status_code} {r.headers.get('content-type', '')}")

    # 7. quota burst with spoofed X-Forwarded-For (spends quota unless --skip-quota-burst)
    turn_id, turn_owner = None, None
    if known_turn:
        turn_id, turn_owner = known_turn
    if skip_burst:
        rep.check("X-Forwarded-For spoof burst", True, "SKIPPED (--skip-quota-burst)")
    else:
        c = site.client()
        site.login(c, password)
        codes = []
        for i in range(6):
            r = c.post("/api/rag/answer", json={"question": "What did the first commit do?"},
                       headers={**o, "X-Forwarded-For": f"203.0.113.{10 + i}, 198.51.100.{i}"})
            codes.append(r.status_code)
            if r.status_code == 200 and turn_id is None:
                turn_id = _json(r).get("turn_id")
            if r.status_code == 429:
                rep.check("429 carries Retry-After", bool(r.headers.get("retry-after")), "")
        rep.check("6 quick questions with different X-Forwarded-For: the 6th is 429",
                  codes[-1] == 429 and codes[:5].count(429) == 0, f"codes {codes}")
        if turn_id and turn_owner is None:
            turn_owner = c
    if turn_id and turn_owner is not None:
        r = turn_owner.get(f"/api/turns/{turn_id}")
        rep.check("owner session reads its own turn -> 200", r.status_code == 200, f"got {r.status_code}")
        r = b.get(f"/api/turns/{turn_id}")
        rep.check("another session reads that turn -> 404", r.status_code == 404, f"got {r.status_code}")
    else:
        rep.check("cross-session turn probe", False, "no answered turn available to probe")


def functional(site: Site, password: str, rep: Report) -> None:
    r = httpx.get(site.base + "/api/healthz", timeout=site.timeout)
    rep.check("healthz ready", r.status_code == 200 and _json(r).get("ready") is True, f"got {r.status_code}")
    c = site.client()
    r = c.get("/api/demo/status")
    rep.check("status demo:true", r.status_code == 200 and _json(r).get("demo") is True, f"got {r.status_code}")
    site.login(c, password)
    st = _json(c.get("/api/demo/status"))
    repo = st.get("repo") or {}
    rep.check("status authenticated with a demo repo summary", st.get("authenticated") is True and bool(repo.get("repo_id")))


def run_unauthenticated(site: Site, rep: Report) -> None:
    """Probes that need no password and spend no quota. Sends exactly one wrong-password login."""
    o = {"Origin": site.origin}
    anon = site.client()
    r = anon.get("/api/healthz")
    rep.check("healthz ready", r.status_code == 200 and _json(r).get("ready") is True, f"got {r.status_code}")
    r = anon.get("/api/demo/status")
    st = _json(r)
    rep.check("status demo:true, authenticated:false, ready:true, no repo details",
              r.status_code == 200 and st.get("demo") is True and st.get("authenticated") is False
              and st.get("ready") is True and not st.get("repo"), f"got {r.status_code}")
    protected = [
        ("GET", "/api/repos", None), ("POST", "/api/rag/answer", {"question": "x"}),
        ("POST", "/api/audio/stt", None), ("POST", "/api/audio/transcribe", None),
        ("GET", "/api/tts/stream?text=hi", None), ("POST", "/api/tts/stream", {"text": "hi"}),
        ("GET", "/api/turns/0123456789abcdef", None), ("GET", f"/api/repos/{REPO_FOREIGN}/commits/{SHA_FOREIGN}", None),
        ("POST", "/api/ingest", {"repo_path": "C:\\x"}), ("DELETE", f"/api/repos/{REPO_FOREIGN}", None),
        ("GET", "/api/nope", None),
    ]
    for method, path, body in protected:
        r = anon.request(method, path, headers=o, json=body) if body is not None else anon.request(method, path, headers=o)
        rep.check(f"no cookie: {method} {path.split('?')[0]} -> 401", r.status_code == 401, f"got {r.status_code}")
    r = site.login(anon, "definitely-not-the-password-" + str(int(time.time())))
    rep.check("wrong password -> 401 (single attempt)", r.status_code == 401 and "set-cookie" not in r.headers,
              f"got {r.status_code}")
    r = anon.post("/api/rag/answer", json={"question": "x"}, headers={"Origin": "https://evil.example"})
    rep.check("Origin mismatch on POST -> 403", r.status_code == 403, f"got {r.status_code}")
    r = anon.get("/")
    rep.check("SPA root returns HTML", r.status_code == 200 and "text/html" in r.headers.get("content-type", "").lower(),
              f"got {r.status_code}")


def real_questions(site: Site, password: str, rep: Report, n_questions: int,
                   questions: list[str]) -> tuple[list[dict], tuple | None]:
    """Ask N real questions in one session. Returns (results, (turn_id, client) of the first answered turn)."""
    c = site.client()
    site.login(c, password)
    repo = _json(c.get("/api/demo/status")).get("repo") or {}
    results: list[dict] = []
    known: tuple | None = None
    for i in range(n_questions):
        q = questions[i % len(questions)]
        t0 = time.perf_counter()
        r = c.post("/api/rag/answer", json={"question": q}, headers={"Origin": site.origin}, timeout=max(site.timeout, 90))
        dt = time.perf_counter() - t0
        body = _json(r)
        cited = body.get("cited_shas") or []
        ok_shas = []
        for sha in cited:
            rr = c.get(f"/api/repos/{repo.get('repo_id')}/commits/{sha}")
            ok_shas.append(rr.status_code == 200)
        good = (r.status_code == 200 and body.get("status") in ("answered", "partial") and bool(cited)
                and all(ok_shas) and bool(body.get("claims")))
        rep.check(f"real question {i + 1}: verified citation(s) from the demo repo", good,
                  f"http {r.status_code}, status {body.get('status')}, {len(cited)} cited, {sum(ok_shas)} found, {dt:.1f}s")
        results.append({"http": r.status_code, "status": body.get("status"), "cited": len(cited),
                        "cited_shas": cited, "found_in_demo_repo": sum(ok_shas), "claims": len(body.get("claims") or []),
                        "dropped": len(body.get("dropped") or []), "latency_s": round(dt, 1)})
        if known is None and r.status_code == 200 and body.get("turn_id"):
            known = (body["turn_id"], c)
    return results, known


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("url", help="base URL, for example https://gitkin-demo.onrender.com")
    ap.add_argument("--real-questions", type=int, default=0, metavar="N", help="ask N real questions (spends quota)")
    ap.add_argument("--skip-quota-burst", action="store_true", help="skip the 6-question burst (use on a real deployment)")
    ap.add_argument("--unauthenticated-only", action="store_true",
                    help="run only the checks that need no password and no quota (no env variable needed)")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--json", metavar="PATH", help="write the check list (no secrets) to this file")
    args = ap.parse_args(argv)

    password = os.environ.get(ENV_PASSWORD, "")
    if args.unauthenticated_only:
        site = Site(args.url, args.timeout)
        rep = Report()
        print(f"Verifying {site.origin} (unauthenticated checks only)")
        try:
            run_unauthenticated(site, rep)
        except httpx.HTTPError as exc:
            rep.check("network", False, type(exc).__name__)
        print(f"\n{len(rep.rows) - rep.failed}/{len(rep.rows)} checks passed")
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump({"url_origin": site.origin, "checks": rep.rows, "questions": []}, fh, indent=1)
        return 1 if rep.failed else 0
    if not password:
        print(f"{ENV_PASSWORD} is not set.", file=sys.stderr)
        return 2
    site = Site(args.url, args.timeout)
    rep = Report()
    print(f"Verifying {site.origin} (password read from {ENV_PASSWORD}; never printed)")
    qres: list[dict] = []
    try:
        functional(site, password, rep)
        known = None
        if args.real_questions > 0:
            qres, known = real_questions(site, password, rep, args.real_questions, DEFAULT_QUESTIONS)
        run_probes(site, password, rep, args.skip_quota_burst, known)
    except httpx.HTTPError as exc:
        rep.check("network", False, type(exc).__name__)
    print(f"\n{len(rep.rows) - rep.failed}/{len(rep.rows)} checks passed")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"url_origin": site.origin, "checks": rep.rows, "questions": qres}, fh, indent=1)
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
