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


def turn_record(question: str, response, repo_id: str | None) -> dict:
    """The structured evidence of one answered turn (everything except audio)."""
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
