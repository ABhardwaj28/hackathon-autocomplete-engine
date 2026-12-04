"""Command-line interface for the WriteAhead autocomplete engine."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from autocomplete import (
    DEFAULT_DATA_FILE,
    TrieIndex,
    benchmark,
    brute_force,
    ensure_dataset,
)
from scripts.data_utils import sha256_file

DEMO_PREFIXES = ("app", "he", "had")


def _fmt_score(score: float) -> str:
    return f"{score:.6g}"


def _fmt_ms(seconds: float) -> str:
    return f"{seconds * 1000:.3f} ms"


def _fmt_speedup(value: float) -> str:
    if value == float("inf"):
        return "inf"
    return f"{value:,.0f}x"


def cmd_demo(args: argparse.Namespace) -> None:
    records = ensure_dataset(Path(args.data))
    index = TrieIndex(records, k=args.k)
    print(f"Loaded {len(records):,} words with popularity from {args.data}")
    print(f"Index: trie with top-{args.k} cache at every node\n")

    min_speedup = float("inf")
    min_saved = 100.0

    for prefix in DEMO_PREFIXES:
        result = index.suggest(prefix, args.k)
        bench = benchmark(records, index, prefix, args.k)
        min_speedup = min(min_speedup, bench.speedup)
        min_saved = min(min_saved, result.work_saved_pct)

        print(f'Prefix "{prefix}"')
        if result.suggestions:
            for rank, (word, score) in enumerate(result.suggestions, start=1):
                print(f"  {rank}. {word:<20} score {_fmt_score(score)}")
        else:
            print("  (no matches)")
        print(
            f"  Work: index checked {result.items_examined:,} of "
            f"{result.total_words:,} items "
            f"({result.work_saved_pct:.4f}% less work)"
        )
        print(
            f"  Time: brute {_fmt_ms(bench.brute_seconds)} | "
            f"index {_fmt_ms(bench.index_seconds)} | "
            f"{_fmt_speedup(bench.speedup)} faster\n"
        )

    print("Summary")
    print(f"  All prefixes: at least {min_saved:.4f}% less work")
    print(f"  Slowest measured speedup: {_fmt_speedup(min_speedup)}")


def cmd_check(args: argparse.Namespace) -> None:
    records = ensure_dataset(Path(args.data))
    index = TrieIndex(records, k=args.k)
    cases = ["", "app", "he", "had", "a", "zzzznotaword"]

    for prefix in cases:
        actual = index.suggest(prefix, args.k).suggestions
        expected = brute_force(records, prefix, args.k)
        if actual != expected:
            raise AssertionError(
                f"Mismatch for prefix {prefix!r}: {actual} != {expected}"
            )
        print(f'PASS prefix {prefix!r}: top-{args.k} matches brute force')

    # The bundled dataset is immutable at runtime; verify it against the manifest.
    manifest_path = Path(args.data).parent / "generated" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_hash = manifest["outputs"]["words_popularity.tsv"]["sha256"]
    if sha256_file(Path(args.data)) != expected_hash:
        raise AssertionError("Bundled dataset does not match manifest")
    print("PASS bundled dataset matches manifest")


def cmd_query(args: argparse.Namespace) -> None:
    records = ensure_dataset(Path(args.data))
    index = TrieIndex(records, k=args.k)
    result = index.suggest(args.prefix, args.k)
    print(f"Prefix {args.prefix!r} -> {result.suggestions}")
    print(f"Checked {result.items_examined:,} of {result.total_words:,} items "
          f"({result.work_saved_pct:.4f}% less work)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Trie-based autocomplete engine")
    parser.add_argument("--data", default=str(DEFAULT_DATA_FILE),
                        help="dataset TSV path")
    parser.add_argument("-k", type=int, default=5, help="number of suggestions")
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="run the three-prefix demo")
    p_demo.set_defaults(func=cmd_demo)

    p_check = sub.add_parser("check", help="verify correctness vs brute force")
    p_check.set_defaults(func=cmd_check)

    p_query = sub.add_parser("query", help="query one prefix")
    p_query.add_argument("prefix")
    p_query.set_defaults(func=cmd_query)

    # Let -k appear after the subcommand as well as before it. SUPPRESS keeps
    # the top-level default intact when the flag is not repeated here.
    for command_parser in (p_demo, p_check, p_query):
        command_parser.add_argument(
            "-k", type=int, default=argparse.SUPPRESS,
            help="number of suggestions (overrides the global -k)",
        )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
