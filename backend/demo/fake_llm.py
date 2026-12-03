# backend/demo/fake_llm.py - TEST-ONLY stand-in for the chat providers (Gate A/C native runs, task 105)
#
# Active only when DEMO_FAKE_LLM=1 AND the process is not on Render (Render sets RENDER). It is never set
# in render.yaml, the Dockerfile or DEPLOY_RENDER.md. It replaces the provider client with a local stub
# that answers from the evidence in the prompt, so retrieval, embeddings, the verifier and every demo
# guard run for real while no provider is called and no quota is spent.

from __future__ import annotations

import asyncio
import json
import os
import re
from types import SimpleNamespace

ENV_FLAG = "DEMO_FAKE_LLM"
_MARKER = re.compile(r"<<<EVIDENCE \S+ sha=([0-9a-f]{40})>>>\n(.*?)(?=\n<<<EVIDENCE |\n<<<END )", re.S)
_MESSAGE = re.compile(r"^Message: (.+)$", re.M)


def fake_llm_enabled(env: dict | None = None) -> bool:
    e = env if env is not None else os.environ
    return (e.get(ENV_FLAG) or "").strip() == "1" and not (e.get("RENDER") or "").strip()


def _reply(messages: list[dict]) -> str:
    """One documented claim quoting the first retrieved commit's subject, or an 'unknown' reply."""
    user = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
    for sha, body in _MARKER.findall(user):
        m = _MESSAGE.search(body)
        quote = (m.group(1).strip() if m else "")[:120]
        if len(quote) >= 12:
            return json.dumps({"status": "answered", "unknown": [], "claims": [
                {"text": "The commit message records this change.", "basis": "documented",
                 "commits": [sha], "quote": quote}]})
    return json.dumps({"status": "unknown", "claims": [], "unknown": ["The commits I was shown don't say."]})


class _Completions:
    async def create(self, **kwargs):
        try:
            delay = float(os.environ.get("DEMO_FAKE_LLM_DELAY_S") or 0)   # simulated provider latency
        except ValueError:
            delay = 0.0
        if delay > 0:
            await asyncio.sleep(min(delay, 10.0))
        content = _reply(kwargs.get("messages") or [])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                               usage=SimpleNamespace(prompt_tokens=0, completion_tokens=0, total_tokens=0))


class FakeClient:
    def __init__(self) -> None:
        self.chat = SimpleNamespace(completions=_Completions())


PROVIDER_IDS = ("groq_120b", "cf_120b", "groq_20b")


def engine_kwargs() -> dict:
    stub = FakeClient()
    return {"client": stub, "fallback_client": stub, "clients": {pid: stub for pid in PROVIDER_IDS}}
