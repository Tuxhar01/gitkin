# Unit tests for RAG engine
# Requirements: 3.6, 5.2

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from rag.citation import ValidationResult
from rag.engine import PersonaFileNotFoundError, RAG_Engine, RAGResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_settings(persona_path: str, openai_api_key: str = "test-key") -> MagicMock:
    """Return a MagicMock that satisfies Settings usage in RAG_Engine."""
    settings = MagicMock()
    settings.persona_prompt_path = persona_path
    settings.openai_api_key = openai_api_key
    settings.top_k = 5
    return settings


# ---------------------------------------------------------------------------
# Test 1: Missing persona.txt → startup failure (PersonaFileNotFoundError)
# Requirement 3.6: engine must fail fast when persona prompt is absent
# ---------------------------------------------------------------------------

def test_missing_persona_raises_on_init(tmp_path):
    """
    RAG_Engine.__init__ calls _load_persona, which must raise
    PersonaFileNotFoundError when persona_prompt_path does not exist.
    """
    missing_path = str(tmp_path / "nonexistent_persona.txt")
    settings = _make_settings(persona_path=missing_path)
    collection = MagicMock()

    with pytest.raises(PersonaFileNotFoundError):
        RAG_Engine(settings, collection)


# ---------------------------------------------------------------------------
# Test 2: Empty ChromaDB → fallback response, LLM never called
# Requirement 5.2: engine must return a graceful fallback when no commits
#                  have been ingested, without hitting the LLM or embeddings API
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_empty_chromadb_returns_fallback_without_llm(tmp_path):
    """
    When collection.count() == 0, answer() returns a RAGResponse with
    fallback=True containing "not yet been ingested", and must not call
    any OpenAI endpoint (embeddings or chat completions).
    """
    persona_file = tmp_path / "persona.txt"
    persona_file.write_text("You are a ghost developer.", encoding="utf-8")

    settings = _make_settings(persona_path=str(persona_file))

    # Collection reports empty
    collection = MagicMock()
    collection.count.return_value = 0

    # Build a fully-mocked async OpenAI client so we can spy on calls
    mock_openai_client = MagicMock()
    mock_openai_client.embeddings = MagicMock()
    mock_openai_client.embeddings.create = AsyncMock()
    mock_openai_client.chat = MagicMock()
    mock_openai_client.chat.completions = MagicMock()
    mock_openai_client.chat.completions.create = AsyncMock()

    with patch("rag.engine.openai.AsyncOpenAI", return_value=mock_openai_client):
        engine = RAG_Engine(settings, collection)
        response = await engine.answer("What changed last week?")

    assert response.fallback is True
    assert "not yet been ingested" in response.text

    mock_openai_client.embeddings.create.assert_not_called()
    mock_openai_client.chat.completions.create.assert_not_called()


# ---------------------------------------------------------------------------
# Test 3: Non-empty ChromaDB → LLM called once, correct RAGResponse returned
# Requirement 5.2: engine retrieves top-k commits, builds prompt, calls gpt-4o
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_nonempty_chromadb_calls_llm_with_top_k_records(tmp_path):
    """
    When collection.count() > 0:
      - the question is embedded locally by ChromaDB (query_texts), so the
        embeddings API is never called
      - chat.completions.create is called once with the retrieved commit context
      - RAGResponse(fallback=False) is returned with the LLM answer text
    """
    persona_file = tmp_path / "persona.txt"
    persona_file.write_text("You are a ghost developer.", encoding="utf-8")

    settings = _make_settings(persona_path=str(persona_file))
    settings.top_k = 5

    # Two fake commit SHAs that will appear in both the query result and
    # the mocked LLM response so citation validation passes.
    sha1 = "a" * 40
    sha2 = "b" * 40

    # Collection returns 2 commits from .query()
    collection = MagicMock()
    collection.count.return_value = 3
    collection.query.return_value = {
        "ids": [[sha1, sha2]],
        "metadatas": [
            [
                {
                    "author_name": "Alice",
                    "author_email": "alice@example.com",
                    "timestamp": "2024-01-01T00:00:00",
                    "message": "Initial commit",
                    "diff": "diff --git a/foo.py",
                    "file_paths": '["foo.py"]',
                },
                {
                    "author_name": "Bob",
                    "author_email": "bob@example.com",
                    "timestamp": "2024-01-02T00:00:00",
                    "message": "Fix bug",
                    "diff": "diff --git a/bar.py",
                    "file_paths": '["bar.py"]',
                },
            ]
        ],
    }

    # Embedding mock
    embed_data = MagicMock()
    embed_data.embedding = [0.1] * 1536
    embed_response = MagicMock()
    embed_response.data = [embed_data]

    # LLM response mock — cites sha1 so validation can be satisfied
    llm_message = MagicMock()
    llm_message.content = f"Alice fixed things. [SHA:{sha1}]"
    llm_choice = MagicMock()
    llm_choice.message = llm_message
    llm_response = MagicMock()
    llm_response.choices = [llm_choice]

    mock_openai_client = MagicMock()
    mock_openai_client.embeddings = MagicMock()
    mock_openai_client.embeddings.create = AsyncMock(return_value=embed_response)
    mock_openai_client.chat = MagicMock()
    mock_openai_client.chat.completions = MagicMock()
    mock_openai_client.chat.completions.create = AsyncMock(return_value=llm_response)

    valid_result = ValidationResult(valid=True, missing_shas=[])

    with (
        patch("rag.engine.openai.AsyncOpenAI", return_value=mock_openai_client),
        patch("rag.engine.validate_citations", return_value=valid_result),
    ):
        engine = RAG_Engine(settings, collection)
        response = await engine.answer("What did Alice do?")

    assert response.fallback is False
    assert "Alice fixed things" in response.text
    mock_openai_client.embeddings.create.assert_not_called()
    assert collection.query.call_args.kwargs["query_texts"] == ["What did Alice do?"]
    mock_openai_client.chat.completions.create.assert_called_once()
