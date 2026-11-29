# FastAPI app metadata carries the GitKin branding. No network; embeddings are patched.

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

import audio.receiver as receiver
import tts.router as tts_router
from tests.phase2_support import patch_embeddings

EXPECTED_TITLE = "GitKin"
EXPECTED_DESCRIPTION = (
    "GitKin: Your codebase. Your companion. Ask a repository's Git history questions "
    "by voice or text and get answers backed by verified commit evidence."
)


@pytest.fixture()
def main_module(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(tmp_path / "meta_store"))
    patch_embeddings(monkeypatch)
    import main
    main = importlib.reload(main)
    try:
        yield main
    finally:
        receiver.set_engine_resolver(None)
        receiver.set_turn_store(None)
        receiver.set_tts_service(None)  # type: ignore[arg-type]
        tts_router.set_tts_service(None)  # type: ignore[arg-type]


def test_app_title_and_description(main_module):
    assert main_module.app.title == EXPECTED_TITLE
    assert main_module.app.description == EXPECTED_DESCRIPTION
    assert "Your codebase. Your companion." in main_module.app.description


def test_openapi_reports_gitkin_metadata(main_module):
    spec = TestClient(main_module.app).get("/openapi.json").json()
    assert spec["info"]["title"] == EXPECTED_TITLE
    assert spec["info"]["description"] == EXPECTED_DESCRIPTION
    assert "necrocommit" not in spec["info"]["title"].lower()
