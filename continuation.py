"""Next-word prediction from bundled n-gram statistics and phrase fixtures.

Current-word completion stays in autocomplete.py. This module only handles the
user's "include next" scope. It is deliberately small: no model, no network.
"""

from __future__ import annotations

import gzip
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, NamedTuple

from scripts.data_utils import STOPWORDS, tokenize

DEFAULT_DATA_DIR = Path("data/generated")
CONTEXT_TOKENS = 12
MAX_NGRAM_ORDER = 5
MIN_PHRASE_COUNT = 50
MIN_PHRASE_RATIO = 0.30

TOPICS = ("general", "technology", "food")
FORMALITIES = ("formal", "informal")
TOPIC_TERM_FILES = {
    "technology": "technology_terms.tsv.gz",
    "food": "food_terms.tsv.gz",
}


class ProfileKey(NamedTuple):
    topic: str
    formality: str

    @property
    def label(self) -> str:
        return f"{self.topic}:{self.formality}"


@dataclass
class ContinuationResult:
    word: str
    score: float
    confidence: float
    source: str
    continuation: str | None = None


@dataclass
class ContinuationResponse:
    suggestions: list[ContinuationResult]
    coverage: float
    context_length: int
    profile: str


@dataclass
class _Candidate:
    word: str
    score: float
    count: int
    total: int
    order: int


def _iter_gz_tsv(path: Path) -> Iterator[list[str]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield line.rstrip("\n").split("\t")


def load_ngrams(path: Path) -> dict[int, dict[str, list[tuple[str, int]]]]:
    """Load n-grams indexed by (order, context_prefix) for O(1) lookup."""
    indexed: dict[int, dict[str, list[tuple[str, int]]]] = {
        n: defaultdict(list) for n in range(1, MAX_NGRAM_ORDER + 1)
    }
    for order_s, gram, count_s in _iter_gz_tsv(path):
        order = int(order_s)
        prefix, sep, word = gram.rpartition(" ")
        if not sep:
            prefix, word = "", gram
        if word not in STOPWORDS and len(word) > 1:
            indexed[order][prefix].append((word, int(count_s)))
    return {order: dict(buckets) for order, buckets in indexed.items()}


def load_phrases(path: Path) -> dict[str, tuple[int, int]]:
    phrases: dict[str, tuple[int, int]] = {}
    for keyword, count, word_count in _iter_gz_tsv(path):
        phrases[keyword] = (int(count), int(word_count))
    return phrases


def load_terms(path: Path) -> dict[str, float]:
    return {term: float(score) for term, score, _source in _iter_gz_tsv(path)}


def _index_phrases(phrases: dict[str, tuple[int, int]]) -> dict[str, tuple[str, int]]:
    """Map eligible phrase prefixes to their highest-count (phrase, count)."""
    by_prefix: dict[str, tuple[str, int]] = {}
    for phrase, (count, word_count) in phrases.items():
        if not (2 <= word_count <= 5 and count >= MIN_PHRASE_COUNT):
            continue
        words = phrase.split(" ")
        for split in range(1, min(len(words), 5)):
            prefix = " ".join(words[:split])
            best = by_prefix.get(prefix)
            if best is None or (count, phrase) > (best[1], best[0]):
                by_prefix[prefix] = (phrase, count)
    return by_prefix


class DomainProfile:
    """One loaded (topic, formality) configuration."""

    def __init__(self, key: ProfileKey, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.key = key
        self.ngrams = load_ngrams(data_dir / f"ngrams_{key.formality}.tsv.gz")
        self.phrases = load_phrases(data_dir / "phrases.tsv.gz")
        self._phrase_by_prefix = _index_phrases(self.phrases)
        term_file = TOPIC_TERM_FILES.get(key.topic)
        self.terms = load_terms(data_dir / term_file) if term_file else {}

    @property
    def name(self) -> str:
        return self.key.label

    def matches_for(self, order: int, prefix: str) -> list[tuple[str, int]]:
        return self.ngrams[order].get(prefix, [])

    def term_boost(self, word: str) -> float:
        return 1.0 + self.terms.get(word, 0.0)

    def promote_phrase(self, tokens: list[str], word: str,
                       count: int, total: int) -> str | None:
        if count < MIN_PHRASE_COUNT or (count / total) < MIN_PHRASE_RATIO:
            return None
        tail = tokens + [word]
        min_span = 2 if tokens else 1
        for span in range(min(4, len(tail)), min_span - 1, -1):
            seed = " ".join(tail[-span:])
            match = self._phrase_by_prefix.get(seed)
            if match is not None:
                phrase, phrase_count = match
                if phrase_count >= MIN_PHRASE_COUNT and (phrase_count / total) >= MIN_PHRASE_RATIO:
                    return phrase
        return None


class ProfileRegistry:
    """Loads each profile once and reuses it."""

    def __init__(self, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.data_dir = data_dir
        self._cache: dict[ProfileKey, DomainProfile] = {}

    def get(self, topic: str, formality: str) -> DomainProfile:
        if topic not in TOPICS:
            raise ValueError(f"unknown topic: {topic}")
        if formality not in FORMALITIES:
            raise ValueError(f"unknown formality: {formality}")
        key = ProfileKey(topic, formality)
        if key not in self._cache:
            self._cache[key] = DomainProfile(key, self.data_dir)
        return self._cache[key]


class NgramContinuation:
    """Suggest the next word, promoting to a phrase only on strong evidence."""

    def __init__(self, profile: DomainProfile) -> None:
        self.profile = profile

    def suggest(self, context: str, k: int = 5) -> ContinuationResponse:
        tokens = tokenize(context)[-CONTEXT_TOKENS:]
        attempted = min(MAX_NGRAM_ORDER, len(tokens) + 1)
        candidates: dict[str, _Candidate] = {}
        covered_orders = 0

        for order in range(attempted, 0, -1):
            prefix = " ".join(tokens[-(order - 1):]) if order > 1 else ""
            matches = self.profile.matches_for(order, prefix)
            if not matches:
                continue
            covered_orders += 1
            total = sum(count for _, count in matches) or 1
            discount = 0.5 ** (attempted - order)
            for word, count in matches:
                score = (count / total) * discount * self.profile.term_boost(word)
                prev = candidates.get(word)
                if prev is None or score > prev.score:
                    candidates[word] = _Candidate(word, score, count, total, order)
            if len(candidates) >= k:
                break

        if not candidates:
            return ContinuationResponse([], 0.0, len(tokens), self.profile.name)

        best = sorted(candidates.values(), key=lambda c: (-c.score, c.word))[:k]
        suggestions = [
            ContinuationResult(
                word=c.word,
                score=c.score,
                confidence=c.count / c.total,
                source=f"ngram:{c.order}",
                continuation=self.profile.promote_phrase(tokens, c.word, c.count, c.total),
            )
            for c in best
        ]
        coverage = covered_orders / attempted if attempted else 0.0
        return ContinuationResponse(suggestions, coverage, len(tokens), self.profile.name)
