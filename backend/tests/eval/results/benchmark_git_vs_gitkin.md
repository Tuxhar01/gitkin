# Benchmark: conventional Git investigation vs GitKin (2026-12-04)

Six questions about [pallets/itsdangerous](https://github.com/pallets/itsdangerous) at the pinned commit `672971d66a2ef9f85151e53283113f33d642dabd` (677 commits), the same repository as the hosted demo. One run on one machine and day. It is evidence, not a benchmark suite: n = 6, and live model answers vary between runs.

Files:
- [benchmark_git_vs_gitkin_reference.json](benchmark_git_vs_gitkin_reference.json): questions, reference answers and gold commits, written **before** GitKin was run.
- [benchmark_git_vs_gitkin_conventional_commands.json](benchmark_git_vs_gitkin_conventional_commands.json): every git command of the conventional baseline, with execution time.
- [benchmark_git_vs_gitkin_raw.json](benchmark_git_vs_gitkin_raw.json): GitKin's full output per question (answer, verified and dropped claims, cited SHAs, quote checks, sanitized provider log lines).
- Runner: [`backend/tests/eval/run_git_vs_gitkin.py`](../run_git_vs_gitkin.py) (manual live tool, never collected by pytest).

## Method

**Questions** (one per category):

| ID | Category | Question | Gold commits |
|---|---|---|---|
| Q1 | Historical evolution | How did fallback signer support evolve over time? | `f966a62`, `6c58e96`, `d79c74a`, `2fed33e` |
| Q2 | Introduction of a feature | When was key rotation support introduced, and how does it work? | `e22b352`, `9b7b635` |
| Q3 | Removal or deprecation | Why was JSONWebSignatureSerializer deprecated and removed? | `53f34c9`, `506ca21` |
| Q4 | Cross-commit reasoning | Why was the default signing algorithm switched back to SHA-1 in 1.1.0, and how were existing SHA-512 signatures kept valid? | `f966a62`, `d79c74a` |
| Q5 | Documented rationale | Why was the default intermediate hash changed from SHA-1 to SHA-512? | `9f73bc2` |
| Q6 | Insufficient evidence | Why did itsdangerous add a Redis-backed session store? | none (expected refusal) |

Merge commits that carry the same change (`af4856a`, `920993c`, `a361058`, `2881d93`, `b11475a`) count as equivalent to the commits they merge. Some closely related commits are "acceptable extras" (for example `8b15506`, which documents the SHA-512 default). Both lists are in the reference file.

**Workflow 1, conventional Git (agent-assisted baseline).** An AI agent (the same Kiro session that ran this benchmark) investigated each question with `git log --grep`, `git log -S` (pickaxe), `git show`, `--stat`, `--name-status` and the release notes in `CHANGES.rst`, and wrote the reference answers from what it found. This is **not a human usability study**. Command execution time was measured, but the agent's reading and reasoning time between commands was not.

**Workflow 2, GitKin.** The existing engine was run unchanged:
- **Indexing:** the whole history was indexed once into a temporary ChromaDB store (never `backend/chroma_data`), with local MiniLM embeddings.
- **Questions:** each question got exactly one `RAG_Engine.answer` call. The runner adds no retries, and the engine's own provider chain stays bounded by its 45 s deadline.
- **Configuration:** the production provider configuration from `backend/.env` was used (`LLM_PROVIDERS=groq_120b,cf_120b,groq_20b`), with the answer cache forced off. There was an 8 s pause between questions for free-tier token windows.
- **Checks:** cited SHAs were resolved with `git rev-parse` and quotes were checked against `git show`. Correctness was then judged by hand against the reference answers.

## Results

**Indexing (one-off, GitKin only):** 476.2 s for 677 commits: 677 commit documents and 2,004 hunk chunks, with 0 errors.

**GitKin per question:**

| ID | Status | Latency | Provider that answered | Gold coverage | Verified / dropped claims | Judgement |
|---|---|---|---|---|---|---|
| Q1 | answered | 7.1 s | groq_120b | 3 of 4 (missed `f966a62`) | 4 / 1 | Mostly correct. Correct sequence 6c58e96 to d79c74a to 2fed33e; missed the Serializer-level introduction in f966a62; one extra, accurate but low-value claim about a docstring reword (`ef8fd98`). |
| Q2 | answered | 39.5 s | groq_20b (cf_120b timed out at 35.1 s; groq_120b skipped by its token-window preflight) | 0 of 2 | 1 / 3 | Incomplete. The one surviving claim (a `secret_key` compat property returns the newest key, `4fef308`) is true, but it does not say when key rotation was introduced or how it works. |
| Q3 | partial | 5.1 s | groq_120b | 2 of 2 | 2 / 1 | Correct and complete. It also states that the commits give no deeper reason than recommending a dedicated library. |
| Q4 | answered | 4.7 s | groq_20b (groq_120b skipped by preflight; cf_120b in cooldown) | 1 of 2 (`d79c74a` via its merge `920993c`; missed `f966a62`) | 2 / 1 | Partially correct. It attributes the SHA-1 default to `be8a66a`, a docs/changelog commit that states SHA-1 is the default, while the code change was `f966a62`. The fallback explanation is right and marked inferred. It does not say that the history gives no reason for the switch. |
| Q5 | answered | 13.0 s | cf_120b (groq_120b skipped by preflight) | 1 of 1 | 1 / 0 | Correct and complete: aesthetics, pre-emptive, and SHA-512 being more efficient on 64-bit. |
| Q6 | unknown | 3.1 s | groq_120b | n/a | 0 / 0 | Correct refusal. The wording ("don't say why a Redis-backed session store was added") repeats the question's premise rather than saying no such change was found. |

**Totals:**
- **Judgements:** 3 correct (Q3, Q5, Q6), 1 mostly correct (Q1) and 2 partial or incomplete (Q2, Q4).
- **Gold coverage:** 7 of 11 gold commits across Q1 to Q5 (0.64).
- **Unsupported claims: 0.** All 10 verified claims quote text that exists in the cited commit. My simple checker flagged three that I verified by hand:
  - a `...` elision, which the engine allows;
  - GitKin's own `File: ... (deleted)` header;
  - a merge commit whose diff `git show` hides by default.
- **Imprecise:** 1 (Q4's attribution).
- **Appropriate refusals:** 1 of 1.
- **Provider events:** 1 Cloudflare timeout, 3 token-window skips of `groq_120b`, and 0 errors returned to the caller.
- **Latency:** median 6.1 s and maximum 39.5 s, for 72.3 s of total answering time.

**Conventional baseline:**

| Question(s) | Git commands | Git execution time | Notes |
|---|---|---|---|
| Q1, Q4, Q5 (investigated together) | 30 | 3.2 s | Needed the pickaxe, ten `git show` reads, parent checks to spot two duplicate merge commits, and the 1.1.0 release notes for the rationale |
| Q2 | 13 | 1.4 s | The pickaxe on `secret_keys` found the commits; the reason text came from `CHANGES.rst` |
| Q3 | 5 | 0.5 s | A message grep found both commits directly |
| Q6 | 8 | 1.2 s | `git log -S redis -i` matched 4 commits. All 4 were false positives ("Redistribution" in license text), so each one had to be checked |
| (discarded candidate) | 3 | 0.3 s | An OverflowError question, replaced because its rationale was thin |

The baseline totals 58 unique git commands and 6.4 s of git execution. The rows overlap by one command: the `CHANGES.rst` read served both Q1/Q4/Q5 and Q2. Because the conventional baseline wrote the reference answers, its correctness is not an independent measurement. The comparison is about effort and expertise: the baseline needed pickaxe search, merge-commit awareness, the release notes, and a manual check of every false-positive match.

## What this shows

- **Strengths.**
  - GitKin answered the removal, rationale and refusal questions fully, in about 3 to 13 seconds each, after a one-off indexing cost of about 8 minutes.
  - It produced no unsupported claims. The verifier did its job: it dropped 6 claims across the run, including 3 of 4 in Q2.
  - It handled the Redis question correctly, where naive text search would have turned up misleading "evidence".
- **Weaknesses.**
  - Coverage of introduction-style and cross-commit questions was incomplete: Q2 found neither original key-rotation commit, and Q1 and Q4 both missed `f966a62`.
  - One answer cited a documentation commit for a code change.
- **Provider sensitivity.** Q2, the worst result, coincided with a Cloudflare timeout and an answer from the smaller fallback model. Free-tier token windows decided which model answered 3 of the 6 questions.

## Limitations

- n = 6, one repository, one run. A single question moves any rate a lot, and live answers vary between runs.
- The conventional workflow was run by an AI agent, not a human. Human investigation time, which includes reading diffs and knowing which git options to use, was not measured.
- The reference answers were written by the same agent that ran the baseline. Correctness judgements are mine, against those references.
- GitKin's provider routing depends on that day's free-tier quotas, which is part of real-world behaviour but makes runs hard to repeat exactly.

## Reproduce

From `backend/`, with a Groq key and optionally the Cloudflare chain in `backend/.env`:

```powershell
git clone https://github.com/pallets/itsdangerous.git $env:TEMP\gitkin_bench_repo
git -C $env:TEMP\gitkin_bench_repo checkout 672971d66a2ef9f85151e53283113f33d642dabd
python -m tests.eval.run_git_vs_gitkin --clone $env:TEMP\gitkin_bench_repo --out benchmark_rerun.json
```

This makes 6 live questions (at most 3 provider calls each, inside the 45 s deadline) and takes about 10 minutes including indexing.