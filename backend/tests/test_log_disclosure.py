# httpx/httpcore request lines carry provider URLs (the Cloudflare URL contains the account ID).
# Importing the app must keep them below INFO. Offline.

from __future__ import annotations

import importlib
import logging

import audio.receiver as receiver
import tts.router as tts_router
from tests.phase2_support import patch_embeddings


def test_httpx_and_httpcore_do_not_log_request_lines(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "log_store"))
    patch_embeddings(monkeypatch)
    names = ("httpx", "httpcore", "httpx2", "httpcore2")   # openai 3.x logs through httpx2
    for name in names:
        logging.getLogger(name).setLevel(logging.NOTSET)
    import main
    try:
        importlib.reload(main)
        for name in names:
            assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING
    finally:
        receiver.set_engine_resolver(None)
        receiver.set_turn_store(None)
        receiver.set_tts_service(None)  # type: ignore[arg-type]
        tts_router.set_tts_service(None)  # type: ignore[arg-type]
