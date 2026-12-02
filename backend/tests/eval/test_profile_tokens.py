"""Offline tests for the Phase 9 token profiler's splitter and duplicate detector (no network)."""

from rag.engine import _build_prompt
from ingestion.models import CommitRecord
from tests.eval.profile_tokens import (GROUPS, count_segments, diffs_from_pieces, duplicate_evidence,
                                       group_segments, split_segments)


def count(text: str) -> int:
    return len(text.split())


def _records():
    line = "+    return compute_balance(account_id, include_pending=True)"
    return [
        CommitRecord(sha="a" * 40, author_name="Ann", author_email="ann@x.io", timestamp="2024-01-01T00:00:00Z",
                     message="Add cache\n\nCache balances per account.", file_paths=["a.py", "b.py"],
                     diff=f"@@ -1 +1 @@\n{line}\n...\n@@ -1 +1 @@\n{line}\n...",),
        CommitRecord(sha="b" * 40, author_name="Bob", author_email="bob@x.io", timestamp="2024-01-02T00:00:00Z",
                     message="Tweak", file_paths=[], diff=f"@@ -3 +3 @@\n{line}"),
    ]


def test_split_is_lossless_and_labels_every_segment():
    messages = _build_prompt("Why the cache?", _records(), "PERSONA TEXT", nonce="abc123")
    pieces = split_segments(messages, chunk_shas={"a" * 40})
    assert sum(len(t) for _, t in pieces) == sum(len(m["content"]) for m in messages)
    assert {n for n, _ in pieces} <= set(GROUPS)
    seg = count_segments(pieces, count)
    assert seg["system_persona"] == 2
    assert seg["json_schema"] > 0 and seg["contract_rules"] > 0
    assert seg["question"] == 3                      # "Why the cache?"
    assert seg["message_body"] == 4                  # "Cache balances per account." plus blank line is whitespace
    assert seg["diff_chunk_focus"] > 0 and seg["diff_commit_level"] > 0
    assert seg["timeline_history"] == 0
    assert sum(group_segments(seg).values()) == sum(seg.values())


def test_chunk_split_only_for_chunk_commits():
    messages = _build_prompt("q", _records(), "P", nonce="n1")
    plain = count_segments(split_segments(messages), count)
    assert plain["diff_chunk_focus"] == 0


def test_duplicates_within_and_across_commits():
    messages = _build_prompt("q", _records(), "P", nonce="n1")
    dups = duplicate_evidence(diffs_from_pieces(split_segments(messages, {"a" * 40})), count)
    # commit a: the line repeats once; commit b repeats it from commit a.
    assert dups["within_commit_lines"] == 1
    assert dups["cross_commit_lines"] == 1
    assert dups["repeated_hunks"] == 1               # the '@@ -1 +1 @@' hunk twice in commit a
    assert dups["duplicate_tokens"] == dups["within_commit_tokens"] + dups["cross_commit_tokens"] > 0


def test_no_duplicates_in_distinct_text():
    d = duplicate_evidence([("a", "+one distinct line of code here\n+another distinct line of code")], count)
    assert d["duplicate_tokens"] == 0
