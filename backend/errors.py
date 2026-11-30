# backend/errors.py - upstream failures mapped to clean HTTP responses
#
# Groq (OpenAI SDK), ChromaDB and network failures are converted into a
# ServiceError carrying the HTTP status to return, a sanitized detail string
# and an optional Retry-After. Raw upstream messages are logged, never returned.

from __future__ import annotations

import logging

from fastapi import HTTPException

logger = logging.getLogger(__name__)

LLM_RATE_LIMITED = "The language model is rate-limited. Try again shortly."
LLM_UNAVAILABLE = "The language model is unavailable right now. Try again shortly."
STORE_UNAVAILABLE = "The commit store is unavailable right now. Try again shortly."


LLM_CONFIG_ERROR = "The language model rejected the request. Check the configured model id and endpoint path."

CODE_LLM_RATE_LIMITED = "LLM_RATE_LIMITED"
CODE_LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
CODE_LLM_CONFIG_ERROR = "LLM_CONFIG_ERROR"


class ServiceError(Exception):
    def __init__(self, status: int, detail: str, retry_after: int | None = None,
                 code: str | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.retry_after = retry_after
        # Stable, non-secret identifier for logs and tests; never added to HTTP responses.
        self.code = code


class RepoSelectionError(ServiceError):
    """The request did not identify a usable repository (400 or 404)."""


def _retry_after(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or {}
    value = headers.get("retry-after") if hasattr(headers, "get") else None
    try:
        return max(1, min(300, int(float(value)))) if value is not None else None
    except (TypeError, ValueError):
        return None


def from_llm_error(exc: Exception) -> ServiceError:
    """Map an OpenAI-SDK exception (used for Groq) to a ServiceError."""
    import openai

    logger.error("LLM upstream error: %s: %s", type(exc).__name__, exc)
    if isinstance(exc, openai.RateLimitError):
        return ServiceError(429, LLM_RATE_LIMITED, _retry_after(exc) or 30, CODE_LLM_RATE_LIMITED)
    if getattr(exc, "status_code", None) in (404, 422):
        return ServiceError(503, LLM_CONFIG_ERROR, 15, CODE_LLM_CONFIG_ERROR)
    return ServiceError(503, LLM_UNAVAILABLE, 15, CODE_LLM_UNAVAILABLE)


def from_store_error(exc: Exception) -> ServiceError:
    logger.error("Vector store error: %s: %s", type(exc).__name__, exc)
    return ServiceError(503, STORE_UNAVAILABLE, 15)


def to_http(err: ServiceError) -> HTTPException:
    headers = {"Retry-After": str(err.retry_after)} if err.retry_after else None
    return HTTPException(status_code=err.status, detail=err.detail, headers=headers)