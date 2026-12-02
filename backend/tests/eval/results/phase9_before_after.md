# Phase 9 before and after, live Groq (`openai/gpt-oss-120b`) (2026-12-02T02:45:30Z)

Only observed numbers. Scores come from the frozen `scoring.py` on `questions.json` v2. Every answer went through `RAG_Engine.answer` and the Evidence_Verifier, fallback key cleared. Regenerate with `python -m tests.eval.report_phase9_before_after`.

## Runs

| Run | Engine | `LLM_REASONING_EFFORT` | Questions | Usage metered | File | Generated |
|---|---|---|---|---|---|---|
| before | Phase 8 | unset | q01, q04, q07, q10, q13, q16, q19, q22 | yes | `phase8_provider_primary.json` | 2026-11-30T08:46:26Z |
| A1 | Phase 9 | unset | q01, q04, q07, q10, q13, q16, q19, q22 | no | `phase9_after_primary_rep1_unmetered.json` | 2026-12-02T02:25:46Z |
| A2 | Phase 9 | unset | q04, q10 | yes | `phase9_after_primary_rep2.json` | 2026-12-02T02:36:09Z |
| B | Phase 9 | low | q01, q04, q07, q10, q13, q16, q19, q22 | yes | `phase9_after_low.json` | 2026-12-02T02:32:42Z |

Run A1 recorded no usage: since task 56 the engine reads the response through `with_raw_response.create`, which the harness meter did not wrap. The meter was fixed before runs B and A2. A1's quality, prompt hashes and latency are valid.

## Tokens per question

Prompt tokens after = run B's reported prompt tokens. Runs A1 and B have identical nonce-free prompt hashes on all 8 questions, so config A sends the same prompt.

| id | before prompt | after prompt | change | A=B hash | before completion | A2 completion (reasoning) | B completion (reasoning) | before total | A2 total | B total |
|---|---|---|---|---|---|---|---|---|---|---|
| q01 | 3617 | 2510 | -1107 (-30.6%) | True | 428 | - | 196 (61) | 4045 | - | 2706 |
| q04 | 4714 | 3380 | -1334 (-28.3%) | True | 1880 | 1225 (957) | 704 (255) | 6594 | 4647 | 4084 |
| q07 | 4781 | 3408 | -1373 (-28.7%) | True | 495 | - | 339 (189) | 5276 | - | 3747 |
| q10 | 3202 | 2600 | -602 (-18.8%) | True | 364 | 428 (326) | 149 (47) | 3566 | 3019 | 2749 |
| q13 | 2447 | 1861 | -586 (-23.9%) | True | 123 | - | 53 (19) | 2570 | - | 1914 |
| q16 | 3628 | 2724 | -904 (-24.9%) | True | 701 | - | 268 (186) | 4329 | - | 2992 |
| q19 | 4920 | 3627 | -1293 (-26.3%) | True | 748 | - | 220 (117) | 5668 | - | 3847 |
| q22 | 3258 | 2538 | -720 (-22.1%) | True | 491 | - | 156 (54) | 3749 | - | 2694 |
| **total** | **30567** | **22648** | **-7919 (-25.9%)** | | **5230** | - | **2085** | **35797** | - | **24733** |

- Prompt tokens (deterministic): 30567 to 22648, down 7919 (25.9%). Average per question 3821 to 2831.
- Total tokens, before vs config B: 35797 to 24733, down 11064 (30.9%); about 4475 to 3092 per question. Completion tokens fell 60.1%.
- Total tokens for config A over 8 questions: not observed (A1 unmetered).

## Quality and latency (8 questions)

| Metric | before (Phase 8) | A1 (Phase 9, effort unset) | B (Phase 9, effort low) |
|---|---|---|---|
| citation precision (gold) | 0.857 | 0.929 | 0.857 |
| citation recall (gold) | 0.75 | 0.929 | 0.75 |
| fact recall | 0.964 | 1.0 | 1.0 |
| refusal accuracy | 1.0 | 1.0 | 1.0 |
| partial handling accuracy | 1.0 | 1.0 | 1.0 |
| verified claims | 11 | 12 | 10 |
| dropped claims | 1 | 0 | 1 |
| latency p50 s | 2.05 | 2.295 | 1.257 |
| latency p95 s | 4.883 | 3.594 | 2.168 |
| provider errors | 0 | 0 | 0 |

## Spread on q04 and q10 (config A repeated)

| Metric | before | A1 | A2 | B |
|---|---|---|---|---|
| citation precision (gold) | 1.0 | 1.0 | 1.0 | 1.0 |
| citation recall (gold) | 0.875 | 1.0 | 1.0 | 0.875 |
| fact recall | 0.875 | 1.0 | 1.0 | 1.0 |
| refusal accuracy | 1.0 | 1.0 | 1.0 | 1.0 |
| partial handling accuracy | 1.0 | 1.0 | 1.0 | 1.0 |
| verified claims | 4 | 5 | 5 | 4 |
| dropped claims | 1 | 0 | 0 | 1 |
| latency p50 s | 1.531 | 1.522 | 1.549 | 1.026 |
| latency p95 s | 4.883 | 3.594 | 3.17 | 2.168 |
| provider errors | 0 | 0 | 0 | 0 |

| id | before completion | A2 completion | B completion | A2 prompt | B prompt |
|---|---|---|---|---|---|
| q04 | 1880 | 1225 | 704 | 3422 | 3380 |
| q10 | 364 | 428 | 149 | 2591 | 2600 |

## Answers per question

| id | gold | run | status | cited | verified | dropped | fact recall |
|---|---|---|---|---|---|---|---|
| q01 | a03 | before | answered | a03 | 1 | 0 | 1.0 |
| q01 | a03 | A1 | answered | a03 | 1 | 0 | 1.0 |
| q01 | a03 | B | answered | a03 | 1 | 0 | 1.0 |
| q04 * | a07 a08 a09 a10 | before | answered | a07 a08 a09 | 3 | 1 (quote_not_in_cited_evidence) | 0.75 |
| q04 * | a07 a08 a09 a10 | A1 | answered | a07 a08 a09 a10 | 4 | 0 | 1.0 |
| q04 * | a07 a08 a09 a10 | A2 | answered | a07 a08 a09 a10 | 4 | 0 | 1.0 |
| q04 * | a07 a08 a09 a10 | B | answered | a07 a08 a10 | 3 | 1 (quote_not_in_cited_evidence) | 1.0 |
| q07 | a04 a05 | before | answered | a04 a05 | 2 | 0 | 1.0 |
| q07 | a04 a05 | A1 | answered | a04 a05 | 2 | 0 | 1.0 |
| q07 | a04 a05 | B | answered | a04 a05 | 2 | 0 | 1.0 |
| q10 | a16 | before | partial | a16 | 1 | 0 | 1.0 |
| q10 | a16 | A1 | partial | a16 | 1 | 0 | 1.0 |
| q10 | a16 | A2 | partial | a16 | 1 | 0 | 1.0 |
| q10 | a16 | B | partial | a16 | 1 | 0 | 1.0 |
| q13 | - | before | unknown | - | 0 | 0 | - |
| q13 | - | A1 | unknown | - | 0 | 0 | - |
| q13 | - | B | unknown | - | 0 | 0 | - |
| q16 * | a19 a03 | before | partial | a19 | 2 | 0 | 1.0 |
| q16 * | a19 a03 | A1 | partial | a19 | 2 | 0 | 1.0 |
| q16 * | a19 a03 | B | answered | a19 | 1 | 0 | 1.0 |
| q19 * | a03 | before | answered | a19 | 1 | 0 | 1.0 |
| q19 * | a03 | A1 | answered | a19 a03 | 1 | 0 | 1.0 |
| q19 * | a03 | B | answered | a19 | 1 | 0 | 1.0 |
| q22 | a22 | before | answered | a22 | 1 | 0 | 1.0 |
| q22 | a22 | A1 | answered | a22 | 1 | 0 | 1.0 |
| q22 | a22 | B | answered | a22 | 1 | 0 | 1.0 |

`*` marks a question whose status, citations or claim counts differ between runs.

## Engineering change versus run-to-run variance

- **Prompt tokens are an engineering result.** The prompt is the same on every run apart from the nonce. A1 and B have identical nonce-free hashes, and the prompt character counts equal the offline `phase9_token_profile_after.json` values on all 8 questions. Groq's reported prompt tokens for one hash differ by at most 42 (q04: 3422 in A2, 3380 in B; q10: 2591 vs 2600). This comes from the random nonce tokenising differently and from the reasoning-level header that Groq adds. It is about 1.3% and does not change the 25.9% reduction.
- **Completion tokens, reasoning tokens and answer quality vary between runs.** One run per config cannot separate model variance from the change. Config A repeated on q04 gave 1225 completion tokens against 1880 before, with the effort setting unchanged. On q10 it gave 428 against 364 before. Part of any completion difference between before and A is therefore noise. B was lower than both A2 samples on both questions (704 and 149).
- **Quality, A versus before.** No metric dropped. q04 cited all 4 gold commits in A1 and A2 (before: 3 of 4, with 1 claim dropped). q19 additionally cited the gold a03 in A1. With 1 to 2 samples per question this is consistent with the change, but it does not prove it.
- **Quality, B versus A.** B's citation precision (0.857) and recall (0.75) are below A1's (0.929 and 0.929) and equal to before. On q04, B lost the a09 claim to the verifier (`quote_not_in_cited_evidence`), which is the failure seen before. On q19, B did not cite the gold a03. On q16, B returned `answered` with 1 verified claim where A1 and before returned `partial` with 2. Fact recall stayed at 1.0 and refusal accuracy at 1.0. This is one run, so the drop may be variance, but it is a flagged quality drop.
- **Latency.** B was the fastest (p50 1.257 s, p95 2.168 s), in line with fewer reasoning tokens. A1's p95 (3.594 s) is below before (4.883 s), and its p50 (2.295 s) is slightly above (2.05 s).
- **Provider errors.** None in any run: no 429, no 503, no timeout.

## Recommendation

- `LLM_REASONING_EFFORT`: keep unset (no code default change). With `low`, completions were 3,145 tokens below before over 8 questions (about 390 per question). Against config A, only q04 and q10 were measured: 853 against 1653 completion tokens. `low` also cut latency. In its one run it also matched or fell below A1 on q04, q16 and q19 citations. The quality cost is not yet ruled out, so it is not shown to be free. Owners who are short of quota can set `low` and accept that risk. Re-measure with repeats before making it a default.
- `LLM_MAX_OUTPUT_TOKENS`: keep unset. The largest observed completion in Phase 9 was 1225 tokens (q04, A2), and 1880 in Phase 8. A cap low enough to save tokens (for example 800) would truncate q04-style multi-commit answers mid-JSON. A cap of 2048 or more would not have changed any observed answer, so it only bounds the worst case. Nothing measured here justifies a value.
- The prompt reduction (25.9%, deterministic) is the change that holds; it needs no setting.

## Skipped

- real-repo itsdangerous questions (3): quota: about 60K Groq tokens already used by this task (run A1 was unmetered and had to be repeated in part); 3 questions would add about 13-17K and exceed the 65K task budget that keeps task 58's 60K session possible.
- forced-failover total latency: blocked: task 53 found no working fallback (gemini-3.8-flash returned 503 or timed out).
- config A repeat on all 8 questions: quota; repeated q04 and q10 only.

## Groq tokens used by task 57

- A1: not metered (estimate about 27K: 22,648 prompt tokens by hash identity plus completions).
- B: 24733 (reported).
- A2: 7666 (reported).

