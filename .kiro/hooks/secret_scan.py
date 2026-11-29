#!/usr/bin/env python3
"""Secret leak scanner for GitKin.

Accepts a file path as sys.argv[1], reads it line by line, and scans for
patterns that commonly indicate leaked secrets:
  - sk-  (secret-key prefix followed by an alphanumeric character)
  - Bearer  (Authorization header token)
  - hex strings of 32 or more characters

Exits with code 2 and prints a warning if any pattern is found.
Exits with code 0 if no secrets are detected.
"""

import re
import sys

PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]"),          # OpenAI-style key prefix
    re.compile(r"Bearer\s+\S"),              # Bearer token
    re.compile(r"[0-9a-fA-F]{32,}"),         # Long hex string (≥32 chars)
]


def scan_file(path: str) -> bool:
    """Return True if a potential secret is found; print warnings."""
    found = False
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, start=1):
                for pattern in PATTERNS:
                    if pattern.search(line):
                        print(
                            f"WARNING: Potential secret found in {path}:{lineno}: {line.rstrip()}",
                            file=sys.stderr,
                        )
                        found = True
                        break  # one warning per line is enough
    except OSError as exc:
        print(f"ERROR: Could not read {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    return found


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: secret_scan.py <file_path>", file=sys.stderr)
        sys.exit(1)

    if scan_file(sys.argv[1]):
        sys.exit(2)
    sys.exit(0)
