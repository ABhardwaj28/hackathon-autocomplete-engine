"""Tests for next-word continuation and confidence-gated phrases."""

from __future__ import annotations

import gzip
import tempfile
import unittest
from pathlib import Path

from continuation import NgramContinuation, ProfileRegistry


def write_gz(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            for line in lines:
                gz.write((line + "\n").encode("utf-8"))


class ContinuationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_profile(self, ngrams: list[str], phrases: list[str],
                     topic: str = "general", formality: str = "formal"):
        for name in ("formal", "informal"):
            write_gz(self.data / f"ngrams_{name}.tsv.gz", ngrams)
        write_gz(self.data / "phrases.tsv.gz", phrases)
        write_gz(self.data / "technology_terms.tsv.gz", ["api\t1.0\tmdn"])
        write_gz(self.data / "food_terms.tsv.gz", ["pizza\t1.0\twikipedia"])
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
