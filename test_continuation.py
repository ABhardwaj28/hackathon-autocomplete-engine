"""Tests for next-word continuation and confidence-gated phrases."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from continuation import NgramContinuation, ProfileRegistry
from scripts.data_utils import write_gz_tsv


class ContinuationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_profile(self, ngrams: list[str], phrases: list[str],
                     topic: str = "general", formality: str = "formal",
                     informal_ngrams: list[str] | None = None):
        write_gz_tsv(self.data / "ngrams_formal.tsv.gz", ngrams)
        write_gz_tsv(
            self.data / "ngrams_informal.tsv.gz",
            informal_ngrams if informal_ngrams is not None else ngrams,
        )
        write_gz_tsv(self.data / "phrases.tsv.gz", phrases)
        write_gz_tsv(self.data / "technology_terms.tsv.gz", ["api\t1.0\tmdn"])
        write_gz_tsv(self.data / "food_terms.tsv.gz", ["pizza\t1.0\twikipedia"])
        return ProfileRegistry(self.data).get(topic, formality)

    def test_one_word_default(self) -> None:
        profile = self.make_profile(
            ["1\tcat\t100", "2\tthe cat\t100"], ["the dog runs\t100\t3"]
        )
        result = NgramContinuation(profile).suggest("the", k=1)
        self.assertEqual(result.suggestions[0].word, "cat")
        self.assertIsNone(result.suggestions[0].continuation)

    def test_high_confidence_promotes_to_phrase(self) -> None:
        profile = self.make_profile(
            ["1\tcat\t100", "2\tthe cat\t100"], ["the cat sat\t100\t3"]
        )
        result = NgramContinuation(profile).suggest("the")
        self.assertEqual(result.suggestions[0].continuation, "the cat sat")

    def test_long_context_promotes_suffix_phrase(self) -> None:
        profile = self.make_profile(
            ["5\ti want new running shoes\t80"], ["running shoes for men\t80\t4"]
        )
        result = NgramContinuation(profile).suggest("i want new running")
        self.assertEqual(result.suggestions[0].word, "shoes")
        self.assertEqual(result.suggestions[0].continuation, "running shoes for men")

    def test_low_count_does_not_promote(self) -> None:
        profile = self.make_profile(
            ["1\tcat\t10", "2\tthe cat\t10"], ["the cat sat\t100\t3"]
        )
        result = NgramContinuation(profile).suggest("the")
        self.assertIsNone(result.suggestions[0].continuation)

    def test_low_ratio_does_not_promote(self) -> None:
        ngrams = ["2\tthe cat\t100"]
        ngrams += [f"2\tthe other{i}\t100" for i in range(9)]
        profile = self.make_profile(ngrams, ["the cat sat\t100\t3"])
        result = NgramContinuation(profile).suggest("the")
        self.assertLess(result.suggestions[0].confidence, 0.30)
        self.assertIsNone(result.suggestions[0].continuation)

    def test_low_phrase_ratio_does_not_promote(self) -> None:
        profile = self.make_profile(
            ["2\tthe cat\t300", "2\tthe dog\t100"], ["the cat sat\t60\t3"]
        )
        result = NgramContinuation(profile).suggest("the", k=1)
        self.assertGreaterEqual(result.suggestions[0].confidence, 0.30)
        self.assertIsNone(result.suggestions[0].continuation)

    def test_context_window_is_capped(self) -> None:
        profile = self.make_profile(["1\tcat\t100"], [])
        context = " ".join(f"w{i}" for i in range(15))
        result = NgramContinuation(profile).suggest(context)
        self.assertEqual(result.context_length, 12)

    def test_topic_terms_boost_candidates(self) -> None:
        profile = self.make_profile(
            ["2\tthe go\t20", "2\tthe api\t12"], [], topic="technology"
        )
        result = NgramContinuation(profile).suggest("the", k=2)
        self.assertEqual(result.suggestions[0].word, "api")

    def test_coverage_confidence_and_formality(self) -> None:
        self.make_profile(
            ["2\tdear friend\t60", "2\tdear colleague\t40"],
            [],
            informal_ngrams=["2\tdear buddy\t80", "2\tdear pal\t20"],
        )
        registry = ProfileRegistry(self.data)
        formal = NgramContinuation(registry.get("general", "formal")).suggest("dear")
        informal = NgramContinuation(registry.get("general", "informal")).suggest("dear")
        self.assertEqual(formal.profile, "general:formal")
        self.assertAlmostEqual(formal.coverage, 0.5)
        self.assertAlmostEqual(formal.suggestions[0].confidence, 0.6)
        self.assertEqual(formal.suggestions[0].source, "ngram:2")
        self.assertEqual(informal.suggestions[0].word, "buddy")

    def test_profile_validation_and_topic_terms(self) -> None:
        self.make_profile(["1\tcat\t100"], [])
        registry = ProfileRegistry(self.data)
        with self.assertRaises(ValueError):
            registry.get("unknown", "formal")
        with self.assertRaises(ValueError):
            registry.get("general", "unknown")
        tech = registry.get("technology", "formal")
        self.assertIn("api", tech.terms)


if __name__ == "__main__":
    unittest.main(verbosity=2)
