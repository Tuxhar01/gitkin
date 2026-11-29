# backend/cors.py — CORS policy for the browser frontend

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from audio.metadata import VOICE_METADATA_HEADERS

# The Vite dev server. In development the frontend normally calls the backend
# through Vite's same-origin /api proxy; CORS covers direct cross-origin calls.
ALLOWED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def configure_cors(app: FastAPI) -> None:
    """Allow the frontend origin and expose the voice metadata headers to fetch()."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
        expose_headers=[*VOICE_METADATA_HEADERS, "X-Turn-Id", "X-Repo-Id"],
    )