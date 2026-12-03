"""Next-word prediction, domain profiles, and unified V1 engine controls.

Current-word completion stays in autocomplete.py. This module adds domain
profiles, formality heuristics, confidence-gated continuations, and control
validation — all stdlib-only and offline.
"""

from __future__ import annotations

import gzip
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, NamedTuple

from autocomplete import TrieIndex
from scripts.data_utils import STOPWORDS, tokenize

DEFAULT_DATA_DIR = Path("data/generated")
CONTEXT_TOKENS = 12
MAX_NGRAM_ORDER = 5
MIN_PHRASE_COUNT = 50
MIN_PHRASE_RATIO = 0.30

TOPICS = ("general", "technology", "food")
FORMALITIES = ("formal", "informal")
SCOPES = ("current-only", "include-next")
PRESENTATIONS = ("popup", "ghost")

TOPIC_TERM_FILES = {
    "technology": "technology_terms.tsv.gz",
    "food": "food_terms.tsv.gz",
}

# Small V1 formality lexicon layered on top of separate formal/informal corpora.
STYLE_LEXICON: dict[str, dict[str, float]] = {
    "formal": {
        "accordingly": 0.4, "analysis": 0.3, "approximately": 0.4,
        "consequently": 0.4, "considerable": 0.3, "demonstrate": 0.4,
        "establish": 0.3, "evaluate": 0.3, "furthermore": 0.5,
        "however": 0.4, "indicate": 0.4, "moreover": 0.5,
        "nevertheless": 0.4, "obtain": 0.3, "regarding": 0.4,
        "respectively": 0.4, "significant": 0.3, "subsequently": 0.4,
        "therefore": 0.5, "whereas": 0.4,
    },
    "informal": {
        "actually": 0.3, "anyway": 0.4, "awesome": 0.4, "basically": 0.3,
        "buddy": 0.4, "cool": 0.4, "definitely": 0.3, "gonna": 0.5,
        "guess": 0.3, "guys": 0.4, "hey": 0.4, "kinda": 0.5,
        "maybe": 0.3, "nice": 0.3, "okay": 0.4, "pretty": 0.3,
        "really": 0.3, "stuff": 0.4, "totally": 0.4, "wanna": 0.5,
        "yeah": 0.5,
    },
}


class ProfileKey(NamedTuple):
    topic: str
    formality: str

    @property
    def label(self) -> str:
        return f"{self.topic}:{self.formality}"


@dataclass(frozen=True)
class _PhraseEntry:
    phrase: str
    count: int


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
    profile: ProfileKey


@dataclass
class _Candidate:
    word: str
    score: float
    count: int
    total: int
    order: int


@dataclass
class AssistantSuggestion:
    text: str
    score: float
    confidence: float | None
    source: str


@dataclass
class AssistantResponse:
    suggestions: list[AssistantSuggestion]
    scope: str
    presentation: str
    profile: ProfileKey
    coverage: float | None = None
    items_examined: int | None = None
    total_words: int | None = None
    work_saved_pct: float | None = None


def _iter_gz_tsv(path: Path) -> Iterator[list[str]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield line.rstrip("\n").split("\t")


def _meets_threshold(count: int, context_count: int) -> bool:
    return count >= MIN_PHRASE_COUNT and context_count > 0 and (count / context_count) >= MIN_PHRASE_RATIO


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
        indexed[order][prefix].append((word, int(count_s)))
    return {order: dict(buckets) for order, buckets in indexed.items()}


def load_terms(path: Path) -> dict[str, float]:
    return {term: float(score) for term, score, _source in _iter_gz_tsv(path)}


def load_phrase_index(
    path: Path,
) -> tuple[dict[str, _PhraseEntry], dict[str, int]]:
    """Index phrase prefixes to their best eligible continuation and prefix total."""
    best_by_prefix: dict[str, _PhraseEntry] = {}
    prefix_totals: dict[str, int] = defaultdict(int)
    for keyword, count_s, word_count_s in _iter_gz_tsv(path):
        count = int(count_s)
        word_count = int(word_count_s)
        words = keyword.split(" ")
        for split in range(1, min(len(words), 5)):
            prefix = " ".join(words[:split])
            prefix_totals[prefix] += count
            if 2 <= word_count <= 5 and count >= MIN_PHRASE_COUNT:
                prev = best_by_prefix.get(prefix)
                if prev is None or (count, keyword) > (prev.count, prev.phrase):
                    best_by_prefix[prefix] = _PhraseEntry(keyword, count)
    return best_by_prefix, dict(prefix_totals)


def validate_controls(
    topic: str,
    formality: str,
    scope: str = "include-next",
    presentation: str = "popup",
) -> ProfileKey:
    if topic not in TOPICS:
        raise ValueError(f"unknown topic: {topic}")
    if formality not in FORMALITIES:
        raise ValueError(f"unknown formality: {formality}")
    if scope not in SCOPES:
        raise ValueError(f"unknown scope: {scope}")
    if presentation not in PRESENTATIONS:
        raise ValueError(f"unknown presentation: {presentation}")
    return ProfileKey(topic, formality)


class DomainProfile:
    """One loaded (topic, formality) configuration."""

    def __init__(self, topic: str, formality: str, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.key = validate_controls(topic, formality)
        self.topic = topic
        self.formality = formality
        self.ngrams = load_ngrams(data_dir / f"ngrams_{formality}.tsv.gz")
        self._phrase_by_prefix, self._phrase_prefix_totals = load_phrase_index(
            data_dir / "phrases.tsv.gz"
        )
        term_file = TOPIC_TERM_FILES.get(topic)
        self.terms = load_terms(data_dir / term_file) if term_file else {}
        self.style_terms = STYLE_LEXICON[formality]

    @property
    def name(self) -> str:
        return self.key.label

    def matches_for(self, order: int, prefix: str) -> list[tuple[str, int]]:
        return self.ngrams[order].get(prefix, [])

    def word_boost(self, word: str) -> float:
        return 1.0 + self.terms.get(word, 0.0) + self.style_terms.get(word, 0.0)

    def phrase_for(self, seed: str, typed_prefix: str) -> tuple[_PhraseEntry, int] | None:
        entry = self._phrase_by_prefix.get(seed)
        if entry is None:
            return None
        context_count = self._phrase_prefix_totals.get(typed_prefix, entry.count)
        return entry, context_count


class ProfileRegistry:
    """Loads each profile once and reuses it."""

    def __init__(self, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.data_dir = data_dir
        self._cache: dict[ProfileKey, DomainProfile] = {}

    def get(self, topic: str, formality: str) -> DomainProfile:
        key = validate_controls(topic, formality)
        if key not in self._cache:
            self._cache[key] = DomainProfile(topic, formality, self.data_dir)
        return self._cache[key]


class NgramContinuation:
    """Suggest the next word, promoting to a 2-5 word continuation only on strong evidence."""

    def __init__(self, profile: DomainProfile) -> None:
        self.profile = profile

    def suggest(self, context: str, k: int = 5) -> ContinuationResponse:
        tokens = tokenize(context)[-CONTEXT_TOKENS:]
        attempted = min(MAX_NGRAM_ORDER, len(tokens) + 1)
        candidates: dict[str, _Candidate] = {}
        highest_matched_order = 0

        for order in range(attempted, 0, -1):
            prefix = " ".join(tokens[-(order - 1):]) if order > 1 else ""
            matches = self.profile.matches_for(order, prefix)
            if not matches:
                continue
            highest_matched_order = max(highest_matched_order, order)
            total = sum(count for _, count in matches) or 1
            discount = 0.5 ** (attempted - order)
            for word, count in matches:
                if order == 1 and (word in STOPWORDS or len(word) <= 1):
                    continue
                score = (count / total) * discount * self.profile.word_boost(word)
                prev = candidates.get(word)
                if prev is None or score > prev.score:
                    candidates[word] = _Candidate(word, score, count, total, order)
            if len(candidates) >= k:
                break

        if not candidates:
            return ContinuationResponse([], 0.0, len(tokens), self.profile.key)

        best = sorted(candidates.values(), key=lambda c: (-c.score, c.word))[:k]
        suggestions = [
            ContinuationResult(
                word=c.word,
                score=c.score,
                confidence=c.count / c.total,
                source=f"ngram:{c.order}",
                continuation=self._promote(tokens, c),
            )
            for c in best
        ]
        coverage = highest_matched_order / attempted if attempted else 0.0
        return ContinuationResponse(suggestions, coverage, len(tokens), self.profile.key)

    def _promote(self, tokens: list[str], candidate: _Candidate) -> str | None:
        if not _meets_threshold(candidate.count, candidate.total):
            return None
        max_span = min(3, len(tokens))
        for span in range(max_span, 0, -1):
            typed_prefix = " ".join(tokens[-span:])
            seed = f"{typed_prefix} {candidate.word}"
            hit = self.profile.phrase_for(seed, typed_prefix)
            if hit is None:
                continue
            entry, phrase_context_count = hit
            remaining = entry.phrase.split(" ")[span:]
            if 2 <= len(remaining) <= 5 and _meets_threshold(
                entry.count, max(candidate.total, phrase_context_count)
            ):
                return " ".join(remaining)
        return None


class WritingAssistant:
    """Coordinates current-word completion and next-word continuation controls."""

    def __init__(
        self,
        trie: TrieIndex,
        registry: ProfileRegistry | None = None,
    ) -> None:
        self.trie = trie
        self.registry = registry or ProfileRegistry()

    def suggest(
        self,
        q: str = "",
        context: str = "",
        topic: str = "general",
        formality: str = "formal",
        scope: str = "include-next",
        presentation: str = "popup",
        k: int = 5,
    ) -> AssistantResponse:
        key = validate_controls(topic, formality, scope, presentation)
        if q:
            word_res = self.trie.suggest(q, k)
            items = [
                AssistantSuggestion(word, score, None, "trie")
                for word, score in word_res.suggestions
            ]
            return AssistantResponse(
                suggestions=items,
                scope=scope,
                presentation=presentation,
                profile=key,
                items_examined=word_res.items_examined,
                total_words=word_res.total_words,
                work_saved_pct=word_res.work_saved_pct,
            )

        if scope == "current-only":
            return AssistantResponse([], scope, presentation, key)

        profile = self.registry.get(topic, formality)
        cont_res = NgramContinuation(profile).suggest(context, k)
        items = [
            AssistantSuggestion(
                text=item.continuation or item.word,
                score=item.score,
                confidence=item.confidence,
                source=item.source,
            )
            for item in cont_res.suggestions
        ]
        return AssistantResponse(
            suggestions=items,
            scope=scope,
            presentation=presentation,
            profile=key,
            coverage=cont_res.coverage,
        )
