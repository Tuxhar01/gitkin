"""Offline tests for the Phase 11 provider registry and chain resolution (task 69)."""

import logging

import pytest
from pydantic import ValidationError

from config import Settings
from rag import providers
from rag.providers import (
    BUILTIN_PROVIDERS, PaidModelError, ProviderSpec, REJECTED, check_free_model, resolve_chain,
)

ACCOUNT = "0123456789abcdef0123456789abcdef"
CF_TOKEN = "cf-token-SECRET-value"
GROQ_KEY = "gsk_SECRETKEYVALUE"


def make(**kw) -> Settings:
    base = {"groq_api_key": GROQ_KEY}
    base.update(kw)
    return Settings(_env_file=None, **base)


def ids(chain):
    return [p.id for p in chain]


CF = {"cf_account_id": ACCOUNT, "cf_api_token": CF_TOKEN}


def test_resolution_order_follows_llm_providers():
    chain = resolve_chain(make(llm_providers="cf_120b,groq_20b,groq_120b", **CF))
    assert ids(chain) == ["cf_120b", "groq_20b", "groq_120b"]


def test_recommended_chain_and_duplicates_and_spaces():
    chain = resolve_chain(make(llm_providers=" groq_120b , cf_120b,groq_20b,groq_120b ", **CF))
    assert ids(chain) == ["groq_120b", "cf_120b", "groq_20b"]


def test_missing_credentials_skipped_with_id_only_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="gitkin.providers"):
        chain = resolve_chain(make(llm_providers="groq_120b,cf_120b"))
    assert ids(chain) == ["groq_120b"]
    assert "cf_120b" in caplog.text and "missing credentials" in caplog.text
    assert GROQ_KEY not in caplog.text


def test_cf_needs_both_account_and_token():
    assert resolve_chain(make(llm_providers="cf_120b", cf_account_id=ACCOUNT)) == []
    assert resolve_chain(make(llm_providers="cf_120b", cf_api_token=CF_TOKEN)) == []


def test_unknown_id_skipped_and_sanitized(caplog):
    with caplog.at_level(logging.WARNING, logger="gitkin.providers"):
        chain = resolve_chain(make(llm_providers="nope,groq_120b,bad id!;x"))
    assert ids(chain) == ["groq_120b"]
    assert "nope" in caplog.text and "unknown provider id" in caplog.text
    assert "!" not in caplog.text and ";" not in caplog.text


@pytest.mark.parametrize("pid,extra", [
    ("sambanova_120b", {"sambanova_api_key": "sn-key"}),
    ("openrouter_free", {"openrouter_api_key": "or-key"}),
])
def test_rejected_providers_never_in_chain(pid, extra, caplog):
    assert BUILTIN_PROVIDERS[pid].validation_status == REJECTED
    with caplog.at_level(logging.WARNING, logger="gitkin.providers"):
        chain = resolve_chain(make(llm_providers=f"groq_120b,{pid}", **extra))
    assert ids(chain) == ["groq_120b"]
    assert pid in caplog.text and "sn-key" not in caplog.text and "or-key" not in caplog.text


def test_free_guard_function():
    assert check_free_model("openrouter_free", "openai/gpt-oss-120b:free") == "openai/gpt-oss-120b:free"
    for bad in ("openai/gpt-oss-120b", "", None, "x:free-not", "free"):
        with pytest.raises(PaidModelError):
            check_free_model("openrouter_free", bad)


def test_free_guard_on_aggregator_spec_and_config():
    with pytest.raises(PaidModelError):
        ProviderSpec(id="agg", label="x", model="vendor/model", base_url="https://x/v1",
                     credential_envs=("OPENROUTER_API_KEY",), validation_status="verified",
                     quota_scope="agg", aggregator=True)
    with pytest.raises(ValidationError):
        make(openrouter_model="openai/gpt-oss-120b")
    assert make(openrouter_model="openai/gpt-oss-120b:free").openrouter_model.endswith(":free")
    assert make(openrouter_model="  ").openrouter_model is None


def test_account_id_redacted_in_repr_str_and_log(caplog):
    with caplog.at_level(logging.DEBUG):
        chain = resolve_chain(make(llm_providers="cf_120b", **CF))
    cf = chain[0]
    assert ACCOUNT in cf.base_url   # the real URL is still usable by the engine
    for text in (repr(cf), str(cf), repr(chain), cf.display_base_url, cf.display_quota_scope, caplog.text):
        assert ACCOUNT not in text and CF_TOKEN not in text
    assert "<account_id>" in cf.display_base_url
    assert ACCOUNT not in repr(BUILTIN_PROVIDERS["cf_120b"])


def test_no_secrets_in_repr_of_groq_and_gemini():
    chain = resolve_chain(make(
        llm_providers="groq_120b,gemini", llm_fallback_api_key="gem-SECRET",
        llm_fallback_base_url="https://gem.example/v1", llm_fallback_model="gem-m"))
    assert ids(chain) == ["groq_120b", "gemini"]
    text = repr(chain) + str(chain[0])
    assert GROQ_KEY not in text and "gem-SECRET" not in text and "gem.example" not in text


def test_legacy_mode_groq_only():
    chain = resolve_chain(make())
    assert ids(chain) == ["groq_120b"]
    p = chain[0]
    assert p.model == "openai/gpt-oss-120b" and p.api_key == GROQ_KEY
    assert p.base_url == "https://api.groq.com/openai/v1" and p.timeout_s == 25.0


def test_legacy_mode_with_fallback_matches_old_settings(caplog):
    s = make(llm_fallback_api_key="k2", llm_fallback_base_url="https://fb/v1", llm_fallback_model="m2",
             llm_timeout_s=12, **CF)   # CF credentials are ignored in Legacy_Mode
    with caplog.at_level(logging.WARNING, logger="gitkin.providers"):
        chain = resolve_chain(s)
    assert ids(chain) == ["groq_120b", "gemini"]
    fb = chain[1]
    assert (fb.api_key, fb.base_url, fb.model, fb.timeout_s) == ("k2", "https://fb/v1", "m2", 12.0)
    assert chain[0].timeout_s == 12.0
    assert caplog.text == ""   # disabled fallback or default Legacy_Mode is not a warning


def test_legacy_mode_incomplete_fallback_is_off():
    assert ids(resolve_chain(make(llm_fallback_api_key="k2"))) == ["groq_120b"]
    assert make(llm_fallback_api_key="k2").fallback_enabled is False


def test_blank_env_values_treated_as_unset(monkeypatch):
    for name in ("LLM_PROVIDERS", "LLM_REQUEST_DEADLINE_S", "LLM_MAX_PROVIDER_ATTEMPTS", "CF_ACCOUNT_ID",
                 "CF_API_TOKEN", "SAMBANOVA_API_KEY", "OPENROUTER_API_KEY", "OPENROUTER_MODEL"):
        monkeypatch.setenv(name, "   ")
    monkeypatch.setenv("GROQ_API_KEY", GROQ_KEY)
    s = Settings(_env_file=None)
    assert s.llm_providers is None and s.cf_account_id is None and s.openrouter_model is None
    assert s.llm_request_deadline_s == 45.0 and s.llm_max_provider_attempts is None
    assert ids(resolve_chain(s)) == ["groq_120b"]


def test_blank_providers_only_commas_is_legacy():
    assert ids(resolve_chain(make(llm_providers=" , ,"))) == ["groq_120b"]


def test_deadline_and_attempts_validation():
    assert make().llm_request_deadline_s == 45.0
    assert make(llm_request_deadline_s=30).llm_request_deadline_s == 30.0
    with pytest.raises(ValidationError):
        make(llm_request_deadline_s=0)
    with pytest.raises(ValidationError):
        make(llm_max_provider_attempts=0)


def test_cloudflare_requires_max_tokens_and_json_mode():
    spec = BUILTIN_PROVIDERS["cf_120b"]
    assert spec.send_max_tokens is not None and spec.send_max_tokens >= 4096
    assert spec.json_mode is True and spec.model == "@cf/openai/gpt-oss-120b"
    assert spec.timeout_s >= 30   # observed 8-22 s
    cf = resolve_chain(make(llm_providers="cf_120b", **CF))[0]
    assert cf.spec.send_max_tokens == spec.send_max_tokens
    assert cf.base_url == f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/v1"


def test_registry_contents_and_status():
    assert set(BUILTIN_PROVIDERS) == {"groq_120b", "groq_20b", "cf_120b", "sambanova_120b",
                                      "openrouter_free", "gemini"}
    status = {k: v.validation_status for k, v in BUILTIN_PROVIDERS.items()}
    assert status["groq_120b"] == "verified" and status["cf_120b"] == "verified"
    assert status["groq_20b"] == "partial"
    assert status["sambanova_120b"] == "rejected" and status["openrouter_free"] == "rejected"
    assert BUILTIN_PROVIDERS["groq_120b"].quota_scope != BUILTIN_PROVIDERS["groq_20b"].quota_scope
    assert BUILTIN_PROVIDERS["groq_20b"].quota_scope.startswith("groq:")
    assert providers.BUILTIN_PROVIDERS["gemini"].validation_status == "unverified"
