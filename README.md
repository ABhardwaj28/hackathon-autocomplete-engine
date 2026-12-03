# Autocomplete Engine

A Python solution to hackathon problem **#7 Autocomplete Engine**.
It loads a large word list with popularity scores, returns the most popular
words that begin with a prefix, and shows exactly how much work its index
saves compared with checking every word.

## Run it

No installs, no network, no API keys — Python 3 standard library only.

```bash
python3 main.py demo          # 3-prefix demo with work + timing metrics
python3 main.py check         # correctness vs brute force + determinism
python3 main.py query app -k 5
python3 main.py build-data    # optional: regenerate the dataset
```

From a clean checkout, `python3 main.py demo` works immediately: the generated
dataset is committed at `data/words_popularity.tsv`. If that file is missing,
it is rebuilt automatically from `/usr/share/dict/words` (235,976 words).

## How it works

### 1. Dataset

`hashlib.md5(word)` gives every word a stable rank. The popularity score is
`1 / rank`, so the output is deterministic on every machine and every run.
The file is `word<TAB>score`, one word per line.

### 2. Index (Approach A: trie + per-node top-k cache)

A trie stores one node per letter. When a word is inserted, its score is pushed
into a size-`k` min-heap at **every node along its path**. After all words are
inserted, each node's heap holds the `k` most popular words in its whole subtree.

A query for `app` therefore:

1. walks three links: `a → p → p`
2. reads the cached top-`k` list at the final node

It never scans the word list. The only work is the prefix length plus `k`
cached candidates. The cache is built with a fixed size (`k`, default 5), so
`suggest()` clamps any larger request to that size — growing the cache to 100
would multiply memory by roughly 20x. The CLI uses the same `-k` for building
and querying, so this never surprises a normal run.

### 3. Work metric

For each query we report:

- `items_examined = prefix_length + number_of_cached_candidates_read`
- `brute_force_words = N = 235,976`
- `work_saved_pct = 100 × (1 − items_examined / N)`
- measured speedup: average brute-force time ÷ average indexed query time, both over the same 100 runs

This is an honest comparison: both methods return the same top-`k` results,
verified by `python3 main.py check`.

## Results on this machine

| Prefix | Items examined | Work saved | Brute force | Index | Speedup |
|---|---:|---:|---:|---:|---:|
| `app` | 8 / 235,976 | 99.9966% | 5.77 ms | 0.001 ms | ~4,560x |
| `he` | 7 / 235,976 | 99.9970% | 5.77 ms | 0.001 ms | ~5,670x |
| `had` | 8 / 235,976 | 99.9966% | 5.74 ms | 0.001 ms | ~5,230x |

Timing numbers vary slightly by machine; the work-saved numbers are exact.

## Spike result

Before committing to the trie, a throwaway build over all 235,976 words took
**2.77 seconds**, peaked at **241.5 MB**, and produced **793,015 nodes**.
That was comfortably within budget, so Approach A was kept.

## Backup plan

Approach B (sorted array + `bisect` + `heapq`) is the documented fallback if
the trie ever proves too expensive: sort words lexicographically, binary-search
to the prefix range, then keep a top-`k` heap over that range. It examines only
the matching range rather than all `N` words, though its work-saved numbers are
less dramatic for short prefixes.

## Files

- `autocomplete.py` — dataset generation, trie index, brute force, benchmark
- `main.py` — CLI (`demo`, `check`, `query`, `build-data`)
- `test_autocomplete.py` — 8 unit tests
- `data/words_popularity.tsv` — committed dataset
- `demo_output.txt` — saved backup of the demo run
