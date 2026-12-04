"""Tests for next-word continuation, domain profiles, and engine controls."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autocomplete import TrieIndex
from continuation import (
    DomainProfile,
    NgramContinuation,
    ProfileKey,
    ProfileRegistry,
    WritingAssistant,
)
from scripts.data_utils import write_gz_tsv


class ContinuationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_profile(self, ngrams: list[str], phrases: list[str],
                     topic: str = "general", formality: str = "formal",
                     informal_ngrams: list[str] | None = None) -> DomainProfile:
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
        self.assertEqual(result.suggestions[0].continuation, "cat sat")

    def test_long_context_promotes_suffix_phrase(self) -> None:
        profile = self.make_profile(
            ["5\ti want new running shoes\t80"], ["running shoes for men\t80\t4"]
        )
        result = NgramContinuation(profile).suggest("i want new running")
        self.assertEqual(result.suggestions[0].word, "shoes")
        self.assertEqual(result.suggestions[0].continuation, "shoes for men")

    def test_single_new_word_does_not_promote(self) -> None:
        profile = self.make_profile(
            ["2\tthe cat\t100"], ["the cat\t100\t2"]
        )
        result = NgramContinuation(profile).suggest("the")
        self.assertIsNone(result.suggestions[0].continuation)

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

    def test_cross_corpus_phrase_ambiguity_blocks_promotion(self) -> None:
        profile = self.make_profile(
            ["2\trunning shoes\t100"],
            [
                "running shoes for men\t60\t4",
                "running shoes for women\t60\t4",
                "running shoes for kids\t60\t4",
                "running shoes for beginners\t60\t4",
            ],
        )
        result = NgramContinuation(profile).suggest("running", k=1)
        self.assertIsNone(result.suggestions[0].continuation)

    def test_context_window_is_capped(self) -> None:
        profile = self.make_profile(["1\tcat\t100"], [])
        context = " ".join(f"w{i}" for i in range(15))
        result = NgramContinuation(profile).suggest(context)
        self.assertEqual(result.context_length, 12)

    def test_topic_terms_and_style_lexicon_boost_candidates(self) -> None:
        profile = self.make_profile(
            ["2\tthe go\t20", "2\tthe api\t12"], [], topic="technology"
        )
        result = NgramContinuation(profile).suggest("the", k=2)
        self.assertEqual(result.suggestions[0].word, "api")

        formal_profile = self.make_profile(
            ["2\tit go\t15", "2\tit therefore\t12"], [], formality="formal"
        )
        formal_res = NgramContinuation(formal_profile).suggest("it", k=2)
        self.assertEqual(formal_res.suggestions[0].word, "therefore")

    def test_coverage_confidence_and_formality(self) -> None:
        self.make_profile(
            ["2\tdear friend\t60", "2\tdear colleague\t40"],
            [],
            informal_ngrams=["2\tdear buddy\t80", "2\tdear pal\t20"],
        )
        registry = ProfileRegistry(self.data)
        formal = NgramContinuation(registry.get("general", "formal")).suggest("dear")
        informal = NgramContinuation(registry.get("general", "informal")).suggest("dear")
        self.assertEqual(formal.profile, ProfileKey("general", "formal"))
        self.assertAlmostEqual(formal.coverage, 1.0)
        self.assertAlmostEqual(formal.suggestions[0].confidence, 0.6)
        self.assertEqual(formal.suggestions[0].source, "ngram:2")
        self.assertEqual(informal.suggestions[0].word, "buddy")

    def test_direct_domain_profile_and_validation(self) -> None:
        self.make_profile(["1\tcat\t100"], [])
        direct = DomainProfile("technology", "formal", self.data)
        self.assertIn("api", direct.terms)
        with self.assertRaises(ValueError):
            DomainProfile("unknown", "formal", self.data)
        with self.assertRaises(ValueError):
            DomainProfile("general", "unknown", self.data)

    def test_phrase_topic_profile_returns_phrase_continuations(self) -> None:
        profile = self.make_profile(
            ["2\trunning shoes\t10"],
            [
                "running shoes for men\t25\t4",
                "running shoes nike\t15\t3",
            ],
            topic="phrase",
        )
        result = NgramContinuation(profile).suggest("running", k=2)
        self.assertEqual(result.suggestions[0].continuation, "shoes for men")
        self.assertEqual(result.suggestions[0].source, "phrase")
        self.assertAlmostEqual(result.suggestions[0].confidence, 25 / 40)
        self.assertEqual(result.suggestions[1].continuation, "shoes nike")

    def test_ngram_chain_promotes_up_to_five_words(self) -> None:
        profile = self.make_profile(
            [
                "2\tlet w1\t100",
                "3\tlet w1 w2\t100",
                "4\tlet w1 w2 w3\t100",
                "5\tlet w1 w2 w3 w4\t100",
                "5\tw1 w2 w3 w4 w5\t100",
            ],
            [],
        )
        result = NgramContinuation(profile).suggest("let")
        self.assertEqual(result.suggestions[0].continuation, "w1 w2 w3 w4 w5")

    def test_prefix_ranking_uses_context(self) -> None:
        self.make_profile(
            ["1\tart\t100", "1\tapple\t10", "2\tthe art\t100", "2\tthe apple\t10"],
            [],
        )
        trie = TrieIndex([("apple", 0.9), ("art", 0.1)], k=5)
        assistant = WritingAssistant(trie, ProfileRegistry(self.data))

        plain = assistant.suggest(prefix="a", debug=True)
        self.assertEqual([s.text for s in plain.suggestions], ["apple", "art"])
        self.assertEqual(plain.suggestions[0].source, "trie")

        contextual = assistant.suggest(prefix="a", context="the", debug=True)
        self.assertEqual([s.text for s in contextual.suggestions], ["art", "apple"])
        self.assertEqual(contextual.suggestions[0].source, "context:ngram:2")
        self.assertAlmostEqual(contextual.suggestions[0].confidence, 100 / 110)

        current_only = assistant.suggest(
            prefix="a", context="the", scope="current-only", debug=True
        )
        self.assertEqual(current_only.suggestions[0].text, "apple")

        self.make_profile(["1\tart\t100", "1\tapple\t10"], [])
        unigram_only = WritingAssistant(trie, ProfileRegistry(self.data))
        fallback = unigram_only.suggest(prefix="a", context="the", debug=True)
        self.assertEqual([s.text for s in fallback.suggestions], ["apple", "art"])
        self.assertEqual(fallback.suggestions[0].source, "trie")

    def test_context_candidates_are_not_limited_to_global_top_k(self) -> None:
        self.make_profile(["2\tthe apt\t100", "1\tapt\t1", "1\tapple\t10"], [])
        trie = TrieIndex([("apple", 0.9), ("apply", 0.8), ("apt", 0.1)], k=2)
        assistant = WritingAssistant(trie, ProfileRegistry(self.data))

        plain = assistant.suggest(prefix="ap", debug=True)
        self.assertEqual([s.text for s in plain.suggestions], ["apple", "apply"])

        contextual = assistant.suggest(prefix="ap", context="the", debug=True)
        self.assertEqual(contextual.suggestions[0].text, "apt")
        self.assertEqual(contextual.suggestions[0].source, "context:ngram:2")

    def test_writing_assistant_controls(self) -> None:
        self.make_profile(["2\tthe cat\t100"], ["the cat sat\t100\t3"])
        trie = TrieIndex([("apple", 0.9), ("apply", 0.5)], k=5)
        assistant = WritingAssistant(trie, ProfileRegistry(self.data))

        cur = assistant.suggest(prefix="ap", scope="current-only", presentation="ghost")
        self.assertEqual([s.text for s in cur.suggestions], ["apple", "apply"])
        self.assertIsNone(cur.suggestions[0].source)
        self.assertIsNone(cur.work_saved_pct)

        cur_dbg = assistant.suggest(prefix="ap", scope="current-only", debug=True)
        self.assertEqual(cur_dbg.suggestions[0].source, "trie")
        self.assertIsNotNone(cur_dbg.work_saved_pct)

        empty_cur = assistant.suggest(prefix="", context="the", scope="current-only")
        self.assertEqual(empty_cur.suggestions, [])

        nxt = assistant.suggest(
            prefix="", context="the", scope="include-next", presentation="popup", debug=True
        )
        self.assertEqual(nxt.suggestions[0].text, "cat sat")
        self.assertEqual(nxt.suggestions[0].source, "ngram:2")
        self.assertAlmostEqual(nxt.coverage, 1.0)

        with self.assertRaises(ValueError):
            assistant.suggest(prefix="ap", scope="bad")
        with self.assertRaises(ValueError):
            assistant.suggest(prefix="ap", presentation="bad")


if __name__ == "__main__":
    unittest.main(verbosity=2)
