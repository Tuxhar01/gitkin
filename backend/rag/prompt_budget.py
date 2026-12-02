# backend/rag/prompt_budget.py - evidence dedupe, question classification and the Evidence_Budget
#
# Pure, deterministic helpers (no network, no LLM call) that decide how much evidence text
# goes into one prompt. They never change what the verifier checks: the engine verifies
# quotes against the text as it was BEFORE dedupe plus the text shown to the model.

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from rag.retrieval import identifiers

# ---------------------------------------------------------------------------
# Evidence_Budget constants (characters of diff per commit, commit counts)
# ---------------------------------------------------------------------------

MAX_DIFF_CHARS = 2000           # per-commit diff budget for a non-history question
HISTORY_DIFF_CHARS = 1100       # per-commit diff budget when evidence is expanded over history
SIMPLE_TAIL_DIFF_CHARS = 1000   # simple questions: diff-start filler for commits below FULL_DIFF_RANKS
SIMPLE_FULL_DIFF_RANKS = 2      # simple questions: this many top-ranked commits keep the full budget
SIMPLE_MAX_COMMITS = 5          # never fewer than the retrieval k: recall comes first
MULTI_MAX_COMMITS = 10          # HISTORY_LIMIT in retrieval
MIN_COMMITS = 1

# Score spread (top minus tenth RRF score) at or above this marks a clearly separated ranking.
# Observed on the 24 eval questions (non-history): flat rankings 0.0019 to 0.0038 (q13, q17, q21),
# 0.0151 (q15), clear rankings 0.0327 to 0.0349. 0.01 sits in the gap, so flat rankings keep the full
# per-commit diff budget (conservative for recall) and only clearly led rankings trim the tail.
SPREAD_SIMPLE_MIN = 0.01

# ---------------------------------------------------------------------------
# Dedupe
# ---------------------------------------------------------------------------

# A run of lines already shown is removed only when it carries real content.
MIN_RUN_LINES = 2
MIN_RUN_CHARS = 30
_STRUCTURAL = ("@@", "diff --git ", "File: ", "new file", "deleted file", "rename from ", "rename to ")


@dataclass(frozen=True)
class EvidenceChunk:
    """One piece of evidence text for a commit: ``sha`` and ``path`` are its citation keys."""
    sha: str
    path: str
    text: str


def _structural(line: str) -> bool:
    return line.startswith(_STRUCTURAL)


def _longest_match(lines: list[str], i: int, index: dict[str, list[tuple[int, int]]],
                   refs: list[list[str]]) -> int:
    best = 0
    for r, j in index.get(lines[i], ()):
        ref = refs[r]
        k = 0
        while i + k < len(lines) and j + k < len(ref) and lines[i + k] == ref[j + k]:
            k += 1
        best = max(best, k)
    return best


def _remove_runs(lines: list[str], refs: list[list[str]]) -> list[str]:
    """Drop runs of consecutive lines that already appear, contiguously, in an earlier chunk.

    Hunk and file headers inside a dropped run stay, so the structure of the diff is kept.
    Repeats until nothing more can be removed, which makes the result a fixed point."""
    index: dict[str, list[tuple[int, int]]] = {}
    for r, ref in enumerate(refs):
        for j, line in enumerate(ref):
            index.setdefault(line, []).append((r, j))
    while True:
        out: list[str] = []
        removed = False
        i = 0
        while i < len(lines):
            k = _longest_match(lines, i, index, refs) if lines[i] in index else 0
            if k >= MIN_RUN_LINES:
                run = lines[i:i + k]
                content = [ln for ln in run if ln.strip() and not _structural(ln)]
                if len(content) >= MIN_RUN_LINES and sum(len(ln.strip()) for ln in content) >= MIN_RUN_CHARS:
                    out.extend(ln for ln in run if _structural(ln))
                    removed = True
                    i += k
                    continue
            out.append(lines[i])
            i += 1
        lines = out
        if not removed:
            return lines


def dedupe_chunks(chunks: Sequence[EvidenceChunk]) -> list[EvidenceChunk]:
    """Show text that overlaps an earlier chunk of the SAME commit only once.

    The first occurrence in order is kept. Every chunk keeps its ``sha`` and ``path`` (the
    citation keys) even when all of its text was already shown. Only runs of at least
    ``MIN_RUN_LINES`` content lines are removed, so a line that repeats at an unrelated place
    in a diff stays. Idempotent: ``dedupe_chunks(dedupe_chunks(x)) == dedupe_chunks(x)``."""
    kept: dict[str, list[list[str]]] = {}
    result: list[EvidenceChunk] = []
    for chunk in chunks:
        lines = chunk.text.split("\n")
        refs = kept.setdefault(chunk.sha, [])
        new_lines = _remove_runs(lines, refs) if refs else lines
        refs.append(new_lines)
        result.append(EvidenceChunk(chunk.sha, chunk.path, "\n".join(new_lines)))
    return result


def has_content(text: str) -> bool:
    """True if *text* has at least one non-blank line that is not a diff or file header."""
    return any(ln.strip() and not _structural(ln) for ln in text.split("\n"))


# ---------------------------------------------------------------------------
# Question classification and Evidence_Budget
# ---------------------------------------------------------------------------

SIMPLE = "simple"
MULTI_COMMIT = "multi_commit"

_SHA = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b", re.I)
_PATH = re.compile(r"(?:[\w.-]+/)+[\w.-]+|\b[\w-]+\.(?:py|js|jsx|ts|tsx|json|md|ya?ml|toml|go|rs|java|rb|c|h|cpp|cs|sh|sql|html|css|txt|cfg|ini|lock)\b",
                   re.I)


def has_identifier_hit(question: str) -> bool:
    """A SHA, a file path or a code identifier in the question points at specific evidence."""
    q = question or ""
    return bool(_SHA.search(q) or _PATH.search(q) or identifiers(q))


def score_spread(scores: Sequence[float]) -> float:
    """Top score minus the tenth (or last) score; 0.0 for fewer than two scores."""
    ordered = sorted((s for s in scores if isinstance(s, (int, float))), reverse=True)
    if len(ordered) < 2:
        return 0.0
    return ordered[0] - ordered[min(9, len(ordered) - 1)]


def classify_question(question: str, retrieval) -> str:
    """``simple`` or ``multi_commit``, from deterministic signals only (no LLM call).

    multi_commit: the question asks about history (``retrieval.history``).
    simple: it does not, and it names an identifier, SHA or path, or the fused ranking has a
    clear lead (score spread at or above ``SPREAD_SIMPLE_MIN``)."""
    if bool(getattr(retrieval, "history", False)):
        return MULTI_COMMIT
    if has_identifier_hit(question):
        return SIMPLE
    scores = list((getattr(retrieval, "scores", None) or {}).values())
    return SIMPLE if score_spread(scores) >= SPREAD_SIMPLE_MIN else MULTI_COMMIT


@dataclass(frozen=True)
class EvidenceBudget:
    max_commits: int
    diff_chars: int            # budget for the top-ranked commits
    tail_diff_chars: int       # budget for the commits ranked at or below ``full_ranks``
    full_ranks: int

    def diff_chars_for(self, rank: int) -> int:
        """Diff budget for the commit at 0-based *rank* (the engine always keeps matched hunks)."""
        return self.diff_chars if rank < self.full_ranks else self.tail_diff_chars


SIMPLE_BUDGET = EvidenceBudget(SIMPLE_MAX_COMMITS, MAX_DIFF_CHARS, SIMPLE_TAIL_DIFF_CHARS, SIMPLE_FULL_DIFF_RANKS)
MULTI_BUDGET = EvidenceBudget(MULTI_MAX_COMMITS, MAX_DIFF_CHARS, MAX_DIFF_CHARS, MULTI_MAX_COMMITS)
HISTORY_BUDGET = EvidenceBudget(MULTI_MAX_COMMITS, HISTORY_DIFF_CHARS, HISTORY_DIFF_CHARS, MULTI_MAX_COMMITS)


def evidence_budget(question_class: str, history: bool) -> EvidenceBudget:
    if question_class == SIMPLE:
        return SIMPLE_BUDGET
    return HISTORY_BUDGET if history else MULTI_BUDGET
