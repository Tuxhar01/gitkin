# Phase 17 task 105: the test-only fake LLM hook is gated, and verify_hosted refuses to run without a password.
# No network and no provider calls.

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from demo import fake_llm

ROOT = Path(__file__).resolve().parents[2]
SHA = "a" * 40
MESSAGES = [{"role": "user", "content":
             f"<<<EVIDENCE n1 sha={SHA}>>>\nAuthor: x\nDate: d\nFiles: f\nMessage: remove the fallback signer\nDiff:\n+x\n<<<END n1>>>\nQuestion: q"}]


@pytest.mark.parametrize("env,expected", [
    ({}, False),
    ({"DEMO_FAKE_LLM": "0"}, False),
    ({"DEMO_FAKE_LLM": "1"}, True),
    ({"DEMO_FAKE_LLM": "1", "RENDER": "true"}, False),   # never active on Render
])
def test_fake_llm_gate(env, expected):
    assert fake_llm.fake_llm_enabled(env) is expected


def test_fake_client_quotes_the_first_commit_subject():
    out = asyncio.run(fake_llm.FakeClient().chat.completions.create(messages=MESSAGES))
    data = json.loads(out.choices[0].message.content)
    assert data["claims"][0]["commits"] == [SHA] and data["claims"][0]["quote"] == "remove the fallback signer"


def test_fake_client_without_evidence_says_unknown():
    out = asyncio.run(fake_llm.FakeClient().chat.completions.create(messages=[{"role": "user", "content": "q"}]))
    assert json.loads(out.choices[0].message.content)["status"] == "unknown"


def test_render_yaml_never_sets_the_fake_hook():
    assert "DEMO_FAKE_LLM" not in (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "DEMO_FAKE_LLM" not in (ROOT / "Dockerfile").read_text(encoding="utf-8")


def test_verify_hosted_needs_the_password_variable():
    import os
    env = {k: v for k, v in os.environ.items() if k != "GITKIN_DEMO_PASSWORD"}
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "verify_hosted.py"), "http://127.0.0.1:9"],
                       env=env, capture_output=True, text=True, timeout=30)
    assert p.returncode == 2 and "GITKIN_DEMO_PASSWORD" in p.stderr


def test_verify_hosted_unauthenticated_only_does_not_need_the_password():
    import os
    env = {k: v for k, v in os.environ.items() if k != "GITKIN_DEMO_PASSWORD"}
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "verify_hosted.py"), "http://127.0.0.1:9",
                        "--unauthenticated-only", "--timeout", "3"],
                       env=env, capture_output=True, text=True, timeout=30)
    # unreachable host: the checks run and fail (exit 1); it is not the missing-password exit 2
    assert p.returncode == 1 and "GITKIN_DEMO_PASSWORD" not in p.stderr and "unauthenticated" in p.stdout
