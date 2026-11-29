# backend/security/redaction.py - redact credentials from untrusted commit text
#
# Applied before commit text is embedded, stored, or sent to an external
# service (Groq, edge-tts), and to answers before they leave the server.
# Replacements keep the surrounding code readable: "[REDACTED:<kind>]".

from __future__ import annotations

import re

_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----|\Z)"
)

# (kind, pattern). Order matters: specific token formats before generic rules.
_TOKEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("openai_key", re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}")),
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("gitlab_token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("stripe_key", re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer_token", re.compile(r"(?i)(?<=\bbearer\s)[A-Za-z0-9._~+/-]{16,}=*")),
    ("url_credentials", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")),
]

# key = "value" style assignments where the key name says it is secret.
_SECRET_NAME = r"(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|client[_-]?secret|auth)"
_QUOTED_ASSIGNMENT = re.compile(
    rf"(?i)(\b\w*{_SECRET_NAME}\w*[\"']?\s*[:=]\s*)([\"'])([^\"'\n]{{6,}})\2"
)
# .env style lines: AWS_SECRET_ACCESS_KEY=abc123...
_ENV_ASSIGNMENT = re.compile(
    # Uppercase env-style names only, and literal-looking values (not code such as os.environ[...]).
    rf"(?m)^([+\- ]?\s*(?:export\s+)?[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|ACCESS_KEY|PRIVATE_KEY)[A-Z0-9_]*\s*=\s*)([A-Za-z0-9+/=_\-]{{6,}})(?=\s|$|#)"
)


def redact(text: str | None) -> tuple[str, int]:
    """Return (*text* with credentials replaced, number of replacements)."""
    if not text:
        return text or "", 0
    count = 0

    def sub(pattern: re.Pattern[str], repl, s: str) -> str:
        nonlocal count
        s, n = pattern.subn(repl, s)
        count += n
        return s

    out = sub(_PRIVATE_KEY, "[REDACTED:private_key]", text)
    for kind, pattern in _TOKEN_PATTERNS:
        out = sub(pattern, f"[REDACTED:{kind}]", out)
    out = sub(_QUOTED_ASSIGNMENT, lambda m: f"{m.group(1)}{m.group(2)}[REDACTED:secret]{m.group(2)}"
              if not m.group(3).startswith("[REDACTED") else m.group(0), out)
    out = sub(_ENV_ASSIGNMENT, lambda m: m.group(1) + "[REDACTED:secret]"
              if not m.group(2).startswith("[REDACTED") else m.group(0), out)
    # Replacements that left the text unchanged (already redacted) are not counted.
    if out == text:
        count = 0
    return out, count


def redact_text(text: str | None) -> str:
    return redact(text)[0]