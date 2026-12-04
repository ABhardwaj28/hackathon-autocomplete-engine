"""Next-word prediction, domain profiles, and unified V1 engine controls.

Current-word completion stays in autocomplete.py. This module adds domain
profiles, formality heuristics, confidence-gated continuations, and control
validation — all stdlib-only and offline.
"""

from __future__ import annotations

import gzip
import threading
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Iterator, NamedTuple

from autocomplete import TrieIndex
from scripts.data_utils import STOPWORDS, tokenize

DEFAULT_DATA_DIR = Path("data/generated")
CONTEXT_TOKENS = 12
MAX_NGRAM_ORDER = 5
MIN_PHRASE_COUNT = 50
MIN_PHRASE_RATIO = 0.30
GLOBAL_FALLBACK_WEIGHT = 0.05

class Topic(StrEnum):
    GENERAL = "general"
    TECHNOLOGY = "technology"
    FOOD = "food"
    PHRASE = "phrase"


class Formality(StrEnum):
    FORMAL = "formal"
    INFORMAL = "informal"


class Scope(StrEnum):
    CURRENT_ONLY = "current-only"
    INCLUDE_NEXT = "include-next"


class Presentation(StrEnum):
    POPUP = "popup"
    GHOST = "ghost"


TOPICS = tuple(t.value for t in Topic)
FORMALITIES = tuple(f.value for f in Formality)
SCOPES = tuple(s.value for s in Scope)
PRESENTATIONS = tuple(p.value for p in Presentation)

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
    topic: Topic
    formality: Formality


@dataclass(frozen=True)
class _PhraseEntry:
    phrase: str
    count: int


@dataclass(frozen=True)
class _PhraseIndex:
    best_high_conf: dict[str, _PhraseEntry]
    top_by_prefix: dict[str, list[_PhraseEntry]]
    prefix_totals: dict[str, int]
    word_weights: dict[str, float]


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
    score: float | None = None
    confidence: float | None = None
    source: str | None = None


@dataclass
class AssistantResponse:
    suggestions: list[AssistantSuggestion]
    scope: Scope
    presentation: Presentation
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
    return (
        count >= MIN_PHRASE_COUNT
        and context_count > 0
        and (count / context_count) >= MIN_PHRASE_RATIO
    )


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


def load_phrase_index(path: Path) -> _PhraseIndex:
    """Index phrase prefixes for high-confidence promotion and phrase-profile lookup."""
    best_high_conf: dict[str, _PhraseEntry] = {}
    all_by_prefix: dict[str, list[_PhraseEntry]] = defaultdict(list)
    prefix_totals: dict[str, int] = defaultdict(int)
    word_counts: dict[str, int] = defaultdict(int)

    for phrase, count_s, word_count_s in _iter_gz_tsv(path):
        count = int(count_s)
        word_count = int(word_count_s)
        words = phrase.split(" ")
        entry = _PhraseEntry(phrase, count)
        for word in words:
            if word not in STOPWORDS and len(word) > 1:
                word_counts[word] += count
        for split in range(1, min(len(words), 5)):
            prefix = " ".join(words[:split])
            prefix_totals[prefix] += count
            all_by_prefix[prefix].append(entry)
            if 2 <= word_count <= 9 and count >= MIN_PHRASE_COUNT:
                prev = best_high_conf.get(prefix)
                if prev is None or (count, phrase) > (prev.count, prev.phrase):
                    best_high_conf[prefix] = entry

    top_by_prefix = {
        prefix: sorted(entries, key=lambda e: (-e.count, e.phrase))[:10]
        for prefix, entries in all_by_prefix.items()
    }
    max_word = max(word_counts.values(), default=1)
    word_weights = {word: count / max_word for word, count in word_counts.items()}
    return _PhraseIndex(best_high_conf, top_by_prefix, dict(prefix_totals), word_weights)


def validate_controls(
    topic: str | Topic,
    formality: str | Formality,
    scope: str | Scope = Scope.INCLUDE_NEXT,
    presentation: str | Presentation = Presentation.POPUP,
) -> tuple[ProfileKey, Scope, Presentation]:
    return (
        ProfileKey(Topic(topic), Formality(formality)),
        Scope(scope),
        Presentation(presentation),
    )


class DomainProfile:
    """One loaded (topic, formality) configuration."""

    def __init__(
        self,
        topic: str | Topic,
        formality: str | Formality,
        data_dir: Path = DEFAULT_DATA_DIR,
        *,
        ngrams: dict[int, dict[str, list[tuple[str, int]]]] | None = None,
        phrase_index: _PhraseIndex | None = None,
        terms: dict[str, float] | None = None,
    ) -> None:
        self.key, _, _ = validate_controls(topic, formality)
        self.topic = self.key.topic
        self.formality = self.key.formality
        self.ngrams = (
            ngrams
            if ngrams is not None
            else load_ngrams(data_dir / f"ngrams_{self.formality}.tsv.gz")
        )
        self._phrase_index = (
            phrase_index
            if phrase_index is not None
            else load_phrase_index(data_dir / "phrases.tsv.gz")
        )
        if terms is not None:
            self.terms = terms
        elif self.topic == Topic.PHRASE:
            self.terms = self._phrase_index.word_weights
        else:
            term_file = TOPIC_TERM_FILES.get(self.topic)
            self.terms = load_terms(data_dir / term_file) if term_file else {}
        self.style_terms = STYLE_LEXICON[self.formality]

    def matches_for(self, order: int, prefix: str) -> list[tuple[str, int]]:
        return self.ngrams[order].get(prefix, [])

    def word_boost(self, word: str) -> float:
        return 1.0 + self.terms.get(word, 0.0) + self.style_terms.get(word, 0.0)

    def phrase_for(self, seed: str, typed_prefix: str) -> tuple[_PhraseEntry, int] | None:
        entry = self._phrase_index.best_high_conf.get(seed)
        if entry is None:
            return None
        context_count = self._phrase_index.prefix_totals.get(typed_prefix, entry.count)
        return entry, context_count

    def phrase_bucket(self, typed_prefix: str) -> tuple[list[_PhraseEntry], int]:
        entries = self._phrase_index.top_by_prefix.get(typed_prefix, [])
        total = self._phrase_index.prefix_totals.get(typed_prefix, 1) or 1
        return entries, total


class ProfileRegistry:
    """Thread-safe registry sharing n-gram and phrase tables across profiles."""

    def __init__(self, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.data_dir = data_dir
        self._lock = threading.Lock()
        self._cache: dict[ProfileKey, DomainProfile] = {}
        self._ngrams_by_formality: dict[Formality, dict[int, dict[str, list[tuple[str, int]]]]] = {}
        self._phrase_index: _PhraseIndex | None = None
        self._terms_by_topic: dict[Topic, dict[str, float]] = {}

    def get(self, topic: str | Topic, formality: str | Formality) -> DomainProfile:
        key, _, _ = validate_controls(topic, formality)
        with self._lock:
            if key not in self._cache:
                if key.formality not in self._ngrams_by_formality:
                    self._ngrams_by_formality[key.formality] = load_ngrams(
                        self.data_dir / f"ngrams_{key.formality}.tsv.gz"
                    )
                if self._phrase_index is None:
                    self._phrase_index = load_phrase_index(self.data_dir / "phrases.tsv.gz")
                if key.topic not in self._terms_by_topic:
                    if key.topic == Topic.PHRASE:
                        self._terms_by_topic[key.topic] = self._phrase_index.word_weights
                    else:
                        term_file = TOPIC_TERM_FILES.get(key.topic)
                        self._terms_by_topic[key.topic] = (
                            load_terms(self.data_dir / term_file) if term_file else {}
                        )
                self._cache[key] = DomainProfile(
                    key.topic,
                    key.formality,
                    self.data_dir,
                    ngrams=self._ngrams_by_formality[key.formality],
                    phrase_index=self._phrase_index,
                    terms=self._terms_by_topic[key.topic],
                )
            return self._cache[key]


class NgramContinuation:
    """Suggest the next word, promoting to a 2-5 word continuation only on strong evidence."""

    def __init__(self, profile: DomainProfile) -> None:
        self.profile = profile

    def suggest(self, context: str, k: int = 5) -> ContinuationResponse:
        tokens = tokenize(context)[-CONTEXT_TOKENS:]
        if self.profile.topic == Topic.PHRASE:
            phrase_hits, phrase_cov = self._suggest_phrases(tokens, k)
            if len(phrase_hits) >= k:
                return ContinuationResponse(phrase_hits, phrase_cov, len(tokens), self.profile.key)
            ngram_res = self._suggest_ngrams(tokens, k)
            existing = {r.continuation or r.word for r in phrase_hits}
            merged = list(phrase_hits)
            for item in ngram_res.suggestions:
                label = item.continuation or item.word
                if label not in existing:
                    merged.append(item)
                    existing.add(label)
                if len(merged) >= k:
                    break
            return ContinuationResponse(
                merged,
                max(phrase_cov, ngram_res.coverage),
                len(tokens),
                self.profile.key,
            )
        return self._suggest_ngrams(tokens, k)

    def _context_evidence(
        self, context: str, prefix: str
    ) -> tuple[dict[str, dict[int, float]], dict[int, float]]:
        """Collect P(word | context-prefix) for every order that has a matching bucket."""
        tokens = tokenize(context)[-CONTEXT_TOKENS:]
        attempted = min(MAX_NGRAM_ORDER, len(tokens) + 1)
        evidence: dict[str, dict[int, float]] = defaultdict(dict)
        weights: dict[int, float] = {}
        for order in range(attempted, 1, -1):
            context_prefix = " ".join(tokens[-(order - 1):]) if order > 1 else ""
            matches = self.profile.matches_for(order, context_prefix)
            if not matches:
                continue
            total = sum(count for _, count in matches) or 1
            weights[order] = 0.5 ** (attempted - order)
            for word, count in matches:
                if word.startswith(prefix):
                    evidence[word][order] = count / total
        return evidence, weights

    def prefix_candidates(self, context: str, prefix: str, limit: int = 20) -> list[str]:
        """Words strongly supported by the context, even if globally unpopular."""
        evidence, weights = self._context_evidence(context, prefix)
        weight_total = sum(weights.values()) or 1.0
        scored = [
            (
                sum(probability * weights[order] for order, probability in parts.items())
                / weight_total,
                word,
            )
            for word, parts in evidence.items()
        ]
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [word for _, word in scored[:limit]]

    def rank_prefix(
        self,
        context: str,
        prefix: str,
        candidates: list[tuple[str, float]],
        k: int = 5,
    ) -> list[ContinuationResult]:
        """Rank current-word candidates by P(word | context), backing off across orders."""
        evidence, weights = self._context_evidence(context, prefix)
        weight_total = sum(weights.values()) or 1.0
        max_global = max((score for _, score in candidates), default=0.0) or 1.0

        context_scores: dict[str, float] = {}
        best_orders: dict[str, int] = {}
        for word, parts in evidence.items():
            context_scores[word] = (
                sum(probability * weights[order] for order, probability in parts.items())
                / weight_total
            )
            best_orders[word] = max(parts, key=lambda order: parts[order] * weights[order])
        max_context = max(context_scores.values(), default=0.0) or 1.0

        ranked = []
        for word, global_score in candidates:
            context_score = context_scores.get(word, 0.0)
            if word in context_scores:
                source = f"context:ngram:{best_orders[word]}"
                context_part = (context_score / max_context) * (1 - GLOBAL_FALLBACK_WEIGHT)
            else:
                source = "trie"
                context_part = 0.0
            global_part = (
                (global_score / max_global)
                * GLOBAL_FALLBACK_WEIGHT
                * self.profile.word_boost(word)
            )
            ranked.append(ContinuationResult(
                word=word,
                score=context_part + global_part,
                confidence=context_score,
                source=source,
            ))
        ranked.sort(key=lambda item: (-item.score, item.word))
        return ranked[:k]

    def _suggest_phrases(self, tokens: list[str], k: int) -> tuple[list[ContinuationResult], float]:
        if not tokens:
            return [], 0.0
        max_span = min(4, len(tokens))
        seen: dict[str, ContinuationResult] = {}
        highest_span = 0
        for span in range(max_span, 0, -1):
            typed_prefix = " ".join(tokens[-span:])
            entries, total = self.profile.phrase_bucket(typed_prefix)
            if not entries:
                continue
            highest_span = max(highest_span, span)
            discount = 0.5 ** (max_span - span)
            for entry in entries:
                remaining = entry.phrase.split(" ")[span:]
                if not (1 <= len(remaining) <= 5):
                    continue
                text = " ".join(remaining)
                confidence = entry.count / total
                score = confidence * discount
                prev = seen.get(text)
                if prev is None or score > prev.score:
                    seen[text] = ContinuationResult(
                        word=remaining[0],
                        score=score,
                        confidence=confidence,
                        source="phrase",
                        continuation=text if len(remaining) >= 2 else None,
                    )
        ranked = sorted(seen.values(), key=lambda r: (-r.score, r.continuation or r.word))[:k]
        return ranked, highest_span / max_span

    def _suggest_ngrams(self, tokens: list[str], k: int) -> ContinuationResponse:
        attempted = min(MAX_NGRAM_ORDER, len(tokens) + 1)
        candidates: dict[str, _Candidate] = {}
        highest_matched_order = 0

        for order in range(attempted, 0, -1):
            if order == 1 and len(candidates) >= k:
                break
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
        max_span = min(4, len(tokens))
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
        return self._extend_from_ngrams(tokens, candidate.word)

    def _extend_from_ngrams(self, tokens: list[str], first_word: str) -> str | None:
        extension = [first_word]
        tail = [*tokens, first_word]
        while len(extension) < 5:
            next_word = None
            for order in range(min(MAX_NGRAM_ORDER, len(tail) + 1), 1, -1):
                matches = self.profile.matches_for(order, " ".join(tail[-(order - 1):]))
                if not matches:
                    continue
                total = sum(count for _, count in matches) or 1
                word, count = max(matches, key=lambda item: (item[1], item[0]))
                if _meets_threshold(count, total):
                    next_word = word
                    break
            if next_word is None:
                break
            extension.append(next_word)
            tail.append(next_word)
        return " ".join(extension) if len(extension) >= 2 else None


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
        prefix: str = "",
        context: str = "",
        topic: str | Topic = Topic.GENERAL,
        formality: str | Formality = Formality.FORMAL,
        scope: str | Scope = Scope.INCLUDE_NEXT,
        presentation: str | Presentation = Presentation.POPUP,
        k: int = 5,
        debug: bool = False,
    ) -> AssistantResponse:
        key, valid_scope, valid_presentation = validate_controls(
            topic, formality, scope, presentation
        )
        if prefix:
            word_res = self.trie.suggest(prefix, k)
            items = [
                AssistantSuggestion(
                    text=word,
                    score=score if debug else None,
                    source="trie" if debug else None,
                )
                for word, score in word_res.suggestions
            ]
            if context.strip() and valid_scope == Scope.INCLUDE_NEXT:
                profile = self.registry.get(key.topic, key.formality)
                continuation = NgramContinuation(profile)
                scored: list[tuple[str, float]] = list(word_res.suggestions)
                seen = {word for word, _ in scored}
                for word in continuation.prefix_candidates(context, prefix, limit=k * 4):
                    if word in seen:
                        continue
                    hit = self.trie.suggest(word, 1).suggestions
                    scored.append((word, hit[0][1] if hit else 0.0))
                    seen.add(word)
                ranked = continuation.rank_prefix(context, prefix, scored, k)
                items = [
                    AssistantSuggestion(
                        text=result.word,
                        score=result.score if debug else None,
                        confidence=(
                            result.confidence
                            if debug and result.source.startswith("context:")
                            else None
                        ),
                        source=result.source if debug else None,
                    )
                    for result in ranked
                ]
            return AssistantResponse(
                suggestions=items,
                scope=valid_scope,
                presentation=valid_presentation,
                profile=key,
                items_examined=word_res.items_examined if debug else None,
                total_words=word_res.total_words if debug else None,
                work_saved_pct=word_res.work_saved_pct if debug else None,
            )

        if valid_scope == Scope.CURRENT_ONLY:
            return AssistantResponse([], valid_scope, valid_presentation, key)

        profile = self.registry.get(key.topic, key.formality)
        cont_res = NgramContinuation(profile).suggest(context, k)
        items = [
            AssistantSuggestion(
                text=item.continuation or item.word,
                score=item.score if debug else None,
                confidence=item.confidence if debug else None,
                source=item.source if debug else None,
            )
            for item in cont_res.suggestions
        ]
        return AssistantResponse(
            suggestions=items,
            scope=valid_scope,
            presentation=valid_presentation,
            profile=key,
            coverage=cont_res.coverage if debug else None,
        )
