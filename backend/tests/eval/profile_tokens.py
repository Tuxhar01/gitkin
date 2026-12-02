"""Phase 9 token profile: where the prompt tokens go, and what Groq reports.

Manual script, never collected by pytest (the offline helpers are tested in
``test_profile_tokens.py``). Run from ``backend/``::

    python -m tests.eval.profile_tokens                      # offline profile + reuse Phase 8 usage
    python -m tests.eval.profile_tokens --live-sample q01,q04 --tpm-budget 6500   # reasoning split, live Groq
    python -m tests.eval.profile_tokens                      # re-run to merge the saved live sample

Offline mode makes no network call: the engine is built with a stub chat client that
records the ``messages`` it is given, so the prompts are exactly what ``RAG_Engine.answer``
sends (same retrieval, sanitising, ``_build_prompt``). Embeddings are the local ONNX model.

Token counting: ``tiktoken`` ``o200k_base`` when installed, else characters / 4. Either is an
approximation of the Groq tokenizer for ``openai/gpt-oss-120b``; provider ``usage`` is
authoritative for totals. This file changes no prompt or engine code.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

from tests.eval.run_baseline import BACKEND, RESULTS, _load_questions, build_eval_store

QUESTION_IDS = "q01,q04,q07,q10,q13,q16,q19,q22".split(",")
PHASE8_FILE = "phase8_provider_primary.json"
LIVE_FILE = "phase9_live_sample.json"
MIN_DUP_LINE_CHARS = 20

# Segment names, in prompt order, and the report group each belongs to.
GROUPS = {
    "system_persona": "system persona",
    "contract_rules": "evidence-contract rules",
    "json_schema": "JSON schema and format instructions",
    "meta_sha": "commit metadata",
    "meta_author": "commit metadata",
    "meta_date": "commit metadata",
    "meta_files": "commit metadata",
    "meta_subject": "commit metadata",
    "message_body": "commit message bodies",
    "diff_chunk_focus": "diff and chunk evidence",
    "diff_commit_level": "diff and chunk evidence",
    "timeline_history": "timeline or history context",
    "question": "question",
    "delimiters": "delimiters and nonce markers",
}
GROUP_ORDER = ["system persona", "evidence-contract rules", "JSON schema and format instructions", "commit metadata",
               "commit message bodies", "diff and chunk evidence", "timeline or history context", "question",
               "delimiters and nonce markers"]

_BLOCK_OLD = re.compile(r"<<<EVIDENCE (\w+) sha=(\w+)>>>\n(.*?)\n<<<END \1>>>", re.S)
# Phase 9 task 55 format: one closing marker after the last commit, no SHA line, SHA only in the marker.
_BLOCK_NEW = re.compile(r"<<<EVIDENCE (\w+) sha=(\w+)>>>\n(.*?)(?=\n\n<<<EVIDENCE \1 sha=|\n<<<END \1>>>)", re.S)
_SCHEMA_START = "Reply with one JSON object"
_SCHEMA_END = '"unknown": ["..."]}'


# ---------------------------------------------------------------------------
# Token counting
# ---------------------------------------------------------------------------

def make_counter():
    """Return (count_fn, method_name). ``o200k_base`` if tiktoken is available, else characters / 4."""
    try:
        import tiktoken
        enc = tiktoken.get_encoding("o200k_base")
        return (lambda text: len(enc.encode(text, disallowed_special=())) if text else 0), "tiktoken o200k_base"
    except Exception:  # not installed or the vocabulary is not cached
        return (lambda text: -(-len(text) // 4) if text else 0), "characters / 4"


# ---------------------------------------------------------------------------
# Splitter
# ---------------------------------------------------------------------------

def _split_evidence_body(body: str, sha: str, chunk_shas: set[str]) -> list[tuple[str, str]]:
    """Split one evidence block body (``SHA..Files..Message..Diff:..``) into labelled pieces."""
    pieces: list[tuple[str, str]] = []
    files_at = body.find("\nFiles: ")
    msg_at = body.find("\nMessage: ", files_at if files_at >= 0 else 0)
    diff_at = body.find("\nDiff:\n", msg_at if msg_at >= 0 else 0)
    if files_at < 0 or msg_at < 0 or diff_at < 0:
        return [("diff_commit_level", body)]  # unexpected shape: keep every character accounted for
    head = body[:files_at].split("\n")
    for line in head:
        name = "meta_sha" if line.startswith("SHA:") else "meta_author" if line.startswith("Author:") else "meta_date"
        pieces.append((name, line + "\n"))
    pieces.append(("meta_files", body[files_at + 1: msg_at + 1]))
    message = body[msg_at + 1 + len("Message: "): diff_at]
    first, nl, rest = message.partition("\n")
    pieces.append(("meta_subject", "Message: " + first + nl))
    if rest:
        pieces.append(("message_body", rest))
    pieces.append(("delimiters", "\nDiff:\n"))  # the newline that ends the message belongs with the label
    diff = body[diff_at + len("\nDiff:\n"):]
    if sha in chunk_shas and "\n...\n" in diff:
        cut = diff.index("\n...\n")
        pieces.append(("diff_chunk_focus", diff[:cut]))
        pieces.append(("diff_commit_level", diff[cut:]))
    elif sha in chunk_shas:
        pieces.append(("diff_chunk_focus", diff))
    else:
        pieces.append(("diff_commit_level", diff))
    return pieces


def split_segments(messages: list[dict], chunk_shas: set[str] | None = None) -> list[tuple[str, str]]:
    """Split the chat messages into ``(segment, text)`` pieces whose concatenation per message is exact.

    ``chunk_shas`` are commits whose diff text starts with matched chunk windows (the engine's
    ``_focused_diff`` path); for those, text before the first ``\\n...\\n`` is chunk evidence.
    """
    chunk_shas = chunk_shas or set()
    out: list[tuple[str, str]] = [("system_persona", messages[0]["content"])]
    contract = messages[1]["content"]
    a = contract.find(_SCHEMA_START)
    b = contract.find(_SCHEMA_END)
    if a >= 0 and b > a:
        b += len(_SCHEMA_END)
        out += [("contract_rules", contract[:a]), ("json_schema", contract[a:b]), ("contract_rules", contract[b:])]
    else:
        out.append(("contract_rules", contract))
    user = messages[2]["content"]
    pos = 0
    # Old format closes every block; the new one has a single closing marker.
    old_format = user.count("<<<END ") == user.count("<<<EVIDENCE ") and "\nSHA: " in user
    if old_format and _BLOCK_OLD.search(user):
        for m in _BLOCK_OLD.finditer(user):
            out.append(("delimiters", user[pos:m.start()] + f"<<<EVIDENCE {m.group(1)} sha={m.group(2)}>>>\n"))
            out += _split_evidence_body(m.group(3), m.group(2), chunk_shas)
            out.append(("delimiters", f"\n<<<END {m.group(1)}>>>"))
            pos = m.end()
    else:
        for m in _BLOCK_NEW.finditer(user):
            out.append(("delimiters", user[pos:m.start()] + f"<<<EVIDENCE {m.group(1)} sha="))
            out.append(("meta_sha", m.group(2)))
            out.append(("delimiters", ">>>\n"))
            out += _split_evidence_body(m.group(3), m.group(2), chunk_shas)
            pos = m.end()
    tail = user[pos:]
    label = "Question (from the user): "
    at = tail.find(label)
    if at >= 0:
        out.append(("delimiters", tail[: at + len(label)]))
        out.append(("question", tail[at + len(label):]))
    else:
        out.append(("delimiters", tail))
    # No history or timeline text is added to the prompt by the engine; the segment stays at zero.
    out.append(("timeline_history", ""))
    return out


def count_segments(pieces: list[tuple[str, str]], count) -> dict[str, int]:
    seg = {name: 0 for name in GROUPS}
    for name, text in pieces:
        seg[name] += count(text)
    return seg


def group_segments(seg: dict[str, int]) -> dict[str, int]:
    groups = {g: 0 for g in GROUP_ORDER}
    for name, n in seg.items():
        groups[GROUPS[name]] += n
    return groups


# ---------------------------------------------------------------------------
# Duplicate evidence
# ---------------------------------------------------------------------------

def _hunks(diff: str) -> list[str]:
    parts, cur = [], []
    for line in diff.split("\n"):
        if line.startswith("@@") and cur:
            parts.append("\n".join(cur))
            cur = []
        cur.append(line)
    if cur:
        parts.append("\n".join(cur))
    return [p.strip() for p in parts if p.strip()]


def duplicate_evidence(diffs: list[tuple[str, str]], count) -> dict:
    """Repeated diff text, in prompt order.

    ``diffs`` is ``[(sha, diff_text_as_shown)]``. Lines of at least ``MIN_DUP_LINE_CHARS`` characters
    (stripped) are compared. ``within_commit`` counts the second and later copies of a line inside one
    commit's diff (for example a chunk window repeated by the commit-level diff head); ``cross_commit``
    counts a line already shown for an earlier commit. A line is counted once, as within_commit if it
    repeats inside its own commit, otherwise as cross_commit. Whole repeated hunks are counted separately.
    """
    seen_global: set[str] = set()
    within_tokens = cross_tokens = within_lines = cross_lines = repeated_hunks = repeated_hunk_tokens = 0
    for _sha, diff in diffs:
        seen_local: set[str] = set()
        hseen: set[str] = set()
        for h in _hunks(diff):
            if h in hseen:
                repeated_hunks += 1
                repeated_hunk_tokens += count(h)
            hseen.add(h)
        for line in diff.split("\n"):
            key = line.strip()
            if len(key) < MIN_DUP_LINE_CHARS:
                continue
            if key in seen_local:
                within_lines += 1
                within_tokens += count(line + "\n")
            elif key in seen_global:
                cross_lines += 1
                cross_tokens += count(line + "\n")
            seen_local.add(key)
        seen_global |= seen_local
    return {"within_commit_tokens": within_tokens, "within_commit_lines": within_lines,
            "cross_commit_tokens": cross_tokens, "cross_commit_lines": cross_lines,
            "duplicate_tokens": within_tokens + cross_tokens,
            "repeated_hunks": repeated_hunks, "repeated_hunk_tokens": repeated_hunk_tokens,
            "min_line_chars": MIN_DUP_LINE_CHARS}


def diffs_from_pieces(pieces: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Re-join each commit's chunk and commit-level diff text (prompt order), keyed by the SHA line."""
    result: list[tuple[str, str]] = []
    sha, buf = "", []
    for name, text in pieces:
        if name == "meta_sha":
            if buf:
                result.append((sha, "".join(buf)))
            sha, buf = text.strip().removeprefix("SHA:").strip(), []
        elif name in ("diff_chunk_focus", "diff_commit_level"):
            buf.append(text)
    if buf:
        result.append((sha, "".join(buf)))
    return result


# ---------------------------------------------------------------------------
# Offline capture
# ---------------------------------------------------------------------------

class RecordingStub:
    """Chat client that records ``messages`` and returns an empty ``unknown`` answer. No network."""

    def __init__(self) -> None:
        self.captured: list[list[dict]] = []

        async def create(**kw):
            self.captured.append(kw["messages"])
            msg = types.SimpleNamespace(content='{"status": "unknown", "claims": [], "unknown": []}')
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=None)

        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=create))


async def capture_prompt(question: str, col, chunks):
    """Run ``RAG_Engine.answer`` against a recording stub; return (messages, retrieval)."""
    from config import Settings
    from rag.engine import RAG_Engine
    from rag.provider_health import ProviderHealth

    settings = Settings().model_copy(update={"llm_fallback_api_key": None, "answer_cache_enabled": False})
    stub = RecordingStub()
    engine = RAG_Engine(settings, col, client=stub, chunks=chunks, health=ProviderHealth())
    await engine.answer(question)
    return stub.captured[-1], engine.last_retrieval


def chunk_path_shas(retrieval) -> set[str]:
    """Commits whose diff came from ``_focused_diff`` (no stored ``diff`` metadata) and has chunk windows."""
    return {s for s in retrieval.selected if not (retrieval.meta.get(s) or {}).get("diff") and retrieval.focus.get(s)}


def profile_question(q: dict, messages: list[dict], retrieval, count, ctx) -> dict:
    pieces = split_segments(messages, chunk_path_shas(retrieval))
    seg = count_segments(pieces, count)
    total = sum(seg.values())
    whole = sum(count(m["content"]) for m in messages)
    groups = group_segments(seg)
    dup = duplicate_evidence(diffs_from_pieces(pieces), count)
    chars = sum(len(m["content"]) for m in messages)
    return {
        "id": q["id"], "category": q["category"], "question": q["question"],
        "retrieved": [ctx.key_of.get(s, s[:10]) for s in retrieval.selected], "n_commits": len(retrieval.selected),
        "history": bool(retrieval.history), "chars": chars,
        "tokens_by_segment": seg, "tokens_by_group": groups,
        "pct_by_group": {g: round(100 * n / total, 1) if total else 0.0 for g, n in groups.items()},
        "offline_total_tokens": total, "offline_whole_message_tokens": whole,
        "split_lossless": sum(len(t) for _, t in pieces) == chars,
        "duplicates": dup,
        "duplicate_pct_of_total": round(100 * dup["duplicate_tokens"] / total, 1) if total else 0.0,
    }


# ---------------------------------------------------------------------------
# Live usage recording (wrapper around the real client; engine code untouched)
# ---------------------------------------------------------------------------

def _usage_numbers(usage) -> dict:
    if usage is None:
        return {}
    dump = usage.model_dump() if hasattr(usage, "model_dump") else dict(vars(usage))
    details = dump.get("completion_tokens_details") or {}
    pdetails = dump.get("prompt_tokens_details") or {}
    return {"prompt_tokens": dump.get("prompt_tokens"), "completion_tokens": dump.get("completion_tokens"),
            "total_tokens": dump.get("total_tokens"), "reasoning_tokens": details.get("reasoning_tokens"),
            "cached_tokens": pdetails.get("cached_tokens"),
            "completion_tokens_details_keys": sorted(k for k, v in details.items() if v is not None),
            }


def json_overhead(reply: str, count) -> dict:
    """Tokens of the visible reply split into JSON syntax and string content (approximate, offline tokenizer)."""
    total = count(reply)
    try:
        data = json.loads(reply)
    except (json.JSONDecodeError, ValueError):
        return {"reply_tokens": total, "parsed": False}
    values: list[str] = []

    def walk(x):
        if isinstance(x, str):
            values.append(x)
        elif isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            for i in x.values():
                walk(i)

    walk(data)
    content = sum(count(v) for v in values)
    return {"reply_tokens": total, "parsed": True, "string_value_tokens": content,
            "json_syntax_tokens": max(0, total - content),
            "json_syntax_pct": round(100 * max(0, total - content) / total, 1) if total else 0.0}


class UsageRecorder:
    def __init__(self, count) -> None:
        self.calls: list[dict] = []
        self.count = count

    def wrap(self, client) -> None:
        original = client.chat.completions.create

        async def instrumented(**kw):
            t = time.perf_counter()
            rec = {"json_mode": "response_format" in kw, "plain_text_retry": "response_format" not in kw}
            try:
                resp = await original(**kw)
            except Exception as exc:
                rec.update(error=type(exc).__name__, status=getattr(exc, "status_code", None),
                           latency_s=round(time.perf_counter() - t, 3))
                self.calls.append(rec)
                raise
            rec.update(_usage_numbers(getattr(resp, "usage", None)))
            rec["latency_s"] = round(time.perf_counter() - t, 3)
            try:
                choice = resp.choices[0]
                rec["finish_reason"] = getattr(choice, "finish_reason", None)
                rec.update(json_overhead(choice.message.content or "", self.count))
            except Exception:
                pass
            self.calls.append(rec)
            return resp

        client.chat.completions.create = instrumented


async def run_live_sample(ids: list[str], questions: dict, col, chunks, count, tpm_budget: int) -> dict:
    from rag.provider_health import ProviderHealth
    from tests.eval.run_provider_compare import build_engine

    rows = []
    for qid in ids:
        engine, _roles, _stub = build_engine("primary", col, chunks, ProviderHealth())
        rec = UsageRecorder(count)
        rec.wrap(engine._client)
        error = None
        try:
            await engine.answer(questions[qid]["question"])
        except Exception as exc:
            error = type(exc).__name__
        rows.append({"id": qid, "calls": rec.calls, "error": error})
        spent = sum((c.get("total_tokens") or 0) for c in rec.calls)
        print(f"  live {qid} calls={len(rec.calls)} total_tokens={spent} err={error}", flush=True)
        await asyncio.sleep(max(0.0, (spent or 5000) / tpm_budget * 60))
    return {"generated_at": _now(), "tpm_budget": tpm_budget, "questions": rows}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _avg(xs):
    xs = list(xs)
    return round(sum(xs) / len(xs), 1) if xs else 0.0


def build_profile(rows: list[dict], phase8: dict | None, live: dict | None, method: str) -> dict:
    p8 = {q["id"]: q for q in (phase8 or {}).get("questions", [])}
    lv = {q["id"]: q for q in (live or {}).get("questions", [])}
    for r in rows:
        q8 = p8.get(r["id"])
        usage: dict = {}
        if q8 and q8.get("prompt_tokens") is not None:
            usage = {"source": f"{PHASE8_FILE} (reused)", "prompt_tokens": q8["prompt_tokens"],
                     "completion_tokens": q8["completion_tokens"], "total_tokens": q8.get("tokens"),
                     "reasoning_tokens": None, "phase8_prompt_chars": q8.get("prompt_chars"),
                     "plain_text_retry_calls": max(0, len(q8.get("provider_calls", [])) - 1)}
            usage["chars_match_phase8"] = q8.get("prompt_chars") == r["chars"]
        sample = lv.get(r["id"])
        if sample and sample["calls"]:
            ok = [c for c in sample["calls"] if "error" not in c]
            last = ok[-1] if ok else {}
            usage["live_sample"] = {
                "calls": len(sample["calls"]), "plain_text_retry_calls": sum(1 for c in sample["calls"] if c["plain_text_retry"]),
                "prompt_tokens": last.get("prompt_tokens"), "completion_tokens": last.get("completion_tokens"),
                "reasoning_tokens": last.get("reasoning_tokens"), "reply_tokens_offline": last.get("reply_tokens"),
                "json_syntax_tokens": last.get("json_syntax_tokens"), "json_syntax_pct": last.get("json_syntax_pct"),
                "string_value_tokens": last.get("string_value_tokens"), "finish_reason": last.get("finish_reason"),
                "completion_tokens_details_keys": last.get("completion_tokens_details_keys"),
                "error": sample.get("error")}
            if not usage.get("prompt_tokens") and last.get("prompt_tokens"):
                usage.update(source="live sample", prompt_tokens=last["prompt_tokens"],
                             completion_tokens=last["completion_tokens"], reasoning_tokens=last.get("reasoning_tokens"))
            if last.get("reasoning_tokens") is not None:
                usage["reasoning_tokens"] = last["reasoning_tokens"]
                usage["reasoning_source"] = "live sample"
        if usage.get("prompt_tokens"):
            usage["offline_over_live_prompt"] = round(r["offline_total_tokens"] / usage["prompt_tokens"], 3)
            usage["live_minus_offline_prompt"] = usage["prompt_tokens"] - r["offline_total_tokens"]
            usage["completion_share_of_total_pct"] = round(100 * usage["completion_tokens"] / (usage["prompt_tokens"] + usage["completion_tokens"]), 1)
        r["live"] = usage

    avg_groups = {g: _avg(r["tokens_by_group"][g] for r in rows) for g in GROUP_ORDER}
    avg_total = _avg(r["offline_total_tokens"] for r in rows)
    avg_seg = {s: _avg(r["tokens_by_segment"][s] for r in rows) for s in GROUPS}
    avg_pct = {g: round(100 * v / avg_total, 1) if avg_total else 0.0 for g, v in avg_groups.items()}
    avg_dup = _avg(r["duplicates"]["duplicate_tokens"] for r in rows)
    ranking = sorted(({"contributor": g, "avg_tokens": v, "avg_pct": avg_pct[g]} for g, v in avg_groups.items()),
                     key=lambda d: -d["avg_tokens"])
    fine = sorted(({"segment": s, "avg_tokens": v, "avg_pct": round(100 * v / avg_total, 1) if avg_total else 0.0}
                   for s, v in avg_seg.items()), key=lambda d: -d["avg_tokens"])

    def bucket(rs):
        rs = list(rs)
        if not rs:
            return None
        return {"ids": [r["id"] for r in rs], "avg_commits": _avg(r["n_commits"] for r in rs),
                "avg_offline_tokens": _avg(r["offline_total_tokens"] for r in rs),
                "avg_pct": {g: _avg(r["pct_by_group"][g] for r in rs) for g in GROUP_ORDER},
                "avg_duplicate_tokens": _avg(r["duplicates"]["duplicate_tokens"] for r in rs),
                "avg_live_prompt": _avg(r["live"].get("prompt_tokens") for r in rs if r["live"].get("prompt_tokens")),
                "avg_live_completion": _avg(r["live"].get("completion_tokens") for r in rs if r["live"].get("completion_tokens"))}

    live_rows = [r for r in rows if r["live"].get("prompt_tokens")]
    totals = {
        "avg_offline_total": avg_total, "avg_group_tokens": avg_groups, "avg_group_pct": avg_pct, "avg_segment_tokens": avg_seg,
        "avg_duplicate_tokens": avg_dup, "avg_duplicate_pct": round(100 * avg_dup / avg_total, 1) if avg_total else 0.0,
        "avg_live_prompt": _avg(r["live"]["prompt_tokens"] for r in live_rows),
        "avg_live_completion": _avg(r["live"]["completion_tokens"] for r in live_rows),
        "avg_offline_over_live": _avg(r["live"]["offline_over_live_prompt"] for r in live_rows),
        "avg_live_minus_offline": _avg(r["live"]["live_minus_offline_prompt"] for r in live_rows),
    }
    return {
        "generated_at": _now(), "question_ids": [r["id"] for r in rows], "token_counting": method,
        "approximation_note": ("Offline counts use " + method + ", an approximation of the Groq tokenizer for "
                               "openai/gpt-oss-120b. Provider usage is authoritative for totals."),
        "usage_reuse": {"phase8_file": PHASE8_FILE, "reused": bool(p8), "phase8_has_reasoning_tokens": False,
                        "live_sample_file": LIVE_FILE if live else None,
                        "live_sample_ids": [q["id"] for q in (live or {}).get("questions", [])]},
        "questions": rows, "average": totals, "ranking_groups": ranking, "ranking_segments": fine,
        "simple_vs_multi": {"simple": bucket(r for r in rows if not r["history"]),
                            "history_or_multi_commit": bucket(r for r in rows if r["history"])},
    }


def candidates(profile: dict) -> list[str]:
    """Optimisation candidates, each tied to a measured number from this profile."""
    avg = profile["average"]
    g = avg["avg_group_tokens"]
    pct = avg["avg_group_pct"]
    seg = avg["avg_segment_tokens"]
    total = avg["avg_offline_total"]
    out = []
    out.append(f"Diff and chunk evidence is {pct['diff and chunk evidence']}% of the offline prompt "
               f"(avg {g['diff and chunk evidence']} tokens). Chunk-focus {seg['diff_chunk_focus']} + commit-level "
               f"{seg['diff_commit_level']}. Per-commit diff budgets (MAX_DIFF_CHARS 2000, HISTORY_DIFF_CHARS 1100) "
               f"and the number of commits sent are the main lever.")
    out.append(f"Duplicate evidence averages {avg['avg_duplicate_tokens']} tokens ({avg['avg_duplicate_pct']}% of the prompt): "
               f"lines repeated within a commit's diff or already shown for an earlier commit. Removing them is lossless "
               f"for the verifier only if the verifier text (`_verification_text`) is built from the original, not the deduplicated, text.")
    sys_fixed = g["system persona"] + g["evidence-contract rules"] + g["JSON schema and format instructions"]
    out.append(f"Fixed instructions (persona + contract + schema) are {sys_fixed} tokens on every call "
               f"({round(100 * sys_fixed / total, 1) if total else 0}% of the average prompt): persona {g['system persona']}, "
               f"rules {g['evidence-contract rules']}, schema {g['JSON schema and format instructions']}. "
               f"Tightening wording gives a small, constant saving; the quote and SHA rules the verifier depends on must stay.")
    meta = g["commit metadata"]
    out.append(f"Commit metadata is {meta} tokens ({pct['commit metadata']}%): files lists {seg['meta_files']}, author line "
               f"{seg['meta_author']} (name and email), date {seg['meta_date']}, sha {seg['meta_sha']}. "
               f"The email in the author line is not cited or verified text.")
    out.append(f"Delimiters and nonce markers are {g['delimiters and nonce markers']} tokens ({pct['delimiters and nonce markers']}%): "
               f"small, a poor target and a security control.")
    out.append(f"Each commit's 40-hex SHA is sent twice, in the `sha=` evidence marker and the `SHA:` line. The SHA line costs "
               f"{seg['meta_sha']} tokens on average, so the marker repeats about as much inside the delimiters group, "
               f"and the random nonce is also sent twice per commit. A per-commit marker without the SHA, or a single SHA mention, "
               f"would cut part of the {g['delimiters and nonce markers']} delimiter tokens; the verifier maps citations by SHA, so this needs a test.")
    samples = [r["live"]["live_sample"] for r in profile["questions"] if r["live"].get("live_sample")
               and r["live"]["live_sample"].get("reasoning_tokens") is not None]
    if samples:
        rs = sum(s["reasoning_tokens"] for s in samples)
        cs = sum(s["completion_tokens"] for s in samples)
        rep = sum(s["reply_tokens_offline"] for s in samples)
        js = sum(s["json_syntax_tokens"] for s in samples)
        out.append(f"Reasoning tokens are {rs} of {cs} completion tokens ({round(100 * rs / cs, 1)}%) in the live sample "
                   f"({', '.join(q['id'] for q in profile['questions'] if q['live'].get('live_sample'))}); the visible JSON reply is about {rep} tokens, "
                   f"of which {js} ({round(100 * js / rep, 1)}%) is JSON syntax. Output spend is therefore a reasoning-effort question, "
                   f"not a JSON-format one. Completion is {avg['avg_live_completion']} tokens against {avg['avg_live_prompt']} prompt tokens (Phase 8 averages).")
    elif avg.get("avg_live_completion"):
        out.append(f"Completion averages {avg['avg_live_completion']} tokens against {avg['avg_live_prompt']} live prompt tokens (Phase 8); "
                   f"no reasoning split was recorded.")
    return out


def render_markdown(p: dict) -> str:
    L = [f"# Phase 9 token profile ({p['generated_at']})", "",
         "Measurement only. No prompt or engine code changed.", "",
         "## Method", "",
         f"- Prompts: built by the real `RAG_Engine.answer` against the eval fixtures through a stub chat client that records `messages` (no network). Questions: {', '.join(p['question_ids'])}.",
         f"- Token counting: **{p['token_counting']}**. {p['approximation_note']}",
         f"- Usage: reused from `{p['usage_reuse']['phase8_file']}` (prompt and completion tokens per question; it does not record reasoning tokens)."
         + (f" Reasoning split from a live sample of {', '.join(p['usage_reuse']['live_sample_ids'])} (`{p['usage_reuse']['live_sample_file']}`)." if p['usage_reuse']['live_sample_file'] else " No live sample merged."),
         f"- Duplicate evidence: diff lines of at least {p['questions'][0]['duplicates']['min_line_chars']} stripped characters that repeat inside one commit's diff, or were already shown for an earlier commit.",
         "- The engine adds no timeline or history text to the prompt, so that segment is 0 (history ordering is a contract rule).", ""]
    L += ["## Per question: tokens by group (offline)", "",
          "| id | commits | history | " + " | ".join(GROUP_ORDER) + " | total offline | duplicate |", "|---|---|---|" + "---|" * (len(GROUP_ORDER) + 2)]
    for r in p["questions"]:
        cells = [f"{r['tokens_by_group'][g]} ({r['pct_by_group'][g]}%)" for g in GROUP_ORDER]
        L.append(f"| {r['id']} | {r['n_commits']} | {r['history']} | " + " | ".join(cells)
                 + f" | {r['offline_total_tokens']} | {r['duplicates']['duplicate_tokens']} ({r['duplicate_pct_of_total']}%) |")
    a = p["average"]
    L.append("| **avg** | | | " + " | ".join(f"{a['avg_group_tokens'][g]} ({a['avg_group_pct'][g]}%)" for g in GROUP_ORDER)
             + f" | {a['avg_offline_total']} | {a['avg_duplicate_tokens']} ({a['avg_duplicate_pct']}%) |")
    L += ["", "## Per question: finer segments (offline tokens)", "",
          "| id | " + " | ".join(GROUPS) + " |", "|---|" + "---|" * len(GROUPS)]
    for r in p["questions"]:
        L.append(f"| {r['id']} | " + " | ".join(str(r["tokens_by_segment"][s]) for s in GROUPS) + " |")
    L.append("| **avg** | " + " | ".join(str(a["avg_segment_tokens"][s]) for s in GROUPS) + " |")

    L += ["", "## Duplicate evidence", "",
          "| id | within-commit tokens (lines) | cross-commit tokens (lines) | total duplicate | repeated hunks (tokens) |", "|---|---|---|---|---|"]
    for r in p["questions"]:
        d = r["duplicates"]
        L.append(f"| {r['id']} | {d['within_commit_tokens']} ({d['within_commit_lines']}) | {d['cross_commit_tokens']} ({d['cross_commit_lines']}) | "
                 f"{d['duplicate_tokens']} | {d['repeated_hunks']} ({d['repeated_hunk_tokens']}) |")

    L += ["", "## Live usage (Groq `usage`) versus offline estimate", "",
          "| id | live prompt | live completion | reasoning | offline prompt | offline / live | live - offline | completion % of total | retry calls | chars equal to Phase 8 |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in p["questions"]:
        u = r["live"]
        L.append(f"| {r['id']} | {u.get('prompt_tokens', '-')} | {u.get('completion_tokens', '-')} | {u.get('reasoning_tokens', 'not recorded')} | "
                 f"{r['offline_total_tokens']} | {u.get('offline_over_live_prompt', '-')} | {u.get('live_minus_offline_prompt', '-')} | "
                 f"{u.get('completion_share_of_total_pct', '-')} | {u.get('plain_text_retry_calls', '-')} | {u.get('chars_match_phase8', '-')} |")
    L.append(f"| **avg** | {a['avg_live_prompt']} | {a['avg_live_completion']} | | {a['avg_offline_total']} | {a['avg_offline_over_live']} | {a['avg_live_minus_offline']} | | | |")
    samples = [r for r in p["questions"] if r["live"].get("live_sample")]
    if samples:
        L += ["", "## Live sample: reasoning and JSON overhead", "",
              "| id | calls | plain-text retries | prompt | completion | reasoning | visible reply (offline count) | JSON syntax tokens (%) | finish |", "|---|---|---|---|---|---|---|---|---|"]
        for r in samples:
            s = r["live"]["live_sample"]
            L.append(f"| {r['id']} | {s['calls']} | {s['plain_text_retry_calls']} | {s['prompt_tokens']} | {s['completion_tokens']} | "
                     f"{s['reasoning_tokens']} | {s['reply_tokens_offline']} | {s['json_syntax_tokens']} ({s['json_syntax_pct']}%) | {s['finish_reason']} |")
    L += ["", "## Ranked contributors (average over the questions)", "", "| rank | group | avg tokens | share of offline prompt |", "|---|---|---|---|"]
    for i, c in enumerate(p["ranking_groups"], 1):
        L.append(f"| {i} | {c['contributor']} | {c['avg_tokens']} | {c['avg_pct']}% |")
    L += ["", "Finer segments:", "", "| rank | segment | avg tokens | share |", "|---|---|---|---|"]
    for i, c in enumerate(p["ranking_segments"], 1):
        L.append(f"| {i} | {c['segment']} | {c['avg_tokens']} | {c['avg_pct']}% |")
    sm = p["simple_vs_multi"]
    L += ["", "## Single-commit versus history (multi-commit) questions", "",
          "| bucket | ids | avg commits | avg offline tokens | avg duplicate | avg live prompt | avg live completion | diff share | metadata share |", "|---|---|---|---|---|---|---|---|---|"]
    for name, b in (("non-history", sm["simple"]), ("history", sm["history_or_multi_commit"])):
        if b:
            L.append(f"| {name} | {' '.join(b['ids'])} | {b['avg_commits']} | {b['avg_offline_tokens']} | {b['avg_duplicate_tokens']} | "
                     f"{b['avg_live_prompt']} | {b['avg_live_completion']} | {b['avg_pct']['diff and chunk evidence']}% | {b['avg_pct']['commit metadata']}% |")
    if not p.get("tag"):  # the candidate text describes the pre-optimisation prompt format
        L += ["", "## Optimisation candidates (each tied to a number above)", ""] + [f"{i}. {c}" for i, c in enumerate(candidates(p), 1)]
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    import os

    ap = argparse.ArgumentParser(description="Phase 9 token profile (offline) with optional small live sample.")
    ap.add_argument("--questions", default=",".join(QUESTION_IDS))
    ap.add_argument("--live-sample", default=None, help="comma-separated ids to run once on Groq for the reasoning split")
    ap.add_argument("--tpm-budget", type=int, default=6500)
    ap.add_argument("--tag", default=None, help="write phase9_token_profile_<tag>.json/.md instead of overwriting the profile")
    ns = ap.parse_args(argv)
    os.chdir(BACKEND)
    RESULTS.mkdir(exist_ok=True)
    ids = [x.strip() for x in ns.questions.split(",") if x.strip()]
    allq = {q["id"]: q for q in _load_questions()}
    count, method = make_counter()
    tmp = Path(tempfile.mkdtemp(prefix="nc_prof_"))
    try:
        _repos, col, _sha_by_key, ctx, _ingest, chunks = build_eval_store(tmp)
        rows = []
        for qid in ids:
            messages, retrieval = asyncio.run(capture_prompt(allq[qid]["question"], col, chunks))
            rows.append(profile_question(allq[qid], messages, retrieval, count, ctx))
        live_path = RESULTS / LIVE_FILE
        if ns.live_sample:
            sample_ids = [x.strip() for x in ns.live_sample.split(",") if x.strip()]
            live = asyncio.run(run_live_sample(sample_ids, allq, col, chunks, count, ns.tpm_budget))
            live_path.write_text(json.dumps(live, indent=1), encoding="utf-8")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    p8_path = RESULTS / PHASE8_FILE
    phase8 = json.loads(p8_path.read_text(encoding="utf-8")) if p8_path.exists() else None
    live = json.loads(live_path.read_text(encoding="utf-8")) if live_path.exists() else None
    profile = build_profile(rows, phase8, live, method)
    profile["tag"] = ns.tag
    stem = "phase9_token_profile" + (f"_{ns.tag}" if ns.tag else "")
    (RESULTS / f"{stem}.json").write_text(json.dumps(profile, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / f"{stem}.md").write_text(render_markdown(profile), encoding="utf-8")
    print(f"wrote {stem}.json and .md", flush=True)


if __name__ == "__main__":
    main()
