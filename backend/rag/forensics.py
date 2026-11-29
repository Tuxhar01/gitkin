# backend/rag/forensics.py - one commit, laid out for the forensics drawer
#
# Parses the stored commit document (message + per-file diffs with git-style
# headers) into files, hunks and typed lines, and marks the lines that match the
# verified quotes of a turn. Text was redacted at ingestion; it is returned as
# data for display (the browser renders it as text, never as markup).

from __future__ import annotations

import json
import re

from rag.contract import normalize, quote_pieces

MAX_FILE_LINES = 400
MAX_TOTAL_LINES = 3000
_FILE_HEADER = re.compile(r"^diff --git a/(.*?) b/(.*)$")
_COMMENT_LEADER = re.compile(r"^\s*(?:#+|//+|--|/\*+|\*+|;+|%+)\s?")


def _new_file(path: str, old: str | None, status: str) -> dict:
    return {"path": path, "old_path": old, "status": status, "hunks": [], "lines_total": 0, "truncated": False}


def parse_diff(diff: str, file_status: dict[str, str] | None = None) -> list[dict]:
    """Files -> hunks -> lines ({"kind": add|del|ctx, "text"}), capped per file and overall."""
    status = file_status or {}
    files: list[dict] = []
    current: dict | None = None
    rendered = 0
    for line in (diff or "").splitlines():
        m = _FILE_HEADER.match(line)
        if m:
            old, new = m.group(1), m.group(2)
            current = _new_file(new, old if old != new else None, status.get(new, "modified"))
            files.append(current)
            continue
        if current is None:  # documents stored before per-file headers existed
            current = _new_file("(changes)", None, "modified")
            files.append(current)
        if line in ("new file", "deleted file") or line.startswith(("rename from ", "rename to ")):
            continue
        if line.startswith("@@"):
            current["hunks"].append({"header": line, "lines": []})
            continue
        if not current["hunks"]:
            current["hunks"].append({"header": "", "lines": []})
        kind = "add" if line.startswith("+") else "del" if line.startswith("-") else "ctx"
        current["lines_total"] += 1
        shown = sum(len(h["lines"]) for h in current["hunks"])
        if shown >= MAX_FILE_LINES or rendered >= MAX_TOTAL_LINES:
            current["truncated"] = True
            continue
        current["hunks"][-1]["lines"].append({"kind": kind, "text": line[1:] if line[:1] in "+- " else line})
        rendered += 1
    return files


def highlight(files: list[dict], quotes: list[str]) -> int:
    """Mark lines that carry a verified quote; return how many were marked."""
    pieces = [p for q in quotes if isinstance(q, str) for p in quote_pieces(q) if len(p) >= 4]
    if not pieces:
        return 0
    marked = 0
    for f in files:
        for h in f["hunks"]:
            for line in h["lines"]:
                content = normalize(_COMMENT_LEADER.sub("", line["text"]))
                if len(content) >= 4 and any(content in p or p in content for p in pieces):
                    line["highlight"] = True
                    marked += 1
    return marked


def commit_detail(collection, sha: str, quotes: list[str] | None = None) -> dict | None:
    got = collection.get(ids=[sha], include=["metadatas", "documents"])
    if not got.get("ids"):
        return None
    meta = (got.get("metadatas") or [{}])[0] or {}
    document = (got.get("documents") or [""])[0] or ""
    message = str(meta.get("message", ""))
    diff = document[len(message) + 1:] if document.startswith(message + "\n") else document
    try:
        file_status = json.loads(meta.get("file_status") or "{}")
    except (TypeError, ValueError):
        file_status = {}
    files = parse_diff(diff, file_status if isinstance(file_status, dict) else {})
    marked = highlight(files, quotes or [])
    return {
        "sha": sha,
        "short_sha": sha[:7],
        "author": str(meta.get("author_name", "")),
        "timestamp": str(meta.get("timestamp", "")),
        "message": message,
        "files": files,
        "highlighted_lines": marked,
        "truncated": any(f["truncated"] for f in files),
    }
