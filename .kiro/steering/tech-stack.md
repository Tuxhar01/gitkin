## NecroCommit Tech Stack
- Backend: Python 3.11+, FastAPI, pydantic-settings, gitpython, chromadb, openai SDK (pointed at Groq), edge-tts
- Embeddings: ChromaDB DefaultEmbeddingFunction (local all-MiniLM-L6-v2 ONNX, 384 dims); no embedding API
- LLM: openai/gpt-oss-120b via Groq's OpenAI-compatible Chat Completions API (https://api.groq.com/openai/v1)
- STT: whisper-large-v3-turbo via Groq's OpenAI-compatible audio API
- TTS: edge-tts (edge_tts.Communicate, default voice en-GB-RyanNeural, configurable via TTS_VOICE), streamed as audio/mpeg
- Frontend: Vite 5, React 18, TypeScript 5, no UI framework (plain CSS)
- Testing: pytest, hypothesis, pytest-asyncio
- Vector store: ChromaDB PersistentClient (local disk)
- Secrets: python-dotenv + pydantic-settings; GROQ_API_KEY in backend/.env; .env in .gitignore