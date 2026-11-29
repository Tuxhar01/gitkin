# Phase 3: quote verification for elided / diff-marked quotes, identifier-safe cleaning, SHA-free prose.

from __future__ import annotations

import json

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from rag.contract import _clean_sentence, normalize, quote_in_evidence, verify

EVIDENCE_TEXT = ('import sqlite3\nimport time\n\nDB_PATH = "ledger.db"\nDATABASE_PATH = "ledger.db"\n\n'
                 'def connect():\n    return sqlite3.connect(DATABASE_PATH)\n')
EVIDENCE = normalize(EVIDENCE_TEXT)


def test_elided_and_diff_marked_quotes_verify_when_every_piece_is_verbatim_and_ordered():
    assert quote_in_evidence('import sqlite3 +DATABASE_PATH = "ledger.db" ... +return sqlite3.connect(DATABASE_PATH)', EVIDENCE)
    assert quote_in_evidence('DB_PATH = "ledger.db" \u2026 def connect():', EVIDENCE)


def test_reordered_fabricated_or_trivial_pieces_are_rejected():
    assert not quote_in_evidence("return sqlite3.connect(DATABASE_PATH) ... import sqlite3", EVIDENCE)
    assert not quote_in_evidence("import sqlite3 ... import psycopg as postgres", EVIDENCE)
    assert not quote_in_evidence("db ... connect", EVIDENCE)            # pieces too short
    assert not quote_in_evidence("sqlite3", EVIDENCE)                   # quote too short


def test_cleaning_keeps_identifiers_and_drops_markdown():
    assert (_clean_sentence("The **commit** set `REQUEST_TIMEOUT` and ASYNC_WRITES in get_balance, *not* __init__.")
            == "The commit set REQUEST_TIMEOUT and ASYNC_WRITES in get_balance, not __init__.")


def test_sha_prefixes_are_removed_from_spoken_claims():
    sha = "ba2961b336e7d01295f1d818ad7fb956f4f97db5"
    raw = json.dumps({"claims": [{"text": f"The commit {sha[:8]} changed the timeout to 30 seconds.",
                                  "basis": "documented", "commits": [sha], "quote": "REQUEST_TIMEOUT = 30"}]})
    r = verify(raw, [sha], {sha: normalize("Diff: -REQUEST_TIMEOUT = 5 +REQUEST_TIMEOUT = 30")}, {sha: "Apply black"})
    assert r.claims[0]["text"] == "The commit changed the timeout to 30 seconds."
    assert sha[:8] not in r.text.replace(f"[SHA:{sha}]", "")


_slices = st.lists(st.tuples(st.integers(0, len(EVIDENCE) - 1), st.integers(6, 30)), min_size=2, max_size=4)


# Feature: necrocommit, Property 19: ordered verbatim pieces of the evidence always verify
@given(spans=_slices)
@settings(max_examples=100, deadline=None)
def test_ordered_evidence_slices_joined_by_ellipsis_verify(spans):
    starts = sorted({s for s, _ in spans})
    pieces, last_end = [], 0
    for start, (_, length) in zip(starts, spans):
        if start < last_end:
            continue
        piece = EVIDENCE[start:start + length].strip()
        if len(piece) >= 4 and "..." not in piece and not piece.startswith(("+", "-")):
            pieces.append(piece)
            last_end = start + length
    assume(len(pieces) >= 2 and sum(map(len, pieces)) >= 12)
    assert quote_in_evidence(" ... ".join(pieces), EVIDENCE)


# Feature: necrocommit, Property 20: a quote with any non-evidence piece never verifies
@given(real=st.integers(0, len(EVIDENCE) - 20), fake=st.text(alphabet="qwxz0189", min_size=8, max_size=20),
       fake_first=st.booleans())
@settings(max_examples=100, deadline=None)
def test_quotes_containing_a_fabricated_piece_are_rejected(real, fake, fake_first):
    assume(fake not in EVIDENCE)
    genuine = EVIDENCE[real:real + 16].strip()
    assume(len(genuine) >= 4)
    quote = f"{fake} ... {genuine}" if fake_first else f"{genuine} ... {fake}"
    assert not quote_in_evidence(quote, EVIDENCE)

def test_post_change_code_and_comment_text_quotes_verify():
    from ingestion.models import CommitRecord
    from rag.engine import _verification_text
    diff = ("@@ -1,3 +1,3 @@\n-import hashlib\n+import bcrypt\n \n-API_KEY_DIGESTS = set()\n+API_KEY_HASHES = []\n"
            "@@ -0,0 +1,2 @@\n+# Semicolon, not comma: Excel uses ';' as the list separator,\n+# so comma exports opened as one column.\n")
    ev = _verification_text(CommitRecord("a" * 40, "A", "a@x", "2024", "Switch hashing", diff, ["auth.py"]))
    assert quote_in_evidence("import bcrypt API_KEY_HASHES = []", ev)                      # post-change code
    assert quote_in_evidence("import hashlib API_KEY_DIGESTS = set()", ev)                 # pre-change code
    assert quote_in_evidence("Excel uses ';' as the list separator, so comma exports opened as one column.", ev)
    assert not quote_in_evidence("import bcrypt API_KEY_DIGESTS = set()", ev)              # mixes the two sides

def test_hunk_headers_in_quotes_mark_gaps_between_verbatim_pieces():
    assert quote_in_evidence("import sqlite3\n@@\n+return sqlite3.connect(DATABASE_PATH)", EVIDENCE)
    assert quote_in_evidence("import sqlite3 @@ -8,3 +8,3 @@ return sqlite3.connect(DATABASE_PATH)", EVIDENCE)
    assert not quote_in_evidence("return sqlite3.connect(DATABASE_PATH) @@ import sqlite3", EVIDENCE)