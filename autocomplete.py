"""Autocomplete engine using a trie with a per-node top-k cache.

Only the Python standard library is used at runtime. The bundled dataset is
built deterministically by scripts/build_data.py and must not be regenerated
from the old /usr/share/dict/words MD5 heuristic.
"""

from __future__ import annotations

import bisect
import heapq
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DATA_FILE = Path("data/words_popularity.tsv")


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------

def load_dataset(path: Path = DEFAULT_DATA_FILE) -> list[tuple[str, float]]:
    """Load the TSV into (word, score) pairs."""
    records: list[tuple[str, float]] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        word, score = line.split("\t", 1)
        records.append((word, float(score)))
    return records


def ensure_dataset(path: Path = DEFAULT_DATA_FILE) -> list[tuple[str, float]]:
    """Load the bundled dataset; never regenerate it at runtime."""
    if not Path(path).exists():
        raise FileNotFoundError(
            f"{path} is missing. Rebuild with 'python3 scripts/build_data.py' "
            "using the build dependencies, or restore the file from git."
        )
    return load_dataset(Path(path))


# ---------------------------------------------------------------------------
# Index
# ---------------------------------------------------------------------------

class _Node:
    """A trie node: child links plus a min-heap of its subtree's top-k words."""

    __slots__ = ("children", "top")

    def __init__(self) -> None:
        self.children: dict[str, _Node] = {}
        self.top: list[tuple[float, str]] = []


@dataclass
class QueryResult:
    suggestions: list[tuple[str, float]]
    items_examined: int
    total_words: int
    work_saved_pct: float


class TrieIndex:
    """Prefix tree where every node caches the top-k words beneath it."""

    def __init__(self, records: list[tuple[str, float]], k: int = 5) -> None:
        self.k = k
        self.total_words = len(records)
        self.root = _Node()
        for word, score in records:
            item = (score, word)
            node = self.root
            self._push_top(node, item)
            for ch in word:
                nxt = node.children.get(ch)
                if nxt is None:
                    nxt = _Node()
                    node.children[ch] = nxt
                node = nxt
                self._push_top(node, item)

    def _push_top(self, node: _Node, item: tuple[float, str]) -> None:
        heapq.heappush(node.top, item)
        if len(node.top) > self.k:
            heapq.heappop(node.top)

    def suggest(self, prefix: str, k: int | None = None) -> QueryResult:
        k = self.k if k is None else k
        # The per-node cache holds exactly self.k words. Returning more would
        # require a larger cache at build time (~20x memory for k=100 vs 5).
        k = min(k, self.k)
        node = self.root
        visited = 0
        for ch in prefix:
            visited += 1
            node = node.children.get(ch)
            if node is None:
                return QueryResult([], visited, self.total_words,
                                   self._saved(visited, self.total_words))
        cached = sorted(node.top, reverse=True)[:k]
        suggestions = [(word, score) for score, word in cached]
        items = visited + len(cached)
        return QueryResult(suggestions, items, self.total_words,
                           self._saved(items, self.total_words))

    @staticmethod
    def _saved(items: int, total: int) -> float:
        if total == 0:
            return 0.0
        return 100.0 * (1.0 - items / total)


class CompactPrefixIndex:
    """Memory-efficient index: top-k cache for prefixes <=3 chars + bisect for >=4."""

    CACHE_DEPTH = 3

    def __init__(self, records: list[tuple[str, float]], k: int = 5) -> None:
        self.k = k
        self.total_words = len(records)
        ordered = sorted(records, key=lambda item: item[0])
        self._words = [word for word, _ in ordered]
        self._scores = [score for _, score in ordered]

        heaps: dict[str, list[tuple[float, str]]] = defaultdict(list)
        for word, score in ordered:
            item = (score, word)
            for end in range(0, min(len(word), self.CACHE_DEPTH) + 1):
                bucket = heaps[word[:end]]
                heapq.heappush(bucket, item)
                if len(bucket) > k:
                    heapq.heappop(bucket)
        self._prefix_cache = {
            prefix: [(word, score) for score, word in sorted(heap, reverse=True)]
            for prefix, heap in heaps.items()
        }

    def suggest(self, prefix: str, k: int | None = None) -> QueryResult:
        k = min(self.k if k is None else k, self.k)
        if len(prefix) <= self.CACHE_DEPTH:
            suggestions = self._prefix_cache.get(prefix, [])[:k]
            items = len(prefix) + len(suggestions)
            return QueryResult(
                suggestions,
                items,
                self.total_words,
                TrieIndex._saved(items, self.total_words),
            )

        lo = bisect.bisect_left(self._words, prefix)
        hi = bisect.bisect_left(self._words, prefix + "\uffff", lo)
        top = heapq.nlargest(k, ((self._scores[i], self._words[i]) for i in range(lo, hi)))
        suggestions = [(word, score) for score, word in top]
        items = len(prefix) + (hi - lo)
        return QueryResult(
            suggestions,
            items,
            self.total_words,
            TrieIndex._saved(items, self.total_words),
        )


# ---------------------------------------------------------------------------
# Brute-force baseline and benchmarking
# ---------------------------------------------------------------------------

def brute_force(records: list[tuple[str, float]], prefix: str,
                k: int = 5) -> list[tuple[str, float]]:
    """Reference implementation: check every word, then take the best k."""
    candidates = ((score, word) for word, score in records
                  if word.startswith(prefix))
    return [(word, score) for score, word in heapq.nlargest(k, candidates)]


@dataclass
class Benchmark:
    brute_seconds: float
    index_seconds: float
    speedup: float
    reference: list[tuple[str, float]]


def benchmark(records: list[tuple[str, float]], index: TrieIndex,
              prefix: str, k: int = 5, repeat: int = 100) -> Benchmark:
    # Measure both methods the same way: averaged over the same repeat count.
    t0 = time.perf_counter()
    for _ in range(repeat):
        reference = brute_force(records, prefix, k)
    brute_seconds = (time.perf_counter() - t0) / repeat

    t0 = time.perf_counter()
    for _ in range(repeat):
        index.suggest(prefix, k)
    index_seconds = (time.perf_counter() - t0) / repeat

    speedup = brute_seconds / index_seconds if index_seconds > 0 else float("inf")
    return Benchmark(brute_seconds, index_seconds, speedup, reference)
