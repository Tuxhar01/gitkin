# backend/config.py — Env_Loader (pydantic-settings BaseSettings)

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# ---------------------------------------------------------------------------
# Provider constants (Groq exposes an OpenAI-compatible API)
# ---------------------------------------------------------------------------

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
STT_MODEL = "whisper-large-v3-turbo"
CHAT_MODEL = "openai/gpt-oss-120b"
DEFAULT_TTS_VOICE = "en-GB-RyanNeural"


class Settings(BaseSettings):
    # GROQ_API_KEY is canonical; OPENAI_API_KEY is accepted so older .env files keep working.
    groq_api_key: str = Field(
        validation_alias=AliasChoices("GROQ_API_KEY", "OPENAI_API_KEY"),
    )
    tts_voice: str = DEFAULT_TTS_VOICE   # TTS_VOICE (edge-tts needs no API key)
    chroma_persist_dir: str = "./chroma_data"
    persona_prompt_path: str = "prompts/persona.txt"
    top_k: int = 5
    llm_timeout_s: float = 25.0     # LLM_TIMEOUT_S: per-request timeout for Groq calls
    llm_max_retries: int = 1        # LLM_MAX_RETRIES: SDK retries on 429/5xx/connection errors
    repo_allowed_roots: str = ""    # REPO_ALLOWED_ROOTS: optional ';'-separated roots /ingest may read

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",          # stale keys such as TTS_API_KEY must not break startup
        populate_by_name=True,
    )