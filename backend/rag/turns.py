# backend/rag/turns.py - short-lived store of answered turns
#
# Each answer (typed or spoken) is kept for a while under an unguessable turn id so
# the browser can fetch its full structured evidence - claims, quotes, timeline,
# unknowns and the excerpts shown to the model - without squeezing it into
# response headers. In memory, bounded (LRU) and expiring; nothing is persisted.

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

MAX_TURNS = 200
TTL_SECONDS = 30 * 60


class TurnStore:
    def __init__(self, max_turns: int = MAX_TURNS, ttl_s: float = TTL_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._max, self._ttl, self._clock = max_turns, ttl_s, clock
        self._items: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, record: dict) -> str:
        turn_id = secrets.token_hex(8)
        with self._lock:
            self._purge()
            self._items[turn_id] = (self._clock(), {**record, "turn_id": turn_id})
            while len(self._items) > self._max:
                self._items.popitem(last=False)
        return turn_id

    def get(self, turn_id: str) -> dict | None:
        with self._lock:
            self._purge()
            item = self._items.get(turn_id)
            return dict(item[1]) if item else None

    def _purge(self) -> None:
        now = self._clock()
        for key in [k for k, (ts, _) in self._items.items() if now - ts > self._ttl]:
            del self._items[key]


def turn_record(question: str, response, repo_id: str | None, session_id: str | None = None) -> dict:
    """The structured evidence of one answered turn (everything except audio).

    *session_id* (hosted demo only) is the Judge_Session that owns the turn; local mode leaves it out.
    """
    record = _turn_fields(question, response, repo_id)
    if session_id is not None:
        record["session_id"] = session_id
    return record


def turn_visible_to(record: dict | None, session_id: str | None, demo_mode: bool) -> bool:
    """Local mode: always. Demo mode: only the owning session (a missing id on either side is a no)."""
    if record is None:
        return False
    if not demo_mode:
        return True
    owner = record.get("session_id")
    return bool(owner) and bool(session_id) and owner == session_id


def _turn_fields(question: str, response, repo_id: str | None) -> dict:
    return {
        "repo_id": repo_id,
        "question": question,
        "text": response.text,
        "status": getattr(response, "status", "answered"),
        "cited_shas": list(response.cited_shas),
        "retrieved_shas": list(getattr(response, "retrieved_shas", []) or []),
        "claims": list(getattr(response, "claims", []) or []),
        "timeline": list(getattr(response, "timeline", []) or []),
        "timeline_note": getattr(response, "timeline_note", ""),
        "unknowns": list(getattr(response, "unknowns", []) or []),
        "evidence": dict(getattr(response, "evidence", {}) or {}),
        "history": bool(getattr(response, "history", False)),
    }
