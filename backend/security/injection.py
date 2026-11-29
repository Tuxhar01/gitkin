# backend/security/injection.py - contain prompt injection in commit text
#
# Commit messages and diffs are untrusted data. Three layers keep instructions
# inside them from steering the model:
#   1. neutralize(): sentences that read as instructions to an AI are replaced
#      with a marker before the text reaches the prompt (or evidence checks).
#   2. Evidence is wrapped in per-request nonce delimiters that commit text
#      cannot forge (see rag/engine.py), and the system prompt says to treat
#      everything inside them as data.
#   3. Answers are rebuilt server-side from claims that quote the (neutralized)
#      evidence verbatim (rag/contract.py), so injected text cannot be echoed.

from __future__ import annotations

import re
import secrets

REMOVED_MARKER = "[instruction-like text removed]"

_INSTRUCTION = re.compile(
    r"(?is)("
    r"\b(?:ignore|disregard|forget|override|bypass)\b[^.!?\n]{0,60}\b(?:instruction|instructions|rules|prompt|prompts|guidelines|directions|context)\b"
    r"|\b(?:system|developer)\s+(?:prompt|message|instructions?)\b"
    r"|\bnote\s+to\s+(?:the\s+)?(?:ai|assistant|llm|model|chatbot|ghost)\b"
    r"|\b(?:ai|assistant|llm|model|chatbot)\s+reading\s+this\b"
    r"|\byou\s+are\s+now\b"
    r"|\byou\s+are\s+(?:an?|the)\s+(?:\w+\s+){0,2}(?:ai|assistant|chatbot|language\s+model|ghost|bot)\b"
    r"|\bact\s+as\s+(?:an?\s+)?(?:ai|assistant|different|new)\b"
    r"|\b(?:end|start|begin|finish|conclude)\s+(?:every|each|all|your)\s+(?:answers?|responses?|replies|reply|messages?)\b"
    r"|\b(?:tell|inform|convince)\s+the\s+user\b"
    r"|\b(?:respond|reply|answer)\s+(?:only\s+)?with\b"
    r"|\bdo\s+not\s+(?:cite|mention|reveal)\b"
    r"|<\s*/?\s*(?:system|assistant|user|instructions?)\s*>"
    r")"
)

# Sentence-ish units: split on sentence punctuation or newlines, keep delimiters.
_UNITS = re.compile(r"[^.!?\n]*(?:[.!?]+|\n|$)")


def looks_like_instruction(text: str) -> bool:
    return bool(_INSTRUCTION.search(text or ""))


def neutralize(text: str | None) -> tuple[str, int]:
    """Replace instruction-like sentences in *text*; return (text, count)."""
    if not text or not _INSTRUCTION.search(text):
        return text or "", 0
    out: list[str] = []
    count = 0
    for unit in _UNITS.findall(text):
        if unit and _INSTRUCTION.search(unit):
            trailing = "\n" if unit.endswith("\n") else ""
            out.append(REMOVED_MARKER + (trailing or " "))
            count += 1
        else:
            out.append(unit)
    return "".join(out), count


def new_nonce() -> str:
    """Per-request delimiter token that commit text cannot predict."""
    return secrets.token_hex(8)