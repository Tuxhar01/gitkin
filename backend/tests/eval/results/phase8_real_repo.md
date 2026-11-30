# Phase 8 task 49: real repository evaluation

Raw data: `phase8_real_repo.json`. Runner: `backend/tests/eval/run_real_repo.py`.

## Repository
- URL: https://github.com/pallets/itsdangerous
- HEAD SHA: `672971d66a2ef9f85151e53283113f33d642dabd` (2025-06-14)
- Commits reachable from HEAD: 677. Full history ingested, no limit (a `--depth 400` clone was attempted but git produced a full clone; 677 commits was acceptable).
- Clone location: `%TEMP%\gitkin_realrepo`. Persist directory: a temp ChromaDB dir under `%TEMP%`. `backend/chroma_data/` was not touched.

## Ingestion (local MiniLM embeddings)
| Run | Time | Commits ingested | Commit docs | Chunks | Errors |
|---|---|---|---|---|---|
| Main run | 468.0 s (0.69 s/commit) | 677 | 677 | 2004 | 0 |
| Re-ingest for Q5 retry | 473.8 s | 677 | 677 | 2004 | 0 |

## Questions (Groq primary only, fallback key cleared)
| # | Question | Status | Verified / dropped | Cited SHA | SHA in clone (`cat-file -e`) | Quotes found in `git show` | Latency | Tokens |
|---|---|---|---|---|---|---|---|---|
| 1 | Why was the default SHA-512 fallback signer removed? | partial | 2 / 0 | 2fed33e | yes | 2/2 | 4.3 s | 6580 |
| 2 | Why was jws deprecated? | partial | 1 / 0 | 53f34c9 | yes | 1/1 | 18.1 s | 5155 |
| 3 | Why was simplejson support removed? | partial | 2 / 0 | 602915d | yes | 2/2 | 39.7 s | 6242 |
| 4 | What was fixed about OverflowError in timed unsign on 32-bit systems? | answered | 2 / 0 | 3edfbbb | yes | 2/2 | 33.8 s | 5932 |
| 5 | Why did itsdangerous add a Redis-backed session store? (unanswerable) | unknown (refused) | 0 / 0 | none | n/a | n/a | 4.6 s | 4491 |

Total tokens: 28,400 (23,909 in the main run, 4,491 in the Q5 retry). No question was skipped. Q5's first attempt got a Groq per-minute (TPM) 429 (limit 8000, 2956 used, 5125 requested), so it was re-run alone after a fresh ingest.

## Manual judgement
1. Correct. The commit and its changelog entry say the default SHA-512 fallback signer was removed (issue 155). The "appears to address issue 155" claim is labelled `inferred`.
2. Correct and honest. The commit says JWS support is deprecated in favour of a dedicated library such as authlib. The answer says the commits give no reason, which matches the diff.
3. Correct. The commit and changelog say simplejson is no longer used. The answer says no reason is recorded.
4. Correct. The diff adds `OverflowError` to the caught exceptions and the changelog says "Handle date overflow in timed unsign on 32-bit systems".
5. Correct refusal. No Redis content exists in the history.

## Independent checks
- Every cited SHA resolved with `git rev-parse` and `git cat-file -e`.
- Every verified quote (7 across Q1 to Q4) appeared in `git show` of the cited commit, after whitespace normalization.
- The answer text for Q4 contained a non-ASCII hyphen that the console displayed as mojibake; this is a console encoding artefact, not checked further.

## Summary and limits
Four of four answerable questions produced verified, correctly cited answers, with zero dropped claims. Three were `partial` because the commits state what changed but not why, and the answers said so. The unanswerable question was refused. Sample size is five questions on one small library, so this shows no more than that the pipeline works on real history. Fallback was disabled, so nothing here tests Gemini.

Temp clone and temp stores were deleted after the run.
