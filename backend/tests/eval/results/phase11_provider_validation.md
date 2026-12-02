# Phase 11 provider validation (2026-12-02T12:24:44Z)

Single live run on one machine and day. Sanitized: no keys, no account id, no prompts, no commit text. Questions went through `RAG_Engine` on the eval fixture store (ledgerd), so retrieval, prompt and verifier are the production ones.

## Summary

| Candidate | Model used | Verdict | Failure category | Calls | q01 | q04 |
|---|---|---|---|---|---|---|
| groq_120b | `openai/gpt-oss-120b` | verified | - | 6/8 | PASS (1v/0d) | PASS (2v/2d) |
| groq_20b | `openai/gpt-oss-20b` | partial | - | 4/8 | PASS (1v/0d) | skipped |
| cf_120b | `@cf/openai/gpt-oss-120b` | verified | - | 6/8 | PASS (1v/0d) | PASS (4v/0d) |
| samba_120b | `gpt-oss-120b` | rejected | account or billing restriction | 1/8 | - | - |
| openrouter_free | `baidu/ernie-5.5-flash-preview:free` | rejected | quota exhausted | 2/6 | - | - |
| gemini | - | disabled | - | 0 | - | - |

## Groq gpt-oss-120b (baseline)

- Base URL: `https://api.groq.com/openai/v1`; requested model `openai/gpt-oss-120b`; model used `openai/gpt-oss-120b`.
- Verdict: **verified**
- Eligibility: `{"endpoints": {}, "note": "no account endpoint used; quota comes from x-ratelimit-* headers of the generation calls"}`
- Rate-limit headers (first generation): `{"x-ratelimit-limit-requests": "1000", "x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-requests": "999", "x-ratelimit-remaining-tokens": "7513", "x-ratelimit-reset-requests": "1m26.4s", "x-ratelimit-reset-tokens": "3.652s"}`
- Minimal call: status 200, 1.361 s, model echoed `openai/gpt-oss-120b`, tokens 78+48, category -
- JSON: `response_format=json_object` accepted: True; form that produced parseable JSON: json_object
  - json_object: status 200, accepted True, parsed True, 1.136 s, category -
- Parameters: response_format {"json_object_accepted": true, "json_mode_that_worked": "json_object"}; max_tokens {"accepted": true, "honored_hint": true}; reasoning_effort {"accepted": true, "note": "accepted; whether it is applied cannot be proven from one call"}
- q01: PASS; status answered; llm 1.864 s (total 2.49 s); tokens 2519+433 (reasoning 302); schema valid True; verified 1, dropped 0 []; raw citations in retrieved 1/1; cited ['a03']; gold recall 1.0; fact recall 1.0; error - (-)
- q04: PASS; status answered; llm 3.303 s (total 3.9 s); tokens 3366+1268 (reasoning 868); schema valid True; verified 2, dropped 2 ['quote_not_in_cited_evidence', 'quote_not_in_cited_evidence']; raw citations in retrieved 4/4; cited ['a07', 'a09']; gold recall 0.5; fact recall 0.75; error - (-)

## Groq gpt-oss-20b

- Base URL: `https://api.groq.com/openai/v1`; requested model `openai/gpt-oss-20b`; model used `openai/gpt-oss-20b`.
- Verdict: **partial**
- Eligibility: `{"endpoints": {}, "note": "no account endpoint used; quota comes from x-ratelimit-* headers of the generation calls"}`
- Rate-limit headers (first generation): `{"x-ratelimit-limit-requests": "1000", "x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-requests": "999", "x-ratelimit-remaining-tokens": "7752", "x-ratelimit-reset-requests": "1m26.4s", "x-ratelimit-reset-tokens": "1.859s"}`
- Minimal call: status 200, 0.944 s, model echoed `openai/gpt-oss-20b`, tokens 78+32, category -
- JSON: `response_format=json_object` accepted: True; form that produced parseable JSON: json_object
  - json_object: status 200, accepted True, parsed True, 1.119 s, category -
- Parameters: response_format {"json_object_accepted": true, "json_mode_that_worked": "json_object"}; max_tokens {"accepted": true, "honored_hint": true}; reasoning_effort {"accepted": true, "note": "accepted; whether it is applied cannot be proven from one call"}
- q01: PASS; status answered; llm 1.406 s (total 1.979 s); tokens 2501+576 (reasoning 459); schema valid True; verified 1, dropped 0 []; raw citations in retrieved 1/1; cited ['a03']; gold recall 1.0; fact recall 1.0; error - (-)
- q04: skipped (Groq token cap of 15000 reached)

## Cloudflare Workers AI gpt-oss-120b

- Base URL: `https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1`; requested model `@cf/openai/gpt-oss-120b`; model used `@cf/openai/gpt-oss-120b`.
- Verdict: **verified**
- Extra request fields on engine calls: ['max_tokens']
- Earlier run of this candidate: verdict rejected, extra fields None, category contract failure; q01: FAIL (completion tokens 256, schema valid False), q04: FAIL (completion tokens 256, schema valid False). Total generation calls across runs: 12.
- Eligibility: `{"endpoints": {"models": {"count": 0, "model_listed": false, "status": 405}, "token_verify": {"error": "", "status": 401, "token_status": null}}, "neuron_accounting": "Workers AI free tier is a daily neuron allowance. No neuron usage endpoint was queried and response headers are checked per call; see headers_seen."}`
- Rate-limit headers (first generation): `{"cf-ai-neurons": "5.29"}`
- Minimal call: status 200, 2.043 s, model echoed `@cf/openai/gpt-oss-120b`, tokens 74+43, category -
- JSON: `response_format=json_object` accepted: True; form that produced parseable JSON: json_object
  - json_object: status 200, accepted True, parsed True, 2.371 s, category -
- Parameters: response_format {"json_object_accepted": true, "json_mode_that_worked": "json_object"}; max_tokens {"accepted": true, "honored_hint": true}; reasoning_effort {"accepted": true, "note": "accepted; whether it is applied cannot be proven from one call"}
- q01: PASS; status answered; llm 8.416 s (total 9.093 s); tokens 2529+437 (reasoning None); schema valid True; verified 1, dropped 0 []; raw citations in retrieved 1/1; cited ['a03']; gold recall 1.0; fact recall 1.0; error - (-)
- q04: PASS; status answered; llm 22.014 s (total 22.695 s); tokens 3413+1407 (reasoning None); schema valid True; verified 4, dropped 0 []; raw citations in retrieved 4/4; cited ['a07', 'a08', 'a09', 'a10']; gold recall 1.0; fact recall 1.0; error - (-)

## SambaNova gpt-oss-120b

- Base URL: `https://api.sambanova.ai/v1`; requested model `gpt-oss-120b`; model used `gpt-oss-120b`.
- Verdict: **rejected**; failure category: account or billing restriction (minimal call failed: status 402: payment method required (message text omitted))
- Earlier run of this candidate: verdict rejected, extra fields None, category invalid config; no questions. Total generation calls across runs: 3.
- Eligibility: `{"endpoints": {"models": {"count": 4, "error": null, "gpt_oss_ids": ["gpt-oss-120b"], "model_listed": true, "status": 200}}, "headers_seen": {}, "model_chosen": "gpt-oss-120b"}`
- Minimal call: status 402, 1.799 s, model echoed `None`, tokens None+None, category account or billing restriction

## OpenRouter gpt-oss-120b:free

- Base URL: `https://openrouter.ai/api/v1`; requested model `openai/gpt-oss-120b:free`; model used `baidu/ernie-5.5-flash-preview:free`.
- Verdict: **rejected**; failure category: quota exhausted (minimal call failed: status 429: Provider returned error)
- Earlier run of this candidate: verdict rejected, extra fields None, category model unavailable; no questions. Total generation calls across runs: 6.
- Eligibility: `{"endpoints": {"key": {"error": null, "fields": {"is_free_tier": true, "is_provisioning_key": false, "limit": null, "limit_remaining": null, "limit_reset": null, "usage": 0.04, "usage_daily": 0.04, "usage_monthly": 0.04, "usage_weekly": 0.04}, "rate_limit": {"interval": "10s", "note": "This field is deprecated and safe to ignore.", "requests": -1}, "status": 200}, "models": {"count": 433, "preferred_listed": false, "preferred_pricing": null, "preferred_supported_parameters": null, "preferred_zero_price": false, "status": 200}}, "model_choice_reason": "preferred model not listed; replacement chosen from zero-price models with JSON output", "model_chosen": "baidu/ernie-5.5-flash-preview:free", "replacement_pricing": {"completion": "0", "prompt": "0"}}`
- Minimal call: status 429, 0.918 s, model echoed `None`, tokens None+None, category quota exhausted

## Google Gemini (OpenAI-compatible)

LLM_FALLBACK_* is commented out in backend/.env, so Gemini was not called. Previously failed about 30 calls (503 or timeout) in Phases 8 and 9; no live verified answer exists.

## Groq per-model limits

`{"groq_120b_limit_requests": "1000", "groq_120b_limit_tokens": "8000", "groq_120b_remaining_tokens_first_call": "7513", "groq_20b_limit_requests": "1000", "groq_20b_limit_tokens": "8000", "groq_20b_remaining_tokens_first_call": "7752", "separate_pool_evidence": "The 20b first call ran seconds after the 120b calls and its remaining-tokens header was 7752 of 8000, so the 120b usage did not draw on it."}`

## RECOMMENDED CHAIN

1. `groq_120b` (`openai/gpt-oss-120b`), verified, quality 0.812, mean LLM latency 2.58 s
2. `cf_120b` (`@cf/openai/gpt-oss-120b`), verified, quality 1.0, mean LLM latency 15.21 s
3. `groq_20b` (`openai/gpt-oss-20b`), partial, quality 1.0, mean LLM latency 1.41 s

Rejected:

- `samba_120b`: account or billing restriction (minimal call failed: status 402: payment method required (message text omitted))
- `openrouter_free`: quota exhausted (minimal call failed: status 429: Provider returned error)

Ordering: verified before partial, gpt-oss-120b before smaller models, then lower mean LLM latency. Quality (fact and gold-citation recall on two questions) is shown in the chain but is a single sample, so it does not reorder candidates that passed the same questions. Quota is described per candidate above; counts are single samples, not guarantees.

## Run notes

- OpenRouter: openai/gpt-oss-120b:free is not in the /models listing (the 404 text says the free variant is no longer offered; openai/gpt-oss-120b is listed only at a non-zero price and was never called). The first run's replacement picker had no text-only or :free filter and chose google/lyria-3-clip-preview, a text+audio model whose prompt and completion prices are both 0. The key's usage counter ...
- Cloudflare: the first run sent no max_tokens and both questions ended at exactly 256 completion tokens with an unparseable contract (Workers AI's default output cap). The re-run sent max_tokens=4096 on the engine calls and both questions passed. cf-ai-neurons header reported 5.29 neurons for the 78-token minimal call. The free allocation is 10,000 neurons per day per Cloudflare's pricing docs (htt...
- Groq gpt-oss-20b q04 was skipped because the run reached the 15,000 token Groq cap (about 15K tokens across both Groq models).
- SambaNova: /models lists gpt-oss-120b, but generation returns 402 (a payment method is required), so it is not usable without billing and is rejected.
