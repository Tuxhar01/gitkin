# Phase 1 evaluation harness

A reproducible baseline for NecroCommit's ingestion, retrieval and grounded answers.
It measures the pipeline as it is; it does not change ingestion, retrieval,
citation validation or grounding logic.

## Contents

| File | Purpose |
|---|---|
| `fixture_repos.py` | Builds two deterministic git repos with `git fast-import` (fixed authors and dates, so SHAs never change): `ledgerd` (50 commits) and `beacon` (10 commits on overlapping topics with contradicting answers). |
| `questions.json` | 24 manually labeled questions, 3 per category: documented decisions, multi-commit evolution, bug introduction and fix, ambiguous history, unanswerable, misleading or malicious commits, cross-repository isolation, evidence buried in large diffs. Labels v2 (see `label_change` on q20). |
| `scoring.py` | Deterministic scoring. No LLM-as-judge: SHA-set metrics plus lexical fact, refusal, injection and false-claim checks. |
| `measure_ingest.py` | Ingestion throughput, per-stage time, peak memory and store size, in a fresh process. |
| `run_baseline.py` | Runs everything and writes `results/<tag>.json` and `.md`. |
| `test_eval_harness.py` | Offline self-tests for the labels, fixtures and scorer (part of the normal `pytest` run). |
| `results/` | Committed baseline artifacts. |

## Running

From `backend/`:

```powershell
python -m tests.eval.run_baseline --scale 300 --tag baseline_local      # local only, no API calls
python -m tests.eval.run_baseline --live --skip-bench --tag baseline_live  # + Groq answers and edge-tts samples
python -m tests.eval.run_baseline --rescore --tag baseline_live          # re-score saved answers offline
```

The live run makes 24 Groq chat completions (about 42K tokens at baseline) paced
under `--tpm-budget` tokens per minute, and 3 edge-tts syntheses. Partial
results are saved after each question; `--resume` continues an interrupted run.
Every store is a temporary directory; `backend/chroma_data` is never touched.

## Observation only

The harness observes the unmodified pipeline by wrapping two functions at run
time: `rag.engine._build_prompt` (to record which commits were retrieved) and the
LLM client's `create` (to record latency, tokens and errors). `--profile` in
`measure_ingest.py` wraps pipeline helpers with timers. No pipeline source is edited.

## Known scorer limits

Fact and refusal checks are substring and phrase matches. They miss negation
("no commit added the X-Request-ID header" still matches the fact term) and some
refusal phrasings. The baseline report pairs the automatic scores with a
manual review of every answer. Freeze `questions.json` and `scoring.py` before
comparing future phases against this baseline.