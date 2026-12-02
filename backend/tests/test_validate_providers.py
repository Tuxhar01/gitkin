"""Offline tests for tools/validate_providers.py (Requirement 60). No network, no real credentials."""
from __future__ import annotations

import fnmatch
import json
from pathlib import Path

import pytest

from tools import validate_providers as vp

ACCOUNT = "0123456789abcdef0123456789abcdef"
KEYS = ["gsk_FAKEFAKEFAKEFAKEFAKE1234", "cfTokenFAKE_1234567890", "sambaFAKEKEY-0987654321", "sk-or-v1-FAKEFAKEFAKEFAKEFAKEFAKE"]


def _red() -> vp.Redactor:
    return vp.Redactor(KEYS, ACCOUNT)


def test_redactor_removes_keys_and_account_id():
    text = (f"POST https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/v1/chat/completions "
            f"Authorization: Bearer {KEYS[1]} failed for {KEYS[0]} and {KEYS[3]}, organization org_01abcdefghij")
    out = _red().text(text, limit=1000)
    assert ACCOUNT not in out
    assert "<account_id>" in out
    for key in KEYS:
        assert key not in out
    assert "org_01abcdefghij" not in out


def test_scrub_walks_nested_structures_and_leak_check():
    red = _red()
    data = {"a": [f"x {KEYS[2]}", {"b": f"/accounts/{ACCOUNT}/ai"}], KEYS[0]: 1, "n": 5}
    clean = red.scrub(data)
    assert red.leaks(json.dumps(clean)) == []
    assert red.leaks(json.dumps(data))  # the unscrubbed data is flagged
    assert clean["a"][1]["b"] == "/accounts/<account_id>/ai"
    assert clean["n"] == 5


def test_safe_headers_keeps_rate_limit_fields_only():
    headers = {"x-ratelimit-limit-tokens": "8000", "Retry-After": "3", "Set-Cookie": "s=1", "content-type": "x",
               "Authorization": "Bearer abc", "cf-ai-neurons-used": "12"}
    out = vp.safe_headers(headers)
    assert out == {"x-ratelimit-limit-tokens": "8000", "retry-after": "3", "cf-ai-neurons-used": "12"}


def test_write_results_refuses_to_write_a_leak(tmp_path):
    red = _red()
    # A secret that scrub cannot see because it is split across a key name is still caught by the final check.
    result = {"generated_at": "t", "candidates": [], "recommended_chain": {"chain": [], "rejected": []}}
    jp, mp = vp.write_results(result, red, tmp_path)
    assert jp.exists() and mp.exists()

    class Leaky(vp.Redactor):
        def scrub(self, obj, limit=400):  # simulate a missed field
            return {"oops": KEYS[0], "candidates": [], "generated_at": "t",
                    "recommended_chain": {"chain": [], "rejected": []}}
    with pytest.raises(RuntimeError):
        vp.write_results(result, Leaky(KEYS, ACCOUNT), tmp_path)


@pytest.mark.parametrize("pricing,expected", [
    ({"prompt": "0", "completion": "0"}, True),
    ({"prompt": "0", "completion": "0", "request": "0", "image": "0"}, True),
    ({"prompt": 0, "completion": 0.0}, True),
    ({"prompt": "0.0000001", "completion": "0"}, False),
    ({"prompt": "0", "completion": "0.000002"}, False),
    ({"prompt": "-1", "completion": "-1"}, False),     # OpenRouter's variable pricing
    ({"prompt": "0"}, False),
    ({"prompt": "0", "completion": "0", "request": "0.01"}, False),
    ({"prompt": "free", "completion": "0"}, False),
    ({"prompt": True, "completion": "0"}, False),
    (None, False),
    ("0", False),
])
def test_is_zero_price(pricing, expected):
    assert vp.is_zero_price(pricing) is expected


def _model(mid, prompt="0", completion="0", params=("response_format",), ctx=1000):
    return {"id": mid, "pricing": {"prompt": prompt, "completion": completion}, "supported_parameters": list(params),
            "context_length": ctx}


def test_select_openrouter_prefers_listed_zero_price_model():
    models = [_model("openai/gpt-oss-120b:free"), _model("other/free")]
    assert vp.select_openrouter_model(models, "openai/gpt-oss-120b:free")[0] == "openai/gpt-oss-120b:free"


def test_select_openrouter_never_returns_a_priced_model():
    models = [_model("openai/gpt-oss-120b:free", prompt="0.001"), _model("paid/model", prompt="0.5", completion="1"),
              _model("free/no-json:free", params=("tools",)), _model("free/json-small:free", ctx=10), _model("free/json-big:free", ctx=99)]
    chosen, reason = vp.select_openrouter_model(models, "openai/gpt-oss-120b:free")
    assert chosen == "free/json-big:free"
    assert "not zero" in reason
    assert vp.is_zero_price(next(m for m in models if m["id"] == chosen)["pricing"])


def test_select_openrouter_prefers_gpt_oss_replacement_and_can_find_nothing():
    models = [_model("a/free-big:free", ctx=999999), _model("openai/gpt-oss-20b:free", ctx=10, params=("structured_outputs",))]
    assert vp.select_openrouter_model(models, "missing")[0] == "openai/gpt-oss-20b:free"
    assert vp.select_openrouter_model([_model("x:free", prompt="1")], "missing")[0] is None


def test_pick_sambanova_uses_only_listed_ids():
    assert vp.pick_sambanova_model(["Meta-Llama", "gpt-oss-120b"]) == "gpt-oss-120b"
    assert vp.pick_sambanova_model(["GPT-OSS-120B"]) == "GPT-OSS-120B"
    assert vp.pick_sambanova_model(["gpt-oss-120b-v2", "llama"]) == "gpt-oss-120b-v2"
    assert vp.pick_sambanova_model(["llama"]) is None


def test_budget_is_enforced():
    b = vp.Budget(2)
    b.spend()
    b.spend()
    with pytest.raises(vp.BudgetExceeded):
        b.spend()


def test_candidates_hide_account_id_in_display_url():
    env = {"CF_ACCOUNT_ID": ACCOUNT, "CF_API_TOKEN": "tok-123456", "SAMBANOVA_API_KEY": None, "OPENROUTER_API_KEY": "k-1234567"}
    cands, skipped = vp.build_candidates(env, "gsk_x123456")
    by = {c.id: c for c in cands}
    assert ACCOUNT in by["cf_120b"].base_url and ACCOUNT not in by["cf_120b"].display_url
    assert [c.id for c in cands] == ["groq_120b", "groq_20b", "cf_120b", "openrouter_free"]
    assert by["openrouter_free"].budget == vp.OPENROUTER_CALL_BUDGET
    assert skipped == [{"id": "samba_120b", "reason": "SAMBANOVA_API_KEY not set"}]


def test_gemini_is_recorded_disabled_without_a_call():
    rec = vp.gemini_record({})
    assert rec["tested"] is False and rec["verdict"] == "disabled"


def test_recommend_chain_orders_and_rejects():
    def rec(i, verdict, model, recall, lat):
        return {"id": i, "verdict": verdict, "model_used": model, "failure_category": None if verdict != "rejected" else "x",
                "questions": [{"id": "q01", "llm_latency_s": lat, "score": {"fact_recall": recall, "cited_gold_recall": recall}}]}
    chain = vp.recommend_chain([rec("small", "verified", "gpt-oss-20b", 1.0, 1), rec("slow", "verified", "gpt-oss-120b", 1.0, 9),
                                rec("fast", "verified", "gpt-oss-120b", 1.0, 2), rec("part", "partial", "gpt-oss-120b", 1.0, 1),
                                rec("bad", "rejected", "gpt-oss-120b", 0, 1)])
    assert [c["id"] for c in chain["chain"]] == ["fast", "slow", "small", "part"]
    assert [r["id"] for r in chain["rejected"]] == ["bad"]


def test_contract_checks_counts_citations():
    sha = "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d"
    raw = json.dumps({"status": "answered", "claims": [{"commits": [sha[:10], "deadbeef00"]}]})
    out = vp.contract_checks(raw, [sha])
    assert out["schema_valid"] and out["raw_citations"] == 2 and out["raw_citations_in_retrieved"] == 1
    assert vp.contract_checks("not json", [sha])["schema_valid"] is False


def test_tool_is_not_collected_by_pytest():
    assert not fnmatch.fnmatch("validate_providers.py", "test_*.py")
    assert not fnmatch.fnmatch("validate_providers.py", "*_test.py")
    assert Path(vp.__file__).parent.name == "tools"


def test_select_openrouter_skips_audio_models_and_ids_without_free_marker():
    audio = _model("google/lyria:free")
    audio["architecture"] = {"input_modalities": ["text"], "output_modalities": ["text", "audio"]}
    text = _model("vendor/chat:free")
    text["architecture"] = {"input_modalities": ["text"], "output_modalities": ["text"]}
    unmarked = _model("vendor/zero-price-no-marker", ctx=10 ** 6)
    assert vp.select_openrouter_model([audio, unmarked, text], "missing")[0] == "vendor/chat:free"
    assert vp.select_openrouter_model([audio, unmarked], "missing")[0] is None


def test_payment_required_is_a_billing_restriction():
    assert vp.categorize(402, "A payment method is required") == vp.ACCOUNT_RESTRICTION
