# backend/tools/validate_fallback.py - manual Validation_Tool for the LLM fallback model.
#
# Run from backend/:  python -m tools.validate_fallback
# Never collected or imported by pytest. Prints no key and no base URL. Never writes .env.
#
# Exit codes: 0 model listed and the verifier accepted at least one claim with a fixture SHA;
#             1 model not listed, smoke call failed, or no claim verified; 2 settings incomplete.

from __future__ import annotations

import argparse
import asyncio
import sys
import time

import openai

from config import Settings
from ingestion.models import CommitRecord
from rag.contract import parse_contract, verify
from rag.engine import RAG_Engine, _build_prompt, _verification_text
from rag.fallback_check import is_listed, list_model_ids
from rag.retrieval import parse_time
from security.injection import new_nonce

SMOKE_QUESTION = "Which database does the ledger use, and what did the later commit change?"
SHORT_LIST = 15
_NOT_CHAT = ("embed", "imagen", "veo", "tts", "aqa", "whisper", "image", "audio", "vision")


def fixture_commits() -> list[CommitRecord]:
    """Three in-memory commits; no repository or store is touched."""
    return [
        CommitRecord(
            sha="1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d", author_name="Alice Moss",
            author_email="alice@example.test", timestamp="2024-01-10T09:00:00+00:00",
            message="Use SQLite for ledger storage\n\nSQLite gives atomic transactions for transfers.",
            diff="+import sqlite3\n+DB_PATH = \"ledger.db\"\n", file_paths=["ledger/storage.py"]),
        CommitRecord(
            sha="2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e", author_name="Alice Moss",
            author_email="alice@example.test", timestamp="2024-01-12T09:00:00+00:00",
            message="Retry writes when the database is locked\n\nRetry up to 3 times with a 50 ms pause.",
            diff="+RETRIES = 3\n+PAUSE_MS = 50\n", file_paths=["ledger/storage.py"]),
        CommitRecord(
            sha="3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f", author_name="Bob Reyes",
            author_email="bob@example.test", timestamp="2024-01-15T09:00:00+00:00",
            message="Add a Redis cache for subscriber lists", diff="+import redis\n",
            file_paths=["ledger/cache.py"]),
    ]


def candidate_ids(ids: list[str]) -> list[str]:
    """Chat-capable or flash-tier ids; every id when the list is short."""
    if len(ids) <= SHORT_LIST:
        return sorted(ids)
    chat = [i for i in ids if not any(bad in i.lower() for bad in _NOT_CHAT)]
    flash = [i for i in chat if "flash" in i.lower()]
    return sorted(flash or chat)


def _err(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    return f"{type(exc).__name__}" + (f" (status {status})" if status else "")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate the LLM fallback model.")
    parser.add_argument("--model", default=None, help="check this model id instead of LLM_FALLBACK_MODEL (not saved)")
    return parser.parse_args(argv or [])


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    settings = Settings()
    if settings.fallback_missing:
        print("Missing fallback settings: " + ", ".join(settings.fallback_missing))
        return 2
    model = args.model or settings.llm_fallback_model  # in-memory override only; .env is never written
    print(f"Fallback model: {model}")
    print("Fallback endpoint: configured")

    # 1. Model list.
    try:
        sync_client = openai.OpenAI(api_key=settings.llm_fallback_api_key, base_url=settings.llm_fallback_base_url,
                                    timeout=20.0, max_retries=0)
        ids = list_model_ids(sync_client)
    except Exception as exc:
        print(f"Model list: FAILED, {_err(exc)}")
        return 1
    listed = is_listed(model, ids)
    print(f"Models listed: {len(ids)}")
    print(f"Configured model listed: {'yes' if listed else 'no'}")
    if not listed:
        print("Candidate model ids:")
        for mid in candidate_ids(ids):
            print(f"  {mid}")
        return 1

    # 2. Smoke call with the engine's request shape (RAG_Engine._call_provider) and prompt builder.
    commits = fixture_commits()
    messages = _build_prompt(SMOKE_QUESTION, commits, "You are Kin, the voice of the repository.", new_nonce())
    async_client = openai.AsyncOpenAI(api_key=settings.llm_fallback_api_key, base_url=settings.llm_fallback_base_url,
                                      timeout=60.0, max_retries=0)
    started = time.perf_counter()
    try:
        raw = asyncio.run(RAG_Engine._call_provider(async_client, model, messages))
    except Exception as exc:
        print(f"Smoke call: FAILED, {_err(exc)}")
        return 1
    latency = time.perf_counter() - started
    print(f"Smoke call latency: {latency:.2f}s")

    # 3. Schema parse and Evidence_Verifier.
    data = parse_contract(raw)
    parsed = data is not None
    schema_ok = parsed and isinstance(data.get("claims"), list) and isinstance(data.get("status"), str)
    print(f"JSON parsed: {'yes' if parsed else 'no'}")
    print(f"Schema matched: {'yes' if schema_ok else 'no'}")
    result = verify(
        raw, retrieved=[c.sha for c in commits],
        evidence={c.sha: _verification_text(c) for c in commits},
        messages={c.sha: c.message for c in commits},
        chronology={c.sha: parse_time(c.timestamp) for c in commits},
    )
    fixture_shas = {c.sha for c in commits}
    sha_ok = any(set(claim.get("commits", [])) & fixture_shas for claim in result.claims)
    print(f"Verified claims: {len(result.claims)}")
    print(f"Dropped claims: {len(result.dropped)}")
    print(f"Verified claim with correct SHA: {'yes' if sha_ok else 'no'}")
    passed = bool(schema_ok and result.claims and sha_ok)
    print(f"RESULT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
