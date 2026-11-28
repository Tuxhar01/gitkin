# backend/main.py — application factory, router registration, startup hooks

import logging
import sys

import chromadb
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ValidationError

from config import Settings
from cors import configure_cors
from audio.receiver import router as audio_router, set_rag_engine, set_tts_service
from ingestion.pipeline import IngestResult, get_embedding_function, ingest_repository
from rag.engine import RAG_Engine, RAGResponse, PersonaFileNotFoundError
from tts.router import router as tts_router
from tts.router import set_tts_service as set_tts_router_service
from tts.service import TTS_Service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

try:
    settings = Settings()
except ValidationError as exc:
    # Extract the names of every missing / invalid field and log each one so
    # the operator knows exactly which environment variable to set.
    for error in exc.errors():
        field = " -> ".join(str(loc) for loc in error["loc"])
        logger.error("Missing or invalid configuration field: %s — %s", field, error["msg"])
    sys.exit(1)

app = FastAPI(title="NecroCommit")
configure_cors(app)

app.include_router(audio_router)
app.include_router(tts_router)


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------

class IngestRequest(BaseModel):
    repo_path: str


class RAGRequest(BaseModel):
    question: str


# ---------------------------------------------------------------------------
# ChromaDB collection helper
# ---------------------------------------------------------------------------

def _get_commits_collection() -> chromadb.Collection:
    """Return the persistent ChromaDB 'commits' collection."""
    client = chromadb.PersistentClient(path=settings.chroma_persist_dir)
    return client.get_or_create_collection(
        "commits", embedding_function=get_embedding_function()
    )


# ---------------------------------------------------------------------------
# RAG engine — initialised once at module load so persona is validated eagerly
# ---------------------------------------------------------------------------

try:
    _rag_engine = RAG_Engine(settings=settings, collection=_get_commits_collection())
except PersonaFileNotFoundError as exc:
    logger.error("Persona prompt file missing: %s", exc)
    sys.exit(1)

_tts_service = TTS_Service(voice=settings.tts_voice)

# Wire shared service instances into the audio receiver and TTS router
set_rag_engine(_rag_engine)
set_tts_service(_tts_service)
set_tts_router_service(_tts_service)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.post("/ingest", response_model=IngestResult)
async def ingest(request: IngestRequest) -> IngestResult:
    """
    Ingest a Git repository's commit history into ChromaDB.

    Accepts a JSON body with ``repo_path`` pointing to a local Git repository.
    Returns counts of newly ingested, skipped, and errored commits.
    Raises HTTP 400 when the path is not a valid Git repository.
    """
    collection = _get_commits_collection()
    try:
        return ingest_repository(request.repo_path, collection)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/rag/answer", response_model=RAGResponse)
async def rag_answer(request: RAGRequest) -> RAGResponse:
    """
    Answer a question using the RAG engine.

    Accepts a JSON body with ``question``.  Returns a :class:`RAGResponse`
    containing the generated text, cited SHAs, and a fallback flag.
    Raises HTTP 422 when the LLM response contains unverifiable citations.
    """
    result = await _rag_engine.answer(request.question)
    if result.fallback and result.text.startswith("Response contained unverifiable"):
        raise HTTPException(status_code=422, detail=result.text)
    return result
