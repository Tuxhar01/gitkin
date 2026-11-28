from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CommitRecord:
    sha: str                   # full 40-char hex commit SHA
    author_name: str           # commit author display name
    author_email: str          # commit author email
    timestamp: str             # ISO-8601 commit timestamp
    message: str               # commit message
    diff: str                  # unified diff; empty string if no changes
    file_paths: list[str] = field(default_factory=list)  # files touched by the commit
