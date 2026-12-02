# backend/rag/retrieval.py - hybrid, repository-scoped retrieval
#
# Four ranked lists are fused with reciprocal-rank fusion (RRF):
#   1. vector search over whole-commit documents,
#   2. vector search over hunk chunks (file path + diff window) - finds buried changes,
#   3. BM25 over commit messages, file paths and diff identifiers,
#   4. BM25 over hunk chunks.
# History questions ("how did X evolve", "which commit", "currently") expand the
# seed commits with other commits touching the same files, then the evidence is
# presented oldest first. Everything reads only the repository's own collections.

from __future__ import annotations

import json
import logging
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

RRF_K = 60
HISTORY_LIMIT = 10
HUB_SHARE = 0.15       # files touched by more than this share of commits are not used for expansion
HUB_MIN_COMMITS = 5
VECTOR_COMMITS = 15
VECTOR_CHUNKS = 40
LEXICAL_RESULTS = 40
MAX_FOCUS_CHUNKS = 2

_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "by", "at", "from", "as", "is", "are",
    "was", "were", "be", "been", "it", "its", "this", "that", "these", "those", "did", "does", "do", "how", "what",
    "why", "which", "who", "when", "where", "there", "their", "they", "we", "you", "i", "me", "my", "our", "about",
    "into", "than", "then", "so", "if", "not", "no", "yes", "can", "could", "would", "should", "has", "have", "had",
    "any", "all", "some", "use", "uses", "used", "using", "commit", "commits", "repository", "repo", "code",
}
_HISTORY = re.compile(
    r"\b(evolv\w*|evolution|histor\w*|over time|trace|timeline|progress\w*|introduc\w*|when (?:was|did|were)"
    r"|which commit|first|originally|later|since|currently|still|today|now|anymore|no longer|remov\w*"
    r"|replac\w*|fix(?:ed|es)?|bug|regress\w*|revert\w*|chang\w* over)\b", re.I)


# Code identifiers with a separator or camelCase: X-Request-ID, REQUEST_TIMEOUT, requestTimeout, SHA-256.
_IDENTIFIER = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)+\b|\b[a-z]+[A-Z][A-Za-z0-9]*\b")


def identifiers(question: str) -> list[str]:
    return list(dict.fromkeys(m.lower() for m in _IDENTIFIER.findall(question or "") if len(m) >= 4))


def is_history_question(question: str) -> bool:
    return bool(_HISTORY.search(question or ""))


def _stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            token = token[: -len(suffix)]
            break
    if token.endswith("e") and len(token) > 4:
        token = token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    """Words and identifiers: REQUEST_TIMEOUT, requestTimeout and X-Request-ID all yield 'request'."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text or "")
    out: list[str] = []
    for tok in re.findall(r"[A-Za-z]+|\d+", text):
        low = tok.lower()
        if low in _STOP or len(low) < 2:
            continue
        out.append(low if low.isdigit() else _stem(low))
    return out


def strip_repo_name(question: str, name: str | None) -> str:
    """The repository is already selected, so its name only drags in README-style commits."""
    if not isinstance(name, str) or not name.strip():
        return question
    stripped = re.sub(rf"\b{re.escape(name.strip())}(?:'s|\u2019s)?\b", " ", question, flags=re.I)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return stripped or question


class BM25:
    def __init__(self, entries: list[tuple[str, str]], k1: float = 1.2, b: float = 0.75) -> None:
        """*entries*: (key, text)."""
        self.k1, self.b = k1, b
        self.tf: dict[str, Counter] = {}
        self.len: dict[str, int] = {}
        df: Counter = Counter()
        for key, text in entries:
            counts = Counter(tokenize(text))
            self.tf[key] = counts
            self.len[key] = sum(counts.values()) or 1
            df.update(counts.keys())
        self.n = len(self.tf)
        self.avg = (sum(self.len.values()) / self.n) if self.n else 1.0
        self.idf = {t: math.log(1 + (self.n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def search(self, query: list[str], limit: int) -> list[tuple[str, float]]:
        terms = [t for t in dict.fromkeys(query) if t in self.idf]
        if not terms:
            return []
        scores: list[tuple[str, float]] = []
        for key, counts in self.tf.items():
            s = 0.0
            norm = self.k1 * (1 - self.b + self.b * self.len[key] / self.avg)
            for t in terms:
                f = counts.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + norm)
            if s > 0:
                scores.append((key, s))
        scores.sort(key=lambda kv: kv[1], reverse=True)
        return scores[:limit]


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def parse_time(ts: object) -> float:
    """Seconds since the epoch for an ISO timestamp (naive means UTC); 0.0 if unparseable.

    Subtracting from the epoch (rather than datetime.timestamp()) works for any year on Windows.
    """
    try:
        dt = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        return (dt - _EPOCH).total_seconds()
    except OverflowError:
        return 0.0


def rrf(rankings: list[list[str]]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(dict.fromkeys(ranking)):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    return scores


@dataclass
class Retrieval:
    selected: list[str]                       # SHAs given to the model, in prompt order
    ranked: list[str]                         # fused ranking before history expansion
    history: bool
    meta: dict[str, dict] = field(default_factory=dict)
    documents: dict[str, str] = field(default_factory=dict)
    focus: dict[str, list[str]] = field(default_factory=dict)   # sha -> matched hunk windows
    expanded: list[str] = field(default_factory=list)           # SHAs added by file expansion
    scores: dict[str, float] = field(default_factory=dict)      # fused RRF score of the top ranked SHAs


logger = logging.getLogger(__name__)


def _query(collection, **kwargs) -> dict:
    """collection.query with one short retry: a freshly written persistent collection can
    briefly report "Nothing found on disk" for its HNSW segment on some platforms."""
    for attempt, pause in enumerate((0.2, 0.6, None)):
        try:
            return collection.query(**kwargs)
        except Exception as exc:
            if pause is None:
                raise
            logger.warning("Vector query failed (%s, attempt %d); retrying", type(exc).__name__, attempt + 1)
            time.sleep(pause)
    raise RuntimeError("unreachable")


def _as_dict(result: object) -> dict | None:
    return result if isinstance(result, dict) else None


class Retriever:
    """Hybrid retrieval over one repository's commit and chunk collections."""

    def __init__(self, commits, chunks=None, repo_name: str | None = None) -> None:
        self.commits = commits
        self.chunks = chunks
        meta = getattr(commits, "metadata", None)
        self.repo_name = repo_name or (meta.get("name") if isinstance(meta, dict) else None)
        self._key: tuple | None = None
        self.meta: dict[str, dict] = {}
        self.docs: dict[str, str] = {}
        self.chunk_docs: dict[str, str] = {}
        self.chunk_sha: dict[str, str] = {}
        self.paths: dict[str, set[str]] = {}
        self.file_counts: Counter = Counter()
        self.commit_index: BM25 | None = None
        self.chunk_index: BM25 | None = None
        self.last: Retrieval | None = None
        self.degraded = False
        self.search_text: dict[str, str] = {}

    def _count(self, col) -> int:
        try:
            n = col.count()
            return n if isinstance(n, int) else 0
        except Exception:
            return 0

    def _snapshot(self) -> None:
        """(Re)build the lexical indexes and path map when the collections change."""
        key = (self._count(self.commits), self._count(self.chunks) if self.chunks is not None else 0)
        if key == self._key:
            return
        self._key = key
        data = _as_dict(self.commits.get(include=["metadatas", "documents"]))
        entries: list[tuple[str, str]] = []
        if data:
            for sha, meta, doc in zip(data.get("ids") or [], data.get("metadatas") or [], data.get("documents") or []):
                self._remember(sha, meta or {}, doc or "")
                msg = self.meta[sha].get("message", "")
                entries.append((sha, f"{msg} {msg} {' '.join(self.paths[sha])} {(doc or '')[:3000]}"))
        self.file_counts = Counter()
        for paths in self.paths.values():
            self.file_counts.update(paths)
        self.commit_index = BM25(entries) if entries else None
        chunk_entries: list[tuple[str, str]] = []
        if self.chunks is not None:
            cdata = _as_dict(self.chunks.get(include=["metadatas", "documents"]))
            if cdata:
                for cid, meta, doc in zip(cdata.get("ids") or [], cdata.get("metadatas") or [],
                                          cdata.get("documents") or []):
                    sha = (meta or {}).get("sha")
                    if sha:
                        self.chunk_docs[cid], self.chunk_sha[cid] = doc or "", sha
                        chunk_entries.append((cid, doc or ""))
        self.chunk_index = BM25(chunk_entries) if chunk_entries else None
        # Lowercased full text per commit (message, whole diff, hunk windows) for identifier lookup.
        texts: dict[str, list[str]] = {s: [str(self.meta[s].get("message", "")), self.docs.get(s, "")] for s in self.meta}
        for cid, sha in self.chunk_sha.items():
            texts.setdefault(sha, []).append(self.chunk_docs.get(cid, ""))
        self.search_text = {s: " ".join(parts).lower() for s, parts in texts.items()}

    def _remember(self, sha: str, meta: dict, doc: str | None) -> None:
        self.meta[sha] = meta
        if doc is not None:
            self.docs[sha] = doc
        try:
            paths = json.loads(meta.get("file_paths", "[]"))
        except (TypeError, ValueError):
            paths = []
        self.paths[sha] = {p for p in paths if isinstance(p, str)}

    def retrieve(self, question: str, k: int) -> Retrieval:
        query = strip_repo_name(question, self.repo_name)
        history = is_history_question(question)
        self._snapshot()
        total = self._count(self.commits)
        rankings: list[list[str]] = []
        focus: dict[str, list[str]] = {}

        self.degraded = False
        try:
            vec = _query(self.commits, query_texts=[query], n_results=max(1, min(max(3 * k, VECTOR_COMMITS), total)))
        except Exception as exc:  # keep answering from the lexical index (built via get(), not HNSW)
            logger.error("Vector search unavailable, using lexical retrieval only: %s", exc)
            vec, self.degraded = {"ids": [[]], "metadatas": [[]], "documents": [[]]}, True
        ids = vec.get("ids", [[]])[0]
        metas = vec.get("metadatas", [[]])[0] or [{}] * len(ids)
        docs = (vec.get("documents") or [[]])[0] or [None] * len(ids)
        for sha, meta, doc in zip(ids, metas, docs):
            if sha not in self.meta or doc is not None:
                self._remember(sha, meta or {}, doc)
        rankings.append(list(ids))

        def add_focus(cid: str) -> None:
            sha = self.chunk_sha.get(cid)
            if sha and cid in self.chunk_docs:
                bucket = focus.setdefault(sha, [])
                if cid not in bucket:
                    bucket.append(cid)

        n_chunks = self._count(self.chunks) if self.chunks is not None else 0
        if n_chunks:
            try:
                cv = _query(self.chunks, query_texts=[query], n_results=min(n_chunks, VECTOR_CHUNKS))
            except Exception as exc:
                logger.error("Chunk vector search unavailable: %s", exc)
                cv, self.degraded = {"ids": [[]], "metadatas": [[]], "documents": [[]]}, True
            chunk_ids = cv.get("ids", [[]])[0]
            for cid, meta, doc in zip(chunk_ids, cv.get("metadatas", [[]])[0], (cv.get("documents") or [[]])[0]):
                if (meta or {}).get("sha"):
                    self.chunk_sha[cid], self.chunk_docs[cid] = meta["sha"], doc or ""
                add_focus(cid)
            rankings.append([self.chunk_sha[c] for c in chunk_ids if c in self.chunk_sha])

        tokens = tokenize(query)
        if tokens and self.commit_index:
            rankings.append([key for key, _ in self.commit_index.search(tokens, LEXICAL_RESULTS)])
        if tokens and self.chunk_index:
            hits = self.chunk_index.search(tokens, LEXICAL_RESULTS)
            for cid, _ in hits:
                add_focus(cid)
            rankings.append([self.chunk_sha[cid] for cid, _ in hits])

        fused = rrf(rankings)
        ranked = sorted(fused, key=lambda s: fused[s], reverse=True)
        idents = identifiers(question)
        if idents:
            # An exact identifier from the question is high-precision evidence: pin those commits first.
            def has(sha: str) -> bool:
                text = self.search_text.get(sha) or (str(self.meta.get(sha, {}).get("message", "")) + " "
                                                      + self.docs.get(sha, "")).lower()
                return any(i in text for i in idents)
            pinned = [s for s in ranked if has(s)] + [s for s in self.search_text if s not in fused and has(s)]
            ranked = pinned + [s for s in ranked if s not in pinned]
        if not ranked and total:
            raise RuntimeError("retrieval returned nothing for a non-empty repository")
        if history:
            selected, expanded = self._expand(ranked, k)
            selected.sort(key=lambda s: parse_time(self.meta.get(s, {}).get("timestamp")))
        else:
            selected, expanded = ranked[:k], []
        result = Retrieval(
            selected=selected, ranked=ranked, history=history,
            meta={s: self.meta.get(s, {}) for s in selected},
            documents={s: self.docs.get(s, "") for s in selected},
            focus={s: [self.chunk_docs[c] for c in focus.get(s, [])[:MAX_FOCUS_CHUNKS]] for s in selected},
            expanded=expanded,
            scores={s: fused[s] for s in ranked[:HISTORY_LIMIT] if s in fused},
        )
        self.last = result
        return result

    def _expand(self, ranked: list[str], k: int) -> tuple[list[str], list[str]]:
        """Seeds plus related commits touching the same (non-hub) files, all with some relevance."""
        limit = max(k, HISTORY_LIMIT)
        n = max(1, len(self.paths))
        hub = {p for p, c in self.file_counts.items() if c >= HUB_MIN_COMMITS and c / n > HUB_SHARE}

        def substantive(sha: str) -> bool:
            """Touches at least one file that is not a hub (README, VERSION, CHANGELOG...)."""
            return bool(self.paths.get(sha, set()) - hub)

        # Housekeeping commits that only touch hub files go last.
        rest = [s for s in ranked if substantive(s)] + [s for s in ranked if not substantive(s)]
        top = rest[:k]                      # expansion only adds: the best k are always kept
        seeds = top[:3]
        files: set[str] = set()
        for s in seeds:
            files |= self.paths.get(s, set()) - hub
        related = [s for s in ranked if s not in top and self.paths.get(s, set()) & files]
        picked = list(dict.fromkeys(top + related + rest))[:limit]
        expanded = [s for s in picked if s in related]
        return picked, expanded