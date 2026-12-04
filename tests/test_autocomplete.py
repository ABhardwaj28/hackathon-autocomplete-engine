"""Unit tests for the trie autocomplete engine (stdlib unittest only)."""

from __future__ import annotations

import unittest
from pathlib import Path

import autocomplete
from autocomplete import (
    CompactPrefixIndex,
    TrieIndex,
    brute_force,
    load_dataset,
)


class AutocompleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.records = load_dataset(Path("data/words_popularity.tsv"))
        cls.index = TrieIndex(cls.records, k=5)

    def assert_matches_brute_force(self, prefix: str, k: int = 5) -> None:
        actual = self.index.suggest(prefix, k).suggestions
        expected = brute_force(self.records, prefix, k)
        self.assertEqual(actual, expected, f"mismatch for prefix {prefix!r}")

    def test_empty_prefix(self) -> None:
        # Empty prefix should return the globally most popular words.
        self.assert_matches_brute_force("")
        result = self.index.suggest("")
        self.assertEqual(len(result.suggestions), 5)
        self.assertGreater(result.work_saved_pct, 99.9)

    def test_no_match(self) -> None:
        result = self.index.suggest("zzzznotaword")
        self.assertEqual(result.suggestions, [])
        self.assertGreaterEqual(result.items_examined, 1)
        self.assertEqual(
            result.work_saved_pct,
            100.0 * (1.0 - result.items_examined / self.index.total_words),
        )

    def test_short_prefix(self) -> None:
        self.assert_matches_brute_force("a")

    def test_long_prefix(self) -> None:
        # A full word is also a prefix; it must rank first.
        prefix = "appropriateness"
        self.assert_matches_brute_force(prefix)
        result = self.index.suggest(prefix)
        self.assertEqual(result.suggestions[0][0], prefix)

    def test_k_larger_than_cache_is_clamped(self) -> None:
        # The index is built with a top-5 cache; requesting more is clamped.
        requested = 100
        effective = min(requested, self.index.k)
        result = self.index.suggest("had", k=requested)
        self.assertEqual(len(result.suggestions), effective)
        self.assertEqual(result.suggestions,
                         brute_force(self.records, "had", effective))

    def test_ties_are_resolved_consistently(self) -> None:
        # Two words with the same prefix AND the same score: a real tie.
        records = [("apple", 1.0), ("apricot", 1.0), ("banana", 1.0)]
        index = TrieIndex(records, k=2)
        actual = index.suggest("a", 2).suggestions
        expected = brute_force(records, "a", 2)
        self.assertEqual(len(expected), 2)
        self.assertEqual(actual, expected)
        self.assertEqual([word for word, _ in actual], ["apricot", "apple"])

    def test_bundled_dataset_is_immutable(self) -> None:
        # The old MD5 generator no longer exists; the bundled file is authoritative.
        self.assertFalse(hasattr(autocomplete, "generate_dataset"))
        self.assertTrue(Path("data/words_popularity.tsv").exists())

    def test_deterministic_index_rebuild(self) -> None:
        second = TrieIndex(self.records, k=5)
        for prefix in ("", "app", "he", "had"):
            self.assertEqual(self.index.suggest(prefix).suggestions,
                             second.suggest(prefix).suggestions)

    def test_compact_index_matches_brute_force(self) -> None:
        compact = CompactPrefixIndex(self.records, k=5)
        for prefix in ("", "a", "he", "app", "had", "appropriateness", "zzzznotaword"):
            self.assertEqual(
                compact.suggest(prefix).suggestions,
                brute_force(self.records, prefix, 5),
                f"compact mismatch for {prefix!r}",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
