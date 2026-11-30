# backend/rag/fallback_check.py - model-id check shared by the Validation_Tool and the engine warning.
#
# Never logs or prints keys, base URLs or response bodies.

from __future__ import annotations

import logging
import os

import openai

logger = logging.getLogger(__name__)

# Runtime flag: set to 1/true/yes to make the engine check the fallback model id at construction.
CHECK_FLAG_ENV = "FALLBACK_MODEL_CHECK"


def normalize_model_id(model_id: str) -> str:
    """Strip the leading ``models/`` prefix that Gemini's OpenAI-compatible endpoint adds."""
    mid = (model_id or "").strip()
    return mid[len("models/"):] if mid.startswith("models/") else mid


def list_model_ids(client) -> list[str]:
    """Normalized ids from ``client.models.list()`` (sync OpenAI client)."""
    return [normalize_model_id(m.id) for m in client.models.list()]


def is_listed(model: str, ids: list[str]) -> bool:
    return normalize_model_id(model) in set(ids)


def check_enabled() -> bool:
    return os.environ.get(CHECK_FLAG_ENV, "").strip().lower() in ("1", "true", "yes")


def warn_if_unlisted(settings) -> None:
    """Log a warning when the configured fallback model is not listed. Only runs when the flag is set."""
    if not check_enabled() or getattr(settings, "fallback_enabled", False) is not True:
        return
    try:
        client = openai.OpenAI(api_key=settings.llm_fallback_api_key, base_url=settings.llm_fallback_base_url,
                               timeout=5.0, max_retries=0)
        ids = list_model_ids(client)
    except Exception as exc:  # advisory only: never block startup
        logger.warning("Fallback model check skipped: %s", type(exc).__name__)
        return
    if not is_listed(settings.llm_fallback_model, ids):
        logger.warning("Fallback model %r is not listed by the fallback endpoint (%d models listed).",
                       settings.llm_fallback_model, len(ids))
