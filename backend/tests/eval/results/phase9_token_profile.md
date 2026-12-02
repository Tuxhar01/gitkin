# Phase 9 token profile (2026-12-01T22:46:56Z)

Measurement only. No prompt or engine code changed.

## Method

- Prompts: built by the real `RAG_Engine.answer` against the eval fixtures through a stub chat client that records `messages` (no network). Questions: q01, q04, q07, q10, q13, q16, q19, q22.
- Token counting: **tiktoken o200k_base**. Offline counts use tiktoken o200k_base, an approximation of the Groq tokenizer for openai/gpt-oss-120b. Provider usage is authoritative for totals.
- Usage: reused from `phase8_provider_primary.json` (prompt and completion tokens per question; it does not record reasoning tokens). Reasoning split from a live sample of q01, q04 (`phase9_live_sample.json`).
- Duplicate evidence: diff lines of at least 20 stripped characters that repeat inside one commit's diff, or were already shown for an earlier commit.
- The engine adds no timeline or history text to the prompt, so that segment is 0 (history ordering is a contract rule).

## Per question: tokens by group (offline)

| id | commits | history | system persona | evidence-contract rules | JSON schema and format instructions | commit metadata | commit message bodies | diff and chunk evidence | timeline or history context | question | delimiters and nonce markers | total offline | duplicate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q01 | 5 | False | 317 (8.9%) | 580 (16.3%) | 69 (1.9%) | 382 (10.8%) | 87 (2.4%) | 1756 (49.4%) | 0 (0.0%) | 14 (0.4%) | 347 (9.8%) | 3552 | 692 (19.5%) |
| q04 | 10 | True | 317 (6.9%) | 572 (12.5%) | 69 (1.5%) | 766 (16.7%) | 158 (3.4%) | 2110 (45.9%) | 0 (0.0%) | 17 (0.4%) | 584 (12.7%) | 4593 | 967 (21.1%) |
| q07 | 10 | True | 317 (6.8%) | 570 (12.3%) | 69 (1.5%) | 767 (16.5%) | 177 (3.8%) | 2159 (46.5%) | 0 (0.0%) | 17 (0.4%) | 564 (12.2%) | 4640 | 959 (20.7%) |
| q10 | 5 | False | 317 (10.3%) | 572 (18.6%) | 69 (2.2%) | 385 (12.5%) | 26 (0.8%) | 1381 (45.0%) | 0 (0.0%) | 15 (0.5%) | 303 (9.9%) | 3068 | 326 (10.6%) |
| q13 | 5 | False | 317 (13.6%) | 574 (24.5%) | 69 (2.9%) | 361 (15.4%) | 0 (0.0%) | 699 (29.9%) | 0 (0.0%) | 10 (0.4%) | 309 (13.2%) | 2339 | 279 (11.9%) |
| q16 | 5 | False | 317 (9.0%) | 574 (16.3%) | 69 (2.0%) | 377 (10.7%) | 75 (2.1%) | 1780 (50.7%) | 0 (0.0%) | 7 (0.2%) | 312 (8.9%) | 3511 | 846 (24.1%) |
| q19 | 10 | True | 317 (6.5%) | 574 (11.8%) | 69 (1.4%) | 759 (15.6%) | 151 (3.1%) | 2396 (49.2%) | 0 (0.0%) | 8 (0.2%) | 592 (12.2%) | 4866 | 910 (18.7%) |
| q22 | 5 | False | 317 (10.1%) | 572 (18.2%) | 69 (2.2%) | 374 (11.9%) | 50 (1.6%) | 1449 (46.1%) | 0 (0.0%) | 13 (0.4%) | 298 (9.5%) | 3142 | 682 (21.7%) |
| **avg** | | | 317.0 (8.5%) | 573.5 (15.4%) | 69.0 (1.9%) | 521.4 (14.0%) | 90.5 (2.4%) | 1716.2 (46.2%) | 0.0 (0.0%) | 12.6 (0.3%) | 413.6 (11.1%) | 3713.9 | 707.6 (19.1%) |

## Per question: finer segments (offline tokens)

| id | system_persona | contract_rules | json_schema | meta_sha | meta_author | meta_date | meta_files | meta_subject | message_body | diff_chunk_focus | diff_commit_level | timeline_history | question | delimiters |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q01 | 317 | 580 | 69 | 134 | 55 | 100 | 46 | 47 | 87 | 794 | 962 | 0 | 14 | 347 |
| q04 | 317 | 572 | 69 | 277 | 110 | 200 | 90 | 89 | 158 | 1143 | 967 | 0 | 17 | 584 |
| q07 | 317 | 570 | 69 | 278 | 110 | 200 | 89 | 90 | 177 | 1168 | 991 | 0 | 17 | 564 |
| q10 | 317 | 572 | 69 | 136 | 55 | 100 | 55 | 39 | 26 | 746 | 635 | 0 | 15 | 303 |
| q13 | 317 | 574 | 69 | 131 | 55 | 100 | 29 | 46 | 0 | 328 | 371 | 0 | 10 | 309 |
| q16 | 317 | 574 | 69 | 132 | 55 | 100 | 42 | 48 | 75 | 1207 | 573 | 0 | 7 | 312 |
| q19 | 317 | 574 | 69 | 262 | 110 | 200 | 82 | 105 | 151 | 1386 | 1010 | 0 | 8 | 592 |
| q22 | 317 | 572 | 69 | 131 | 55 | 100 | 38 | 50 | 50 | 882 | 567 | 0 | 13 | 298 |
| **avg** | 317.0 | 573.5 | 69.0 | 185.1 | 75.6 | 137.5 | 58.9 | 64.2 | 90.5 | 956.8 | 759.5 | 0.0 | 12.6 | 413.6 |

## Duplicate evidence

| id | within-commit tokens (lines) | cross-commit tokens (lines) | total duplicate | repeated hunks (tokens) |
|---|---|---|---|---|
| q01 | 585 (60) | 107 (9) | 692 | 1 (26) |
| q04 | 602 (52) | 365 (29) | 967 | 0 (0) |
| q07 | 619 (52) | 340 (27) | 959 | 0 (0) |
| q10 | 275 (24) | 51 (4) | 326 | 0 (0) |
| q13 | 218 (20) | 61 (6) | 279 | 0 (0) |
| q16 | 796 (64) | 50 (4) | 846 | 1 (26) |
| q19 | 648 (54) | 262 (25) | 910 | 0 (0) |
| q22 | 621 (48) | 61 (6) | 682 | 0 (0) |

## Live usage (Groq `usage`) versus offline estimate

| id | live prompt | live completion | reasoning | offline prompt | offline / live | live - offline | completion % of total | retry calls | chars equal to Phase 8 |
|---|---|---|---|---|---|---|---|---|---|
| q01 | 3617 | 428 | 312 | 3552 | 0.982 | 65 | 10.6 | 0 | True |
| q04 | 4714 | 1880 | 1022 | 4593 | 0.974 | 121 | 28.5 | 0 | True |
| q07 | 4781 | 495 | None | 4640 | 0.971 | 141 | 9.4 | 0 | True |
| q10 | 3202 | 364 | None | 3068 | 0.958 | 134 | 10.2 | 0 | True |
| q13 | 2447 | 123 | None | 2339 | 0.956 | 108 | 4.8 | 0 | True |
| q16 | 3628 | 701 | None | 3511 | 0.968 | 117 | 16.2 | 0 | True |
| q19 | 4920 | 748 | None | 4866 | 0.989 | 54 | 13.2 | 0 | True |
| q22 | 3258 | 491 | None | 3142 | 0.964 | 116 | 13.1 | 0 | True |
| **avg** | 3820.9 | 653.8 | | 3713.9 | 1.0 | 107.0 | | | |

## Live sample: reasoning and JSON overhead

| id | calls | plain-text retries | prompt | completion | reasoning | visible reply (offline count) | JSON syntax tokens (%) | finish |
|---|---|---|---|---|---|---|---|---|
| q01 | 1 | 0 | 3643 | 415 | 312 | 91 | 24 (26.4%) | stop |
| q04 | 1 | 0 | 4737 | 1297 | 1022 | 266 | 64 (24.1%) | stop |

## Ranked contributors (average over the questions)

| rank | group | avg tokens | share of offline prompt |
|---|---|---|---|
| 1 | diff and chunk evidence | 1716.2 | 46.2% |
| 2 | evidence-contract rules | 573.5 | 15.4% |
| 3 | commit metadata | 521.4 | 14.0% |
| 4 | delimiters and nonce markers | 413.6 | 11.1% |
| 5 | system persona | 317.0 | 8.5% |
| 6 | commit message bodies | 90.5 | 2.4% |
| 7 | JSON schema and format instructions | 69.0 | 1.9% |
| 8 | question | 12.6 | 0.3% |
| 9 | timeline or history context | 0.0 | 0.0% |

Finer segments:

| rank | segment | avg tokens | share |
|---|---|---|---|
| 1 | diff_chunk_focus | 956.8 | 25.8% |
| 2 | diff_commit_level | 759.5 | 20.5% |
| 3 | contract_rules | 573.5 | 15.4% |
| 4 | delimiters | 413.6 | 11.1% |
| 5 | system_persona | 317.0 | 8.5% |
| 6 | meta_sha | 185.1 | 5.0% |
| 7 | meta_date | 137.5 | 3.7% |
| 8 | message_body | 90.5 | 2.4% |
| 9 | meta_author | 75.6 | 2.0% |
| 10 | json_schema | 69.0 | 1.9% |
| 11 | meta_subject | 64.2 | 1.7% |
| 12 | meta_files | 58.9 | 1.6% |
| 13 | question | 12.6 | 0.3% |
| 14 | timeline_history | 0.0 | 0.0% |

## Single-commit versus history (multi-commit) questions

| bucket | ids | avg commits | avg offline tokens | avg duplicate | avg live prompt | avg live completion | diff share | metadata share |
|---|---|---|---|---|---|---|---|---|
| non-history | q01 q10 q13 q16 q22 | 5.0 | 3122.4 | 565.0 | 3230.4 | 421.4 | 44.2% | 12.3% |
| history | q04 q07 q19 | 10.0 | 4699.7 | 945.3 | 4805.0 | 1041.0 | 47.2% | 16.3% |

## Optimisation candidates (each tied to a number above)

1. Diff and chunk evidence is 46.2% of the offline prompt (avg 1716.2 tokens). Chunk-focus 956.8 + commit-level 759.5. Per-commit diff budgets (MAX_DIFF_CHARS 2000, HISTORY_DIFF_CHARS 1100) and the number of commits sent are the main lever.
2. Duplicate evidence averages 707.6 tokens (19.1% of the prompt): lines repeated within a commit's diff or already shown for an earlier commit. Removing them is lossless for the verifier only if the verifier text (`_verification_text`) is built from the original, not the deduplicated, text.
3. Fixed instructions (persona + contract + schema) are 959.5 tokens on every call (25.8% of the average prompt): persona 317.0, rules 573.5, schema 69.0. Tightening wording gives a small, constant saving; the quote and SHA rules the verifier depends on must stay.
4. Commit metadata is 521.4 tokens (14.0%): files lists 58.9, author line 75.6 (name and email), date 137.5, sha 185.1. The email in the author line is not cited or verified text.
5. Delimiters and nonce markers are 413.6 tokens (11.1%): small, a poor target and a security control.
6. Each commit's 40-hex SHA is sent twice, in the `sha=` evidence marker and the `SHA:` line. The SHA line costs 185.1 tokens on average, so the marker repeats about as much inside the delimiters group, and the random nonce is also sent twice per commit. A per-commit marker without the SHA, or a single SHA mention, would cut part of the 413.6 delimiter tokens; the verifier maps citations by SHA, so this needs a test.
7. Reasoning tokens are 1334 of 1712 completion tokens (77.9%) in the live sample (q01, q04); the visible JSON reply is about 357 tokens, of which 88 (24.6%) is JSON syntax. Output spend is therefore a reasoning-effort question, not a JSON-format one. Completion is 653.8 tokens against 3820.9 prompt tokens (Phase 8 averages).
