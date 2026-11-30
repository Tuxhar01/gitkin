# Phase 8 / task 44: Validation_Tool is manual; the engine makes no network call at construction.
# Validates: Requirements 38.1, 38.2, 38.5

from __future__ import annotations

import fnmatch
import logging
import socket
import sys
import types
from pathlib import Path

import pytest

from rag import fallback_check
from rag.engine import RAG_Engine
from tests.phase2_support import alpha_commits, build_and_ingest, engine_settings, make_store, patch_embeddings
from tools import validate_fallback


def test_tool_is_not_a_pytest_module():
    name = Path(validate_fallback.__file__).name
    assert not fnmatch.fnmatch(name, "test_*.py") and not fnmatch.fnmatch(name, "*_test.py")


def test_normalize_and_candidates():
    assert fallback_check.normalize_model_id("models/gemini-2.5-flash") == "gemini-2.5-flash"
    assert fallback_check.is_listed("gemini-2.5-flash", ["gemini-2.5-flash"])
    ids = [f"models/x-{i}" for i in range(20)] + ["models/gemini-2.5-flash", "models/text-embedding-004"]
    assert validate_fallback.candidate_ids(ids) == ["models/gemini-2.5-flash"]
    assert len(validate_fallback.fixture_commits()) <= 3


def test_missing_settings_exit_2(monkeypatch, capsys):
    s = types.SimpleNamespace(fallback_missing=["LLM_FALLBACK_MODEL"])
    monkeypatch.setattr(validate_fallback, "Settings", lambda: s)
    assert validate_fallback.main() == 2
    assert "LLM_FALLBACK_MODEL" in capsys.readouterr().out


def _fallback_settings(tmp_path):
    s = engine_settings(tmp_path)
    s.llm_fallback_api_key, s.llm_fallback_base_url, s.llm_fallback_model = "k-secret", "https://f.example.test/v1", "m1"
    s.fallback_missing, s.fallback_enabled = [], True
    return s


def test_engine_construction_makes_no_network_call(tmp_path, monkeypatch, caplog):
    patch_embeddings(monkeypatch)
    _, _, col = build_and_ingest(make_store(tmp_path), tmp_path, "alpha", alpha_commits())
    monkeypatch.delenv(fallback_check.CHECK_FLAG_ENV, raising=False)

    def no_net(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", no_net)
    monkeypatch.setattr(fallback_check.openai, "OpenAI", no_net)
    RAG_Engine(_fallback_settings(tmp_path), col)  # real AsyncOpenAI clients are built but never called


def test_flagged_startup_warning_for_unlisted_model(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(fallback_check.CHECK_FLAG_ENV, "1")
    models = types.SimpleNamespace(list=lambda: [types.SimpleNamespace(id="models/other-model")])
    monkeypatch.setattr(fallback_check.openai, "OpenAI", lambda **kw: types.SimpleNamespace(models=models))
    with caplog.at_level(logging.WARNING, logger="rag.fallback_check"):
        fallback_check.warn_if_unlisted(_fallback_settings(tmp_path))
    assert any("not listed" in r.getMessage() for r in caplog.records)
    assert "k-secret" not in caplog.text


def test_model_flag_overrides_in_memory_only(monkeypatch, capsys):
    s = types.SimpleNamespace(fallback_missing=[], llm_fallback_api_key="k-secret",
                              llm_fallback_base_url="https://f.example.test/v1", llm_fallback_model="configured-model")
    monkeypatch.setattr(validate_fallback, "Settings", lambda: s)
    monkeypatch.setattr(validate_fallback, "list_model_ids", lambda client: ["other-model"])
    assert validate_fallback.main(["--model", "override-model"]) == 1
    out = capsys.readouterr().out
    assert "override-model" in out and "configured-model" not in out
    assert s.llm_fallback_model == "configured-model"
