# backend/rag/answer_cache.py - optional verified-answer cache (Phase 11, Requirement 63)
#
# In-process, bounded (LRU + TTL), thread-safe, off by default (LLM_ANSWER_CACHE).
#
# Revision marker: the repository's collection metadata holds no HEAD SHA, ingest count or ingest
# time, and nothing is written to the Chroma store for this feature. The revision is instead
# (a) an in-memory counter that /ingest bumps after each successful ingest and (b) the collection's
# commit count, which the engine adds to the key. A restart clears the cache and the counters together.
#
# Scope: repository only. A stored response is the verified answer body (claims, quotes, timeline,
# excerpts); it holds no audio, no user or session id and no turn id. The question text is not stored,
# only inside the key hash, so an entry cannot be read back by anything but the same repo, revision,
# question, retrieval context and contract.

from __future__ import annotations

import copy
import hashlib
import logging
import re
import threading
import time
from collections import OrderedDict

from rag.contract import EVIDENCE_CONTRACT

logger = logging.getLogger(__name__)

DEFAULT_MAX_ENTRIES = 200
DEFAULT_TTL_S = 1800.0
# Bump when the verifier's behaviour changes so older cached answers stop matching.
VERIFIER_VERSION = "1"
CACHEABLE_STATUSES = ("answered", "partial")

_WS = re.compile(r"\s+")
_EDGE_PUNCT = re.compile(r"^[\W_]+|[\W_]+$")


def normalize_question(question: str | None) -> str:
    """Casefold, collapse whitespace and trim punctuation at both ends."""
    text = _WS.sub(" ", (question or "").casefold()).strip()
    return _EDGE_PUNCT.sub("", text).strip()


def contract_version() -> str:
    """Hash of the evidence contract text and the verifier version."""
    return hashlib.sha256(f"{VERIFIER_VERSION}\n{EVIDENCE_CONTRACT}".encode("utf-8")).hexdigest()[:16]


def shas_hash(shas) -> str:
    """Hash of the sorted, de-duplicated retrieval SHAs."""
    return hashlib.sha256("\n".join(sorted(set(shas))).encode("utf-8")).hexdigest()[:16]


def is_cacheable(response) -> bool:
    """True only for a fully verified answer: answered or partial, at least one claim, every claim
    verified (none left as unverified), and not a fallback or refusal response."""
    if getattr(response, "fallback", False) or getattr(response, "status", None) not in CACHEABLE_STATUSES:
        return False
    claims = getattr(response, "claims", None) or []
    return bool(claims) and all(c.get("basis") != "unverified" for c in claims)


class AnswerCache:
    def __init__(self, max_entries: int = DEFAULT_MAX_ENTRIES, ttl_s: float = DEFAULT_TTL_S,
                 clock=time.monotonic) -> None:
        self._max = max(1, int(max_entries))
        self._ttl = float(ttl_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._items: OrderedDict[str, tuple[float, str, object]] = OrderedDict()  # key -> (expiry, repo_id, value)
        self._revisions: dict[str, int] = {}
        self.hits = 0
        self.misses = 0

    # ----- keys and revisions -----

    def revision(self, repo_id: str) -> int:
        with self._lock:
            return self._revisions.get(repo_id, 0)

    def key(self, repo_id: str, revision, question: str, retrieved_shas, contract: str | None = None) -> str:
        parts = [repo_id, f"{self.revision(repo_id)}:{revision}", normalize_question(question),
                 shas_hash(retrieved_shas), contract or contract_version()]
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

    # ----- operations -----

    def get(self, key: str):
        """A copy of the stored response, or None. A hit refreshes the entry's LRU position."""
        with self._lock:
            item = self._items.get(key)
            if item is not None and item[0] <= self._clock():
                del self._items[key]
                item = None
            if item is None:
                self.misses += 1
                return None
            self._items.move_to_end(key)
            self.hits += 1
            value = item[2]
        out = copy.deepcopy(value)
        return out

    def put(self, key: str, repo_id: str, response) -> bool:
        """Store a copy of a verified response. Returns False (and stores nothing) if not cacheable."""
        if not is_cacheable(response):
            return False
        stored = copy.deepcopy(response)
        stored.turn_id = ""   # a hit gets a new turn id from the API layer
        stored.repo_id = ""
        with self._lock:
            self._items[key] = (self._clock() + self._ttl, repo_id, stored)
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)
        return True

    def invalidate_repo(self, repo_id: str) -> int:
        """Drop every entry of *repo_id* and move its revision on. Returns the entries dropped."""
        with self._lock:
            self._revisions[repo_id] = self._revisions.get(repo_id, 0) + 1
            stale = [k for k, v in self._items.items() if v[1] == repo_id]
            for k in stale:
                del self._items[k]
        return len(stale)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def stats(self) -> dict:
        with self._lock:
            return {"hits": self.hits, "misses": self.misses, "entries": len(self._items)}


_shared: AnswerCache | None = None
_shared_lock = threading.Lock()


def shared_cache(settings=None) -> AnswerCache:
    """The process-wide cache, sized from *settings* on first use."""
    global _shared
    with _shared_lock:
        if _shared is None:
            size = getattr(settings, "answer_cache_max_entries", DEFAULT_MAX_ENTRIES)
            ttl = getattr(settings, "answer_cache_ttl_s", DEFAULT_TTL_S)
            _shared = AnswerCache(size if isinstance(size, int) else DEFAULT_MAX_ENTRIES,
                                  ttl if isinstance(ttl, (int, float)) else DEFAULT_TTL_S)
        return _shared


def reset_shared_cache() -> None:
    global _shared
    with _shared_lock:
        _shared = None
