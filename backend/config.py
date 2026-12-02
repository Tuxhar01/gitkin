# backend/config.py — Env_Loader (pydantic-settings BaseSettings)

from pydantic import AliasChoices, Field, field_validator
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

    # Optional chat-LLM fallback provider (any OpenAI-compatible endpoint). Blank = unset.
    llm_fallback_api_key: str | None = None    # LLM_FALLBACK_API_KEY
    llm_fallback_base_url: str | None = None   # LLM_FALLBACK_BASE_URL
    llm_fallback_model: str | None = None      # LLM_FALLBACK_MODEL

    # Optional completion controls. Unset (the default) sends nothing, as before.
    llm_max_output_tokens: int | None = None      # LLM_MAX_OUTPUT_TOKENS: positive integer, sent on every provider call
    llm_reasoning_effort: str | None = None       # LLM_REASONING_EFFORT: low | medium | high, sent to Groq only

    # Phase 11 multi-provider chain. All optional; blank = unset. LLM_PROVIDERS unset = Legacy_Mode.
    llm_providers: str | None = None             # LLM_PROVIDERS: comma-separated ids, e.g. groq_120b,cf_120b,groq_20b
    llm_request_deadline_s: float = 45.0         # LLM_REQUEST_DEADLINE_S: total time for one question
    llm_max_provider_attempts: int | None = None  # LLM_MAX_PROVIDER_ATTEMPTS: default = number of providers
    cf_account_id: str | None = None             # CF_ACCOUNT_ID (never logged)
    cf_api_token: str | None = None              # CF_API_TOKEN
    sambanova_api_key: str | None = None         # SAMBANOVA_API_KEY (provider rejected: 402)
    openrouter_api_key: str | None = None        # OPENROUTER_API_KEY (provider rejected, off)
    openrouter_model: str | None = None          # OPENROUTER_MODEL: must end in ':free' (static paid-model guard)

    # Optional verified-answer cache (Requirement 63). Off by default; in-memory only.
    answer_cache_enabled: bool = Field(default=False, validation_alias=AliasChoices("LLM_ANSWER_CACHE", "answer_cache_enabled"))
    answer_cache_max_entries: int = Field(default=200, ge=1, validation_alias=AliasChoices("LLM_ANSWER_CACHE_MAX", "answer_cache_max_entries"))
    answer_cache_ttl_s: float = Field(default=1800.0, gt=0, validation_alias=AliasChoices("LLM_ANSWER_CACHE_TTL_S", "answer_cache_ttl_s"))

    @field_validator("answer_cache_enabled", "answer_cache_max_entries", "answer_cache_ttl_s", mode="before")
    @classmethod
    def _blank_cache_is_default(cls, v, info):
        if v is None or (isinstance(v, str) and not v.strip()):
            return {"answer_cache_enabled": False, "answer_cache_max_entries": 200,
                    "answer_cache_ttl_s": 1800.0}[info.field_name]
        return v

    @field_validator(
        "llm_providers", "cf_account_id", "cf_api_token", "sambanova_api_key",
        "openrouter_api_key", "openrouter_model", mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("llm_request_deadline_s", mode="before")
    @classmethod
    def _blank_deadline_is_default(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return 45.0
        return v

    @field_validator("llm_max_provider_attempts", mode="before")
    @classmethod
    def _blank_attempts_is_unset(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("llm_request_deadline_s", mode="after")
    @classmethod
    def _deadline_positive(cls, v):
        if v <= 0:
            raise ValueError("LLM_REQUEST_DEADLINE_S must be positive")
        return v

    @field_validator("llm_max_provider_attempts", mode="after")
    @classmethod
    def _attempts_positive(cls, v):
        if v is not None and v < 1:
            raise ValueError("LLM_MAX_PROVIDER_ATTEMPTS must be at least 1")
        return v

    @field_validator("openrouter_model", mode="after")
    @classmethod
    def _openrouter_free_only(cls, v):
        # Static paid-model guard. The live zero-price and text-only check is done by tools.validate_providers.
        if v is not None and not v.endswith(":free"):
            raise ValueError("OPENROUTER_MODEL must end in ':free' (paid models are refused)")
        return v

    @field_validator("llm_max_output_tokens", mode="before")
    @classmethod
    def _output_limit(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return None
        if v is None:
            return None
        try:
            if isinstance(v, bool):
                raise ValueError
            n = int(v)
            if n != float(v) or n <= 0:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("LLM_MAX_OUTPUT_TOKENS must be a positive integer") from None
        return n

    @field_validator("llm_reasoning_effort", mode="before")
    @classmethod
    def _reasoning_effort(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            v = v.strip().lower()
            if not v:
                return None
            if v in ("low", "medium", "high"):
                return v
        raise ValueError("LLM_REASONING_EFFORT must be one of: low, medium, high")

    @field_validator(
        "llm_fallback_api_key", "llm_fallback_base_url", "llm_fallback_model",
        mode="before",
    )
    @classmethod
    def _blank_fallback_is_unset(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @property
    def fallback_missing(self) -> list[str]:
        """Env var names of the fallback settings that are not set."""
        pairs = (
            ("LLM_FALLBACK_API_KEY", self.llm_fallback_api_key),
            ("LLM_FALLBACK_BASE_URL", self.llm_fallback_base_url),
            ("LLM_FALLBACK_MODEL", self.llm_fallback_model),
        )
        return [name for name, value in pairs if not value]

    @property
    def fallback_enabled(self) -> bool:
        """True only when key, base URL and model are all set."""
        return not self.fallback_missing

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",          # stale keys such as TTS_API_KEY must not break startup
        populate_by_name=True,
    )