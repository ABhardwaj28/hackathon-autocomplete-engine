"""Data pipeline acceptance tests for Phase 1."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from scripts.data_utils import MAX_TOTAL_BYTES, sha256_file

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
GENERATED = DATA / "generated"


class DataPipelineTests(unittest.TestCase):
    def test_bundled_data_size_budget(self) -> None:
        files = [DATA / "words_popularity.tsv", *sorted(GENERATED.glob("*"))]
        total = sum(path.stat().st_size for path in files if path.is_file())
        self.assertLessEqual(total, MAX_TOTAL_BYTES, f"bundled data is {total} bytes")

    def test_manifest_matches_outputs(self) -> None:
        manifest = json.loads((GENERATED / "manifest.json").read_text(encoding="utf-8"))
        outputs = manifest["outputs"]
        self.assertIn("words_popularity.tsv", outputs)
        for relative, meta in outputs.items():
            path = DATA / relative
            self.assertTrue(path.exists(), f"missing output {relative}")
            self.assertEqual(sha256_file(path), meta["sha256"], relative)
            self.assertEqual(path.stat().st_size, meta["bytes"], relative)

    def test_formal_corpus_is_substantial(self) -> None:
        manifest = json.loads((GENERATED / "manifest.json").read_text(encoding="utf-8"))
        self.assertGreater(
            manifest["counts"]["formal_tokens"], 100_000,
            "Wikipedia extracts were truncated; formal n-grams are too small",
        )

    def test_web_bigram_baseline_is_present(self) -> None:
        manifest = json.loads((GENERATED / "manifest.json").read_text(encoding="utf-8"))
        self.assertGreater(manifest["counts"]["web_bigrams"], 100_000)

    def test_notice_covers_sources(self) -> None:
        notice = (ROOT / "NOTICE.md").read_text(encoding="utf-8")
        for required in (
            "dwyl/english-words", "wordfreq", "Wikipedia", "OpenSubtitles",
            "MDN Web Docs", "Stack Exchange", "krishnadubeyyy",
            "Unlicense", "Apache-2.0", "CC-BY-SA", "MIT", "CC BY 4.0",
            "Norvig",
        ):
            self.assertIn(required, notice)

        manifest = json.loads((GENERATED / "manifest.json").read_text(encoding="utf-8"))
        source_tokens = {
            "words_alpha": "dwyl/english-words",
            "wikipedia": "Wikipedia",
            "mdn": "MDN Web Docs",
            "stackexchange": "Stack Exchange",
            "subtitle": "OpenSubtitles",
            "suggestions": "krishnadubeyyy",
            "norvig": "Norvig",
            "count_2w": "Norvig",
        }
        for filename in manifest["sources"]:
            token = next((value for key, value in source_tokens.items()
                          if key in filename), None)
            self.assertIsNotNone(token, f"unattributed source file: {filename}")
            self.assertIn(token, notice)


if __name__ == "__main__":
    unittest.main(verbosity=2)
