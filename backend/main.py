# backend/main.py - application wiring, routes, and per-repository engines

import logging
import sys
import threading

import chromadb
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ValidationError

from config import Settings
from cors import configure_cors
from audio.receiver import router as audio_router, set_engine_resolver, set_tts_service, set_turn_store
from errors import RepoSelectionError, ServiceError, from_store_error, to_http
from ingestion.pipeline import get_embedding_function, ingest_repository
from ingestion.repos import RepoPathError, RepoStore, validate_repo_path
import re

from rag.answer_cache import shared_cache
from rag.engine import NOT_INGESTED_TEXT, RAG_Engine, RAGResponse, PersonaFileNotFoundError, _load_persona
from rag.forensics import commit_detail
from rag.turns import TurnStore, turn_record
from tts.router import router as tts_router
from tts.router import set_tts_service as set_tts_router_service
from tts.service import TTS_Service

logging.basicConfig(level=logging.INFO)
# httpx logs every request line at INFO, including the full provider URL (the Cloudflare URL carries the account ID).
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

try:
    settings = Settings()
except ValidationError as exc:
    for error in exc.errors():
        field = " -> ".join(str(loc) for loc in error["loc"])
        logger.error("Missing or invalid configuration field: %s: %s", field, error["msg"])
    sys.exit(1)

# Validate the persona eagerly so a misconfigured server fails at startup.
try:
    _load_persona(settings.persona_prompt_path)
except PersonaFileNotFoundError as exc:
    logger.error("Persona prompt file missing: %s", exc)
    sys.exit(1)

app = FastAPI(
    title="GitKin",
    description="GitKin: Your codebase. Your companion. Ask a repository's Git history questions by voice or text and get answers backed by verified commit evidence.",
)
configure_cors(app)
app.include_router(audio_router)
app.include_router(tts_router)

# One ChromaDB collection per repository (see ingestion/repos.py).
store = RepoStore(chromadb.PersistentClient(path=settings.chroma_persist_dir), get_embedding_function())

_engines: dict[str, RAG_Engine] = {}
_engines_lock = threading.Lock()


def engine_for(repo_id: str) -> RAG_Engine | None:
    """Return the cached engine bound to *repo_id*'s collection, or None if unknown."""
    with _engines_lock:
        if repo_id in _engines:
            return _engines[repo_id]
        collection = store.collection(repo_id)
        if collection is None:
            return None
        _engines[repo_id] = RAG_Engine(settings=settings, collection=collection, chunks=store.chunks(repo_id))
        return _engines[repo_id]


def resolve_engine(repo_id: str | None) -> RAG_Engine | None:
    """Pick the engine for a request. None means no repository is ingested yet."""
    try:
        if repo_id:
            engine = engine_for(repo_id)
            if engine is None:
                raise RepoSelectionError(404, "Unknown repository. Ingest it first or choose one from GET /repos.")
            return engine
        repos = store.list()
    except ServiceError:
        raise
    except Exception as exc:
        raise from_store_error(exc) from exc
    if not repos:
        return None
    if len(repos) == 1:
        return engine_for(repos[0].repo_id)
    raise RepoSelectionError(400, "Several repositories are ingested. Choose one with repo_id.")


_tts_service = TTS_Service(voice=settings.tts_voice)
turns = TurnStore()
set_engine_resolver(resolve_engine)
set_turn_store(turns)
set_tts_service(_tts_service)
set_tts_router_service(_tts_service)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class IngestRequest(BaseModel):
    repo_path: str


class IngestResponse(BaseModel):
    ingested: int
    skipped: int
    errors: list[str]
    repo_id: str
    repo_name: str
    commit_count: int


class RAGRequest(BaseModel):
    question: str
    repo_id: str | None = None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.post("/ingest", response_model=IngestResponse)
def ingest(request: IngestRequest) -> IngestResponse:
    """Ingest a local Git repository into its own collection.

    A plain ``def`` route: FastAPI runs it in the thread pool, so a long
    ingestion no longer blocks other requests on the event loop.
    400 for an empty, relative, network, non-git or disallowed path.
    """
    try:
        path = validate_repo_path(request.repo_path, settings.repo_allowed_roots)
    except RepoPathError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        info, collection = store.register(path)
    except Exception as exc:
        raise to_http(from_store_error(exc))
    try:
        result = ingest_repository(str(path), collection, store.chunks(info.repo_id))
    except ValueError as exc:
        if collection.count() == 0:
            store.delete(info.repo_id)
        raise HTTPException(status_code=400, detail=str(exc))
    # New revision: earlier cached answers for this repository must not be returned.
    shared_cache(settings).invalidate_repo(info.repo_id)
    return IngestResponse(ingested=result.ingested, skipped=result.skipped, errors=result.errors,
                          repo_id=info.repo_id, repo_name=info.name, commit_count=collection.count())


@app.get("/repos")
def list_repos() -> dict:
    """List ingested repositories."""
    try:
        return {"repos": [r.as_dict() for r in store.list()]}
    except Exception as exc:
        raise to_http(from_store_error(exc))


@app.delete("/repos/{repo_id}")
def delete_repo(repo_id: str) -> dict:
    """Delete one repository's stored commits (reset). 404 if unknown."""
    with _engines_lock:
        _engines.pop(repo_id, None)
    try:
        deleted = store.delete(repo_id)
    except Exception as exc:
        raise to_http(from_store_error(exc))
    if not deleted:
        raise HTTPException(status_code=404, detail="Unknown repository.")
    shared_cache(settings).invalidate_repo(repo_id)
    return {"deleted": repo_id}


@app.post("/rag/answer", response_model=RAGResponse)
async def rag_answer(request: RAGRequest) -> RAGResponse:
    """Answer a question from one repository's commits (``repo_id`` optional with one repository).

    429/503 with Retry-After on upstream failures; 400/404 for repository selection.
    """
    try:
        engine = resolve_engine(request.repo_id)
        if engine is None:
            return RAGResponse(text=NOT_INGESTED_TEXT, fallback=True, status="not_ingested")
        result = await engine.answer(request.question)
    except ServiceError as err:
        raise to_http(err)
    if result.fallback and result.text.startswith("Response contained unverifiable"):
        raise HTTPException(status_code=422, detail=result.text)
    repo_id = engine.repo_id if isinstance(engine.repo_id, str) else ""
    result.repo_id = repo_id
    result.turn_id = turns.put(turn_record(request.question, result, repo_id or None))
    return result


@app.get("/turns/{turn_id}")
def get_turn(turn_id: str) -> dict:
    """Structured evidence of an answered turn (claims, quotes, timeline, unknowns, excerpts). 404 once expired."""
    record = turns.get(turn_id) if re.fullmatch(r"[0-9a-f]{16}", turn_id or "") else None
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown or expired turn.")
    return record


_SHA = re.compile(r"[0-9a-f]{40}")


@app.get("/repos/{repo_id}/commits/{sha}")
def get_commit(repo_id: str, sha: str, turn_id: str | None = None) -> dict:
    """One commit of one repository for the forensics drawer: metadata, files, hunks and lines.

    With ``turn_id`` (same repository), lines matching that turn's verified quotes are
    highlighted and the evidence shown to the model is included separately.
    """
    if not _SHA.fullmatch(sha or ""):
        raise HTTPException(status_code=400, detail="sha must be a full 40-character lowercase SHA.")
    collection = store.collection(repo_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Unknown repository.")
    record = turns.get(turn_id) if turn_id and re.fullmatch(r"[0-9a-f]{16}", turn_id) else None
    if record is not None and record.get("repo_id") != repo_id:
        record = None  # a turn from another repository never highlights this one
    claims = [c for c in (record or {}).get("claims", []) if sha in c.get("commits", [])]
    try:
        detail = commit_detail(collection, sha, [c["quote"] for c in claims if c.get("quote")])
    except Exception as exc:
        raise to_http(from_store_error(exc))
    if detail is None:
        raise HTTPException(status_code=404, detail="Commit not found in this repository.")
    detail["evidence"] = None if record is None else {
        "turn_id": record["turn_id"],
        "cited": sha in record.get("cited_shas", []),
        "retrieved": sha in record.get("retrieved_shas", []),
        "claims": [{"text": c["text"], "basis": c.get("basis"), "quote": c.get("quote")} for c in claims],
        "excerpt": (record.get("evidence", {}).get(sha) or {}).get("excerpt"),
    }
    return detail