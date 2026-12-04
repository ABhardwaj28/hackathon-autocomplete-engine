"""Tests for the opt-in Smart Mode completion contract."""

from __future__ import annotations

import unittest

from smart import (
    SmartAssistant,
    SmartRequest,
    SmartSuggestion,
    build_prompt,
    merge_suggestions,
    validate_output,
)


class SmartContractTests(unittest.TestCase):
    def test_prompt_uses_recent_context_and_prefix(self) -> None:
        words = [
            "alpha", "bravo", "charlie", "delta", "echo", "foxtrot",
            "golf", "hotel", "india", "juliet", "kilometer", "lima",
            "mike", "november", "oscar", "papa", "quebec", "romeo",
            "sierra", "tango",
        ]
        prompt = build_prompt(
            SmartRequest(prefix="ap", context=" ".join(words), max_suggestions=3)
        )
        self.assertNotIn("alpha bravo", prompt)
        self.assertIn(" ".join(words[-12:]), prompt)
        self.assertIn("Typed prefix: ap", prompt)
        self.assertIn("at most 3", prompt)

    def test_validate_output_filters_and_deduplicates(self) -> None:
        request = SmartRequest(prefix="ap", max_suggestions=2)
        result = validate_output(
            '["apple", "APPLY", "apply", "banana", 7, "application"]',
            request,
            vocabulary={"apple", "apply", "application", "banana"},
        )
        self.assertEqual([item.text for item in result], ["apple", "apply"])

    def test_validate_output_rejects_bad_json_and_non_list(self) -> None:
        request = SmartRequest(prefix="", max_suggestions=3)
        self.assertEqual(validate_output("not json", request), [])
        self.assertEqual(validate_output('{"text": "apple"}', request), [])

    def test_merge_suggestions_puts_smart_first_and_fills_gaps(self) -> None:
        smart = [SmartSuggestion("apple", "smart:local")]
        fallback = [SmartSuggestion("APPLE", "trie"), SmartSuggestion("apply", "trie")]
        merged = merge_suggestions(smart, fallback, k=2)
        self.assertEqual([item.text for item in merged], ["apple", "apply"])
        self.assertEqual([item.source for item in merged], ["smart:local", "trie"])

    def test_complete_merges_valid_model_output(self) -> None:
        request = SmartRequest(prefix="ap", max_suggestions=2)
        assistant = SmartAssistant()
        result = assistant.complete(
            request,
            model=lambda _prompt: '["apply", "apple"]',
            fallback=lambda: [SmartSuggestion("apple", "trie")],
        )
        self.assertEqual([item.text for item in result.suggestions], ["apply", "apple"])
        self.assertFalse(result.degraded)
        self.assertGreaterEqual(result.latency_ms, 0.0)

    def test_complete_falls_back_when_model_fails_or_is_empty(self) -> None:
        request = SmartRequest(prefix="ap", max_suggestions=2)
        assistant = SmartAssistant()

        def broken_model(_prompt: str) -> str:
            raise RuntimeError("model unavailable")

        failed = assistant.complete(
            request,
            model=broken_model,
            fallback=lambda: [SmartSuggestion("apple", "trie")],
        )
        self.assertEqual([item.text for item in failed.suggestions], ["apple"])
        self.assertTrue(failed.degraded)

        empty = assistant.complete(
            request,
            model=lambda _prompt: "[]",
            fallback=lambda: [SmartSuggestion("apple", "trie")],
        )
        self.assertEqual([item.text for item in empty.suggestions], ["apple"])
        self.assertTrue(empty.degraded)


if __name__ == "__main__":
    unittest.main(verbosity=2)
