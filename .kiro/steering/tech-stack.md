## GitKin Tech Stack

The product is GitKin (formerly NecroCommit). The repo and spec folders keep the name `necrocommit` for continuity.

- Backend: Python 3.11+, FastAPI, uvicorn, pydantic and pydantic-settings, python-dotenv, python-multipart, gitpython, chromadb, openai SDK (pointed at Groq), edge-tts
- Embeddings: ChromaDB DefaultEmbeddingFunction (local all-MiniLM-L6-v2 ONNX, 384 dims). No embedding API, and no data leaves the machine for embeddings.
- LLM: `openai/gpt-oss-120b` via Groq's OpenAI-compatible Chat Completions API (`https://api.groq.com/openai/v1`)
- LLM fallback (optional): any OpenAI-compatible chat endpoint (for example Google Gemini's OpenAI-compatible API), enabled only when `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL` and `LLM_FALLBACK_MODEL` are all set. Used only after a transient Groq error (429, 503, timeout, connection error). Chat only; STT stays on Groq.
- STT: `whisper-large-v3-turbo` via Groq's OpenAI-compatible audio API
- TTS: edge-tts (`edge_tts.Communicate`, default voice `en-GB-RyanNeural`, configurable via `TTS_VOICE`), streamed as `audio/mpeg`. edge-tts sends answer text to Microsoft's Edge online TTS service.
- Frontend: Vite 8, React 18, TypeScript, plain CSS (no UI framework)
- Frontend testing: vitest, Testing Library (react, dom, user-event), jsdom
- Backend testing: pytest, hypothesis, pytest-asyncio, httpx
- Vector store: ChromaDB PersistentClient (local disk, `CHROMA_PERSIST_DIR`)
- Secrets: python-dotenv and pydantic-settings; `GROQ_API_KEY` in `backend/.env`; `.env` is in `.gitignore`; `.env.example` holds names only
