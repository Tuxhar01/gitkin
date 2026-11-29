# backend/rag/timeline.py - structured, chronological progression of cited commits
#
# A timeline lists the commits that verified claims rely on, oldest first, with:
#   * stage: introduced | modified | fixed | replaced | removed | reverted, taken
#     only from what the commit itself records (its message or file statuses);
#   * basis: "documented" when a documented claim cites the commit, otherwise
#     "inferred" (only hedged claims rely on it);
#   * the verified claims and quotes that cite it.
# Order is chronological by author date and never implies causation: there are no
# "caused by" links. What the evidence does not show is listed in "unknowns".

from __future__ import annotations

import json
import re

from rag.retrieval import parse_time
from security.redaction import redact_text

STAGES = ("introduced", "modified", "fixed", "replaced", "removed", "reverted")
ORDER_NOTE = "Ordered by author date. Order alone does not mean one change caused another."

_REVERT = re.compile(r"^\s*revert\b", re.I)
_REMOVE = re.compile(r"\b(remov(?:e|es|ed|ing)|drop(?:s|ped|ping)?|delet(?:e|es|ed|ing))\b", re.I)
_REPLACE = re.compile(r"\b(replac(?:e|es|ed|ing)|switch(?:es|ed|ing)?|swap(?:s|ped)?|migrat\w*|mov(?:e|es|ed|ing)\s+(?:\w+\s+){0,5}to)\b", re.I)
_FIX = re.compile(r"\b(fix(?:es|ed|ing)?|bug\w*|correct(?:s|ed)?|resolv\w*|patch(?:es|ed)?|regression)\b", re.I)
_INTRO = re.compile(r"\b(add(?:s|ed|ing)?|introduc\w*|initial|creat(?:e|es|ed)|implement\w*|requir(?:e|es|ed)|enabl(?:e|es|ed)|support)\b", re.I)


def classify(subject: str, file_status: dict[str, str]) -> tuple[str, str]:
    """Return (stage, source) from the commit's own subject line and file statuses."""
    statuses = set((file_status or {}).values())
    if _REVERT.search(subject or ""):
        return "reverted", "message"
    if _REMOVE.search(subject or ""):
        return "removed", "message"
    if statuses and statuses <= {"deleted"}:
        return "removed", "file_status"
    if _REPLACE.search(subject or ""):
        return "replaced", "message"
    if _FIX.search(subject or ""):
        return "fixed", "message"
    if _INTRO.search(subject or ""):
        return "introduced", "message"
    if statuses and statuses <= {"added"}:
        return "introduced", "file_status"
    return "modified", "diff"


def _file_status(meta: dict) -> dict[str, str]:
    try:
        value = json.loads(meta.get("file_status") or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def build_timeline(claims: list[dict], meta: dict[str, dict]) -> list[dict]:
    """Chronological entries for every commit cited by a verified claim."""
    cited = list(dict.fromkeys(s for c in claims for s in c.get("commits", [])))
    entries: list[dict] = []
    for sha in cited:
        m = meta.get(sha) or {}
        subject = redact_text(str(m.get("message", "")).strip().splitlines()[0] if m.get("message") else "")
        status = _file_status(m)
        stage, source = classify(subject, status)
        backing = [c for c in claims if sha in c.get("commits", [])]
        basis = "documented" if any(c.get("basis") == "documented" for c in backing) else "inferred"
        entries.append({
            "sha": sha,
            "short_sha": sha[:7],
            "timestamp": str(m.get("timestamp", "")),
            "author": str(m.get("author_name", "")),
            "subject": subject[:160],
            "files": [{"path": p, "status": s} for p, s in list(status.items())[:8]],
            "stage": stage,
            "stage_source": source,
            "basis": basis,
            "claims": [{"text": c["text"], "basis": c.get("basis", "inferred")} for c in backing],
            "quotes": [c["quote"] for c in backing if c.get("quote")][:3],
        })
    entries.sort(key=lambda e: parse_time(e["timestamp"]))
    for i, e in enumerate(entries, start=1):
        e["order"] = i
    return entries