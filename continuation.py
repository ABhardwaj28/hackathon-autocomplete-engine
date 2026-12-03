"""Next-word prediction from bundled n-gram statistics and phrase fixtures.

Current-word completion stays in autocomplete.py. This module only handles the
user's "include next" scope. It is deliberately small: no model, no network.
"""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from pathlib import Path

from scripts.data_utils import STOPWORDS

DEFAULT_DATA_DIR = Path("data/generated")
TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")
CONTEXT_TOKENS = 12
MAX_NGRAM_ORDER = 5
MIN_PHRASE_COUNT = 50
MIN_PHRASE_RATIO = 0.30

TOPICS = ("general", "technology", "food")
FORMALITIES = ("formal", "informal")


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


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def load_ngrams(path: Path) -> dict[int, dict[str, int]]:
    counts = {n: {} for n in range(1, MAX_NGRAM_ORDER + 1)}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            order, gram, count = line.rstrip("\n").split("\t")
            counts[int(order)][gram] = int(count)
    return counts


def load_phrases(path: Path) -> dict[str, tuple[int, int]]:
    phrases: dict[str, tuple[int, int]] = {}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            keyword, count, word_count = line.rstrip("\n").split("\t")
            phrases[keyword] = (int(count), int(word_count))
    return phrases


def load_terms(path: Path) -> dict[str, float]:
    terms: dict[str, float] = {}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            term, score, _source = line.rstrip("\n").split("\t")
            terms[term] = float(score)
    return terms


class DomainProfile:
    """One loaded (topic, formality) configuration."""

    def __init__(self, topic: str, formality: str, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.topic = topic
        self.formality = formality
        self.ngrams = load_ngrams(data_dir / f"ngrams_{formality}.tsv.gz")
        self.phrases = load_phrases(data_dir / "phrases.tsv.gz")
        self.terms: dict[str, float] = {}
        if topic == "technology":
            self.terms = load_terms(data_dir / "technology_terms.tsv.gz")
        elif topic == "food":
            self.terms = load_terms(data_dir / "food_terms.tsv.gz")

    @property
    def name(self) -> str:
        return f"{self.topic}:{self.formality}"


class ProfileRegistry:
    """Loads each profile once and reuses it."""

    def __init__(self, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.data_dir = data_dir
        self._cache: dict[tuple[str, str], DomainProfile] = {}

    def get(self, topic: str, formality: str) -> DomainProfile:
        if topic not in TOPICS:
            raise ValueError(f"unknown topic: {topic}")
        if formality not in FORMALITIES:
            raise ValueError(f"unknown formality: {formality}")
        key = (topic, formality)
        if key not in self._cache:
            self._cache[key] = DomainProfile(topic, formality, self.data_dir)
        return self._cache[key]


class NgramContinuation:
    """Suggest the next word, promoting to a phrase only on strong evidence."""

    def __init__(self, profile: DomainProfile) -> None:
        self.profile = profile

    def suggest(self, context: str, k: int = 5) -> ContinuationResponse:
        tokens = tokenize(context)[-CONTEXT_TOKENS:]
        attempted = min(MAX_NGRAM_ORDER, len(tokens) + 1)
        pool: dict[str, tuple[float, int, int, int]] = {}
        covered_orders = 0

        for order in range(attempted, 0, -1):
            prefix = " ".join(tokens[-(order - 1):]) if order > 1 else ""
            matches = [
                (gram.split(" ")[-1], count)
                for gram, count in self.profile.ngrams[order].items()
                if (not prefix or gram.startswith(prefix + " "))
                and gram.split(" ")[-1] not in STOPWORDS
                and len(gram.split(" ")[-1]) > 1
            ]
            if not matches:
                continue
            covered_orders += 1
            total = sum(count for _, count in matches) or 1
            discount = 0.5 ** (attempted - order)
            for word, count in matches:
                domain_boost = 1.0 + self.profile.terms.get(word, 0.0)
                score = (count / total) * discount * domain_boost
                if word not in pool or score > pool[word][0]:
                    pool[word] = (score, count, total, order)
            if len(pool) >= k:
                break

        if not pool:
            return ContinuationResponse([], 0.0, len(tokens), self.profile.name)

        best = sorted(pool.items(), key=lambda item: (-item[1][0], item[0]))[:k]
        suggestions = []
        for word, (score, count, total, order) in best:
            raw_confidence = count / total
            continuation = self._promote(tokens, word, count, raw_confidence)
            suggestions.append(
                ContinuationResult(
                    word=word,
                    score=score,
                    confidence=raw_confidence,
                    source=f"ngram:{order}",
                    continuation=continuation,
                )
            )
        coverage = covered_orders / attempted if attempted else 0.0
        return ContinuationResponse(suggestions, coverage, len(tokens), self.profile.name)

    def _promote(self, tokens: list[str], word: str,
                 count: int, confidence: float) -> str | None:
        if count < MIN_PHRASE_COUNT or confidence < MIN_PHRASE_RATIO:
            return None
        seed = " ".join((tokens + [word])[-4:])
        for phrase, (phrase_count, word_count) in self.profile.phrases.items():
            if (2 <= word_count <= 5 and phrase_count >= MIN_PHRASE_COUNT
                    and phrase.startswith(seed + " ")):
                return phrase
        return None
