# Phase 9 token profile (2026-12-02T01:40:28Z)

After task 55 (dedupe, tail-diff budget, SHA line and author email removed, single END marker, tightened contract wording). Compare with `phase9_token_profile.md` (before). The live-usage columns below are reused from Phase 8 and describe the BEFORE prompts; only the offline columns reflect the new prompt.

## Method

- Prompts: built by the real `RAG_Engine.answer` against the eval fixtures through a stub chat client that records `messages` (no network). Questions: q01, q04, q07, q10, q13, q16, q19, q22.
- Token counting: **tiktoken o200k_base**. Offline counts use tiktoken o200k_base, an approximation of the Groq tokenizer for openai/gpt-oss-120b. Provider usage is authoritative for totals.
- Usage: reused from `phase8_provider_primary.json` (prompt and completion tokens per question; it does not record reasoning tokens). Reasoning split from a live sample of q01, q04 (`phase9_live_sample.json`).
- Duplicate evidence: diff lines of at least 20 stripped characters that repeat inside one commit's diff, or were already shown for an earlier commit.
- The engine adds no timeline or history text to the prompt, so that segment is 0 (history ordering is a contract rule).

## Per question: tokens by group (offline)

| id | commits | history | system persona | evidence-contract rules | JSON schema and format instructions | commit metadata | commit message bodies | diff and chunk evidence | timeline or history context | question | delimiters and nonce markers | total offline | duplicate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q01 | 5 | False | 317 (13.1%) | 573 (23.7%) | 69 (2.9%) | 334 (13.8%) | 87 (3.6%) | 868 (35.9%) | 0 (0.0%) | 14 (0.6%) | 153 (6.3%) | 2415 | 56 (2.3%) |
| q04 | 10 | True | 317 (9.5%) | 577 (17.3%) | 69 (2.1%) | 668 (20.1%) | 158 (4.7%) | 1234 (37.1%) | 0 (0.0%) | 17 (0.5%) | 287 (8.6%) | 3327 | 263 (7.9%) |
| q07 | 10 | True | 317 (9.5%) | 573 (17.1%) | 69 (2.1%) | 668 (20.0%) | 177 (5.3%) | 1259 (37.7%) | 0 (0.0%) | 17 (0.5%) | 263 (7.9%) | 3343 | 254 (7.6%) |
| q10 | 5 | False | 317 (12.6%) | 577 (23.0%) | 69 (2.7%) | 337 (13.4%) | 26 (1.0%) | 1005 (40.0%) | 0 (0.0%) | 15 (0.6%) | 167 (6.6%) | 2513 | 26 (1.0%) |
| q13 | 5 | False | 317 (18.1%) | 571 (32.6%) | 69 (3.9%) | 313 (17.8%) | 0 (0.0%) | 328 (18.7%) | 0 (0.0%) | 10 (0.6%) | 146 (8.3%) | 1754 | 37 (2.1%) |
| q16 | 5 | False | 317 (12.1%) | 571 (21.8%) | 69 (2.6%) | 329 (12.6%) | 75 (2.9%) | 1106 (42.2%) | 0 (0.0%) | 7 (0.3%) | 146 (5.6%) | 2620 | 282 (10.8%) |
| q19 | 10 | True | 317 (8.9%) | 571 (16.1%) | 69 (1.9%) | 663 (18.7%) | 151 (4.3%) | 1515 (42.7%) | 0 (0.0%) | 8 (0.2%) | 251 (7.1%) | 3545 | 190 (5.4%) |
| q22 | 5 | False | 317 (13.0%) | 573 (23.5%) | 69 (2.8%) | 325 (13.3%) | 50 (2.1%) | 936 (38.4%) | 0 (0.0%) | 13 (0.5%) | 153 (6.3%) | 2436 | 271 (11.1%) |
| **avg** | | | 317.0 (11.6%) | 573.2 (20.9%) | 69.0 (2.5%) | 454.6 (16.6%) | 90.5 (3.3%) | 1031.4 (37.6%) | 0.0 (0.0%) | 12.6 (0.5%) | 195.8 (7.1%) | 2744.1 | 172.4 (6.3%) |

## Per question: finer segments (offline tokens)

| id | system_persona | contract_rules | json_schema | meta_sha | meta_author | meta_date | meta_files | meta_subject | message_body | diff_chunk_focus | diff_commit_level | timeline_history | question | delimiters |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q01 | 317 | 573 | 69 | 116 | 25 | 100 | 46 | 47 | 87 | 799 | 69 | 0 | 14 | 153 |
| q04 | 317 | 577 | 69 | 239 | 50 | 200 | 90 | 89 | 158 | 1148 | 86 | 0 | 17 | 287 |
| q07 | 317 | 573 | 69 | 239 | 50 | 200 | 89 | 90 | 177 | 1173 | 86 | 0 | 17 | 263 |
| q10 | 317 | 577 | 69 | 118 | 25 | 100 | 55 | 39 | 26 | 746 | 259 | 0 | 15 | 167 |
| q13 | 317 | 571 | 69 | 113 | 25 | 100 | 29 | 46 | 0 | 328 | 0 | 0 | 10 | 146 |
| q16 | 317 | 571 | 69 | 114 | 25 | 100 | 42 | 48 | 75 | 1106 | 0 | 0 | 7 | 146 |
| q19 | 317 | 571 | 69 | 226 | 50 | 200 | 82 | 105 | 151 | 1386 | 129 | 0 | 8 | 251 |
| q22 | 317 | 573 | 69 | 112 | 25 | 100 | 38 | 50 | 50 | 887 | 49 | 0 | 13 | 153 |
| **avg** | 317.0 | 573.2 | 69.0 | 159.6 | 34.4 | 137.5 | 58.9 | 64.2 | 90.5 | 946.6 | 84.8 | 0.0 | 12.6 | 195.8 |

## Duplicate evidence

| id | within-commit tokens (lines) | cross-commit tokens (lines) | total duplicate | repeated hunks (tokens) |
|---|---|---|---|---|
| q01 | 8 (1) | 48 (6) | 56 | 0 (0) |
| q04 | 0 (0) | 263 (23) | 263 | 0 (0) |
| q07 | 0 (0) | 254 (22) | 254 | 0 (0) |
| q10 | 0 (0) | 26 (3) | 26 | 0 (0) |
| q13 | 0 (0) | 37 (4) | 37 | 0 (0) |
| q16 | 259 (16) | 23 (3) | 282 | 0 (0) |
| q19 | 8 (1) | 182 (20) | 190 | 0 (0) |
| q22 | 229 (14) | 42 (5) | 271 | 0 (0) |

## Live usage (Groq `usage`) versus offline estimate

| id | live prompt | live completion | reasoning | offline prompt | offline / live | live - offline | completion % of total | retry calls | chars equal to Phase 8 |
|---|---|---|---|---|---|---|---|---|---|
| q01 | 3617 | 428 | 312 | 2415 | 0.668 | 1202 | 10.6 | 0 | False |
| q04 | 4714 | 1880 | 1022 | 3327 | 0.706 | 1387 | 28.5 | 0 | False |
| q07 | 4781 | 495 | None | 3343 | 0.699 | 1438 | 9.4 | 0 | False |
| q10 | 3202 | 364 | None | 2513 | 0.785 | 689 | 10.2 | 0 | False |
| q13 | 2447 | 123 | None | 1754 | 0.717 | 693 | 4.8 | 0 | False |
| q16 | 3628 | 701 | None | 2620 | 0.722 | 1008 | 16.2 | 0 | False |
| q19 | 4920 | 748 | None | 3545 | 0.721 | 1375 | 13.2 | 0 | False |
| q22 | 3258 | 491 | None | 2436 | 0.748 | 822 | 13.1 | 0 | False |
| **avg** | 3820.9 | 653.8 | | 2744.1 | 0.7 | 1076.8 | | | |

## Live sample: reasoning and JSON overhead

| id | calls | plain-text retries | prompt | completion | reasoning | visible reply (offline count) | JSON syntax tokens (%) | finish |
|---|---|---|---|---|---|---|---|---|
| q01 | 1 | 0 | 3643 | 415 | 312 | 91 | 24 (26.4%) | stop |
| q04 | 1 | 0 | 4737 | 1297 | 1022 | 266 | 64 (24.1%) | stop |

## Ranked contributors (average over the questions)

| rank | group | avg tokens | share of offline prompt |
|---|---|---|---|
| 1 | diff and chunk evidence | 1031.4 | 37.6% |
| 2 | evidence-contract rules | 573.2 | 20.9% |
| 3 | commit metadata | 454.6 | 16.6% |
| 4 | system persona | 317.0 | 11.6% |
| 5 | delimiters and nonce markers | 195.8 | 7.1% |
| 6 | commit message bodies | 90.5 | 3.3% |
| 7 | JSON schema and format instructions | 69.0 | 2.5% |
| 8 | question | 12.6 | 0.5% |
| 9 | timeline or history context | 0.0 | 0.0% |

Finer segments:

| rank | segment | avg tokens | share |
|---|---|---|---|
| 1 | diff_chunk_focus | 946.6 | 34.5% |
| 2 | contract_rules | 573.2 | 20.9% |
| 3 | system_persona | 317.0 | 11.6% |
| 4 | delimiters | 195.8 | 7.1% |
| 5 | meta_sha | 159.6 | 5.8% |
| 6 | meta_date | 137.5 | 5.0% |
| 7 | message_body | 90.5 | 3.3% |
| 8 | diff_commit_level | 84.8 | 3.1% |
| 9 | json_schema | 69.0 | 2.5% |
| 10 | meta_subject | 64.2 | 2.3% |
| 11 | meta_files | 58.9 | 2.1% |
| 12 | meta_author | 34.4 | 1.3% |
| 13 | question | 12.6 | 0.5% |
| 14 | timeline_history | 0.0 | 0.0% |

## Single-commit versus history (multi-commit) questions

| bucket | ids | avg commits | avg offline tokens | avg duplicate | avg live prompt | avg live completion | diff share | metadata share |
|---|---|---|---|---|---|---|---|---|
| non-history | q01 q10 q13 q16 q22 | 5.0 | 2347.6 | 134.4 | 3230.4 | 421.4 | 35.0% | 14.2% |
| history | q04 q07 q19 | 10.0 | 3405.0 | 235.7 | 4805.0 | 1041.0 | 39.2% | 19.6% |
