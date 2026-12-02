# backend/rag/providers.py — Phase 11 provider registry and chain resolution.
#
# Pure configuration: no network, no engine routing (task 70 consumes resolve_chain).
# Secrets and the Cloudflare account id never appear in repr(), str() or log lines.

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from config import CHAT_MODEL, GROQ_BASE_URL

logger = logging.getLogger("gitkin.providers")

VERIFIED = "verified"
PARTIAL = "partial"
REJECTED = "rejected"
UNVERIFIED = "unverified"   # Gemini: never produced a live verified answer

ACCOUNT_PLACEHOLDER = "<account_id>"
_ID_SAFE = re.compile(r"[^A-Za-z0-9_\-]")


class PaidModelError(ValueError):
    """A provider entry would route to a model that is not guaranteed free."""


@dataclass(frozen=True)
class ProviderSpec:
    """Built-in definition of one provider. Holds env var NAMES only, never values."""

    id: str
    label: str
    model: str
    base_url: str                          # template; may contain {CF_ACCOUNT_ID}
    credential_envs: tuple[str, ...]       # env var names that must all be set
    validation_status: str                 # verified | partial | rejected | unverified (task 68)
    quota_scope: str                       # e.g. groq:<model>, cloudflare:<account>
    timeout_s: float | None = None         # None = use LLM_TIMEOUT_S
    json_mode: bool = True
    send_max_tokens: int | None = None     # None = do not force; Cloudflare needs an explicit value
    supports_reasoning_effort: bool = False
    aggregator: bool = False               # aggregators must route to a ":free" model only
    default_chain: bool = False            # informational: part of the recommended chain

    def __post_init__(self) -> None:
        if self.aggregator:
            check_free_model(self.id, self.model)


def check_free_model(provider_id: str, model: str | None) -> str:
    """Static paid-model guard for aggregators. The live zero-price and text-only check
    on /models belongs to tools.validate_providers; config load has no network."""
    if not model or not model.strip().endswith(":free"):
        raise PaidModelError(f"provider {_safe_id(provider_id)}: model id must end in ':free'")
    return model.strip()


def _safe_id(raw: str) -> str:
    return _ID_SAFE.sub("", raw or "")[:40] or "?"


BUILTIN_PROVIDERS: dict[str, ProviderSpec] = {
    spec.id: spec
    for spec in (
        ProviderSpec(
            id="groq_120b", label="Groq gpt-oss-120b", model=CHAT_MODEL, base_url=GROQ_BASE_URL,
            credential_envs=("GROQ_API_KEY",), validation_status=VERIFIED,
            quota_scope=f"groq:{CHAT_MODEL}", supports_reasoning_effort=True, default_chain=True,
        ),
        ProviderSpec(
            id="groq_20b", label="Groq gpt-oss-20b", model="openai/gpt-oss-20b", base_url=GROQ_BASE_URL,
            credential_envs=("GROQ_API_KEY",), validation_status=PARTIAL,
            quota_scope="groq:openai/gpt-oss-20b", supports_reasoning_effort=True, default_chain=True,
        ),
        ProviderSpec(
            # Slow (8-22 s observed) and truncates JSON at the default 256-token cap, so max_tokens is mandatory.
            id="cf_120b", label="Cloudflare Workers AI gpt-oss-120b", model="@cf/openai/gpt-oss-120b",
            base_url="https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1",
            credential_envs=("CF_ACCOUNT_ID", "CF_API_TOKEN"), validation_status=VERIFIED,
            quota_scope="cloudflare:{CF_ACCOUNT_ID}", timeout_s=35.0, send_max_tokens=4096, default_chain=True,
        ),
        ProviderSpec(
            id="sambanova_120b", label="SambaNova gpt-oss-120b", model="gpt-oss-120b",
            base_url="https://api.sambanova.ai/v1", credential_envs=("SAMBANOVA_API_KEY",),
            validation_status=REJECTED, quota_scope="sambanova:gpt-oss-120b",   # 402 payment required
        ),
        ProviderSpec(
            id="openrouter_free", label="OpenRouter free gpt-oss-120b", model="openai/gpt-oss-120b:free",
            base_url="https://openrouter.ai/api/v1", credential_envs=("OPENROUTER_API_KEY",),
            validation_status=REJECTED, quota_scope="openrouter:free", aggregator=True,
        ),
        ProviderSpec(
            # Wraps the existing LLM_FALLBACK_*; model and base URL come from settings. Off unless all three are set.
            id="gemini", label="Gemini (LLM_FALLBACK_*)", model="", base_url="",
            credential_envs=("LLM_FALLBACK_API_KEY", "LLM_FALLBACK_BASE_URL", "LLM_FALLBACK_MODEL"),
            validation_status=UNVERIFIED, quota_scope="gemini",
        ),
    )
}

# Legacy_Mode (LLM_PROVIDERS unset): today's behaviour.
LEGACY_PRIMARY = "groq_120b"
LEGACY_FALLBACK = "gemini"


@dataclass(frozen=True)
class ResolvedProvider:
    """A usable provider: the spec plus concrete credentials. Safe to log via repr()."""

    spec: ProviderSpec
    model: str = ""
    base_url: str = field(default="", repr=False)
    api_key: str = field(default="", repr=False)
    timeout_s: float = 25.0
    quota_scope: str = field(default="", repr=False)

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def display_base_url(self) -> str:
        return redact_account(self.base_url)

    @property
    def display_quota_scope(self) -> str:
        if self.spec.id == "cf_120b":
            return f"cloudflare:{ACCOUNT_PLACEHOLDER}"
        return self.quota_scope

    def __repr__(self) -> str:
        return f"ResolvedProvider(id={self.spec.id!r}, model={self.model!r}, timeout_s={self.timeout_s})"

    __str__ = __repr__


def redact_account(text: str) -> str:
    """Mask the account id in a Cloudflare /accounts/<id>/ URL segment."""
    return re.sub(r"(/accounts/)[^/\s]+", r"\1" + ACCOUNT_PLACEHOLDER, text or "")


def _value(settings, env_name: str) -> str | None:
    raw = getattr(settings, env_name.lower(), None)
    if isinstance(raw, str):
        raw = raw.strip()
    return raw or None


def parse_provider_ids(raw: str | None) -> list[str]:
    """Split a comma list, drop blanks and duplicates, keep order."""
    seen: list[str] = []
    for part in (raw or "").split(","):
        pid = part.strip()
        if pid and pid not in seen:
            seen.append(pid)
    return seen


def _resolve_one(spec: ProviderSpec, settings) -> ResolvedProvider | None:
    values = {name: _value(settings, name) for name in spec.credential_envs}
    if any(v is None for v in values.values()):
        return None
    timeout = spec.timeout_s if spec.timeout_s is not None else float(settings.llm_timeout_s)

    if spec.id == "gemini":
        return ResolvedProvider(
            spec=spec, model=values["LLM_FALLBACK_MODEL"], base_url=values["LLM_FALLBACK_BASE_URL"],
            api_key=values["LLM_FALLBACK_API_KEY"], timeout_s=timeout, quota_scope=spec.quota_scope,
        )
    model = spec.model
    if spec.aggregator:
        override = _value(settings, "openrouter_model")
        model = check_free_model(spec.id, override or spec.model)
    base_url = spec.base_url
    scope = spec.quota_scope
    if "{CF_ACCOUNT_ID}" in base_url:
        account = values["CF_ACCOUNT_ID"]
        base_url = base_url.replace("{CF_ACCOUNT_ID}", account)
        scope = scope.replace("{CF_ACCOUNT_ID}", account)
    key_name = next((n for n in spec.credential_envs if n != "CF_ACCOUNT_ID"), None)
    return ResolvedProvider(
        spec=spec, model=model, base_url=base_url, api_key=values[key_name] or "",
        timeout_s=timeout, quota_scope=scope,
    )


def resolve_chain(settings) -> list[ResolvedProvider]:
    """Ordered list of usable providers.

    Legacy_Mode (LLM_PROVIDERS unset or blank): groq_120b, then gemini when LLM_FALLBACK_* are all set.
    Chain_Mode: the listed ids in order. Unknown ids, rejected providers and providers with missing
    credentials are skipped with one warning naming only the id. A rejected provider can never be enabled.
    """
    listed = parse_provider_ids(getattr(settings, "llm_providers", None))
    legacy = not listed
    ids = [LEGACY_PRIMARY, LEGACY_FALLBACK] if legacy else listed

    chain: list[ResolvedProvider] = []
    for pid in ids:
        spec = BUILTIN_PROVIDERS.get(pid)
        if spec is None:
            logger.warning("provider %s skipped: unknown provider id", _safe_id(pid))
            continue
        if spec.validation_status == REJECTED:
            logger.warning("provider %s skipped: rejected by live validation", spec.id)
            continue
        resolved = _resolve_one(spec, settings)
        if resolved is None:
            # Legacy fallback is simply off when unset; only warn for explicit choices and the primary.
            if not (legacy and pid == LEGACY_FALLBACK):
                logger.warning("provider %s skipped: missing credentials", spec.id)
            continue
        chain.append(resolved)
    return chain
