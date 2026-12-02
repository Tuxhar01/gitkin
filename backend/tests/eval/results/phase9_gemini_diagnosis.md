# Phase 9 Gemini diagnosis

Run at 2026-12-01 22:36 UTC. Configured model: `gemini-3.8-flash`. Provider calls used: 7 of 15.
Keys were sent only in headers; error text is sanitized and truncated.

## Calls

| # | Style | Operation | Model | HTTP | Provider status | Category | Latency ms | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | compat | models.list | - | 200 | - | - | 539 | success |
| 2 | compat | chat.completions | gemini-3.8-flash | 200 | - | - | 3834 | success |
| 3 | native | models.list | - | 200 | - | - | 293 | success |
| 4 | native | generateContent | gemini-3.8-flash | 503 | UNAVAILABLE | provider overload | 1303 | failure |
| 4 | native | generateContent | gemini-3.8-flash | 200 | - | - | 4934 | success |
| 5 | native | generateContent | gemini-3.8-flash | 503 | UNAVAILABLE | provider overload | 3600 | failure |
| 5 | native | generateContent | gemini-3.8-flash | 503 | UNAVAILABLE | provider overload | 3017 | failure |

## Sanitized error text

- check 4, native generateContent, gemini-3.8-flash: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.
- check 5, native generateContent, gemini-3.8-flash: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.
- check 5, native generateContent, gemini-3.8-flash: This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later. (retry)

## Findings

- Compat discovery: 65 models; configured model listed: True.
- Compat generation: worked.
- Native discovery: 65 models; 49 support generateContent; configured model among them: True.
- Native generation worked for: gemini-3.8-flash.
- Native structured JSON output: failed on gemini-3.8-flash.

## Outcome

**compat works and native works**
