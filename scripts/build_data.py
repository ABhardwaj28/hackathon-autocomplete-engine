#!/usr/bin/env python3
"""Deterministic data build for WriteAhead.

Build-time network access is allowed. The shipped product only reads the
generated files under data/ and never contacts the network.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from data_utils import (
    MAX_TOTAL_BYTES,
    STOPWORDS,
    rank_by_score,
    sha256_file,
    tokenize,
    write_gz_tsv,
)

BASE_WORDS_URL = "https://raw.githubusercontent.com/dwyl/english-words/master/words_alpha.txt"
WIKI_API = "https://en.wikipedia.org/w/api.php"
STACKEXCHANGE_TAGS_URL = (
    "https://api.stackexchange.com/2.3/tags?"
    "site=stackoverflow&pagesize=100&order=desc&sort=popular"
)
KAGGLE_PHRASES_URL = (
    "https://www.kaggle.com/api/v1/datasets/download/"
    "krishnadubeyyy/autocomplete-keywords-10-english-markets"
)
SUBTITLES_URL = (
    "https://www.kaggle.com/api/v1/datasets/download/"
    "nytes1/subtitles-and-ads-of-550-films-with-acb-ratings"
)
MDN_BASE = "https://raw.githubusercontent.com/mdn/content/main/files/en-us/"
NORVIG_BIGRAM_URL = "https://norvig.com/ngrams/count_2w.txt"
WEB_BIGRAM_LOG_SCALE = 150

GENERAL_WIKI_TITLES = [
    "Science", "Mathematics", "History", "Literature", "Economics",
    "Law", "Medicine", "Engineering", "Philosophy", "Education",
    "Technology", "Computer science", "Artificial intelligence",
    "Software engineering", "Database", "Operating system",
    "Computer network", "Algorithm", "Programming language",
    "Machine learning", "Data science", "Internet", "Web browser",
    "Javascript", "Python (programming language)", "Writing",
    "Grammar", "Rhetoric", "Essay", "Research",
]

FOOD_WIKI_TITLES = [
    "Apple pie", "Pizza", "Sushi", "Pasta", "Bread", "Cheese",
    "Chocolate", "Coffee", "Tea", "Rice", "Curry", "Salad",
    "Soup", "Cake", "Cookie", "Ice cream", "Burger", "Sandwich",
    "Taco", "Ramen", "Paella", "Croissant", "Avocado", "Banana",
    "Tomato", "Potato", "Onion", "Garlic", "Ginger", "Cinnamon",
]

MDN_PATHS = [
    "web/api/fetch_api/index.md",
    "web/api/index.md",
    "web/javascript/index.md",
    "web/css/index.md",
    "web/html/index.md",
    "web/http/index.md",
    "web/javascript/reference/global_objects/array/index.md",
    "web/javascript/reference/global_objects/promise/index.md",
    "web/javascript/reference/global_objects/string/index.md",
    "web/javascript/reference/statements/index.md",
    "web/api/document_object_model/index.md",
    "web/api/web_storage_api/index.md",
]

TOP_LIMITS = {1: 50_000, 2: 120_000, 3: 120_000, 4: 60_000, 5: 30_000}
SUBTITLE_ROW_LIMIT = 150_000
SCORE_FLOOR = 1e-12

TITLE_RE = re.compile(r"^title:\s*(.+)$", re.MULTILINE)


def download(url: str, dest: Path, timeout: int = 120) -> Path:
    """Download url to dest, reusing an existing cached file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "hackathon-autocomplete-builder/1.0",
                 "Accept-Encoding": "identity"},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                with tmp.open("wb") as handle:
                    shutil.copyfileobj(response, handle)
            tmp.replace(dest)
            return dest
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 3:
                raise
            time.sleep(2 ** attempt * 2)
    return dest


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def count_ngrams(texts: list[str], max_n: int = 5) -> tuple[dict[int, Counter], int]:
    counts = {n: Counter() for n in range(1, max_n + 1)}
    total_tokens = 0
    for text in texts:
        tokens = tokenize(text)
        total_tokens += len(tokens)
        for n in range(1, max_n + 1):
            for i in range(len(tokens) - n + 1):
                counts[n][" ".join(tokens[i:i + n])] += 1
    return counts, total_tokens


def ngram_lines(counts: dict[int, Counter]) -> list[str]:
    lines: list[str] = []
    for n in sorted(counts):
        ranked = rank_by_score(counts[n].items())
        for gram, count in ranked[:TOP_LIMITS[n]]:
            lines.append(f"{n}\t{gram}\t{count}")
    return lines


def wiki_extracts(raw_dir: Path, key: str, titles: list[str]) -> list[str]:
    """Fetch all extracts, following the API's excontinue pagination."""
    params = {
        "action": "query",
        "prop": "extracts",
        "explaintext": "1",
        "exlimit": "20",
        "redirects": "1",
        "format": "json",
        "titles": "|".join(titles),
    }
    merged = raw_dir / f"wikipedia_{key}.json"
    if merged.exists():
        data = json.loads(merged.read_text(encoding="utf-8"))
        pages = data.get("query", {}).get("pages", {})
        return [page["extract"] for page in pages.values() if page.get("extract")]

    pages: dict[str, dict] = {}
    page_index = 0
    while True:
        dest = raw_dir / f"wikipedia_{key}_{page_index}.json"
        download(f"{WIKI_API}?{urllib.parse.urlencode(params)}", dest)
        data = json.loads(dest.read_text(encoding="utf-8"))
        write_json(dest, data)  # deterministic cached raw file
        for page_id, page in data.get("query", {}).get("pages", {}).items():
            if page_id not in pages:
                pages[page_id] = page
            elif "extract" not in pages[page_id] and page.get("extract"):
                pages[page_id]["extract"] = page["extract"]
        continuation = data.get("continue")
        if not continuation:
            break
        time.sleep(1)
        params.update(continuation)
        page_index += 1
    write_json(raw_dir / f"wikipedia_{key}.json", {"query": {"pages": pages}})
    return [page["extract"] for page in pages.values() if page.get("extract")]


def strip_mdn_markdown(text: str) -> str:
    text = re.sub(r"^---.*?---", "", text, count=1, flags=re.DOTALL)
    text = re.sub(r"\{\{[^}]*\}\}", " ", text)
    text = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[#*`>_|-]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def mdn_documents(raw_dir: Path) -> list[str]:
    mdn_raw = raw_dir / "mdn"

    def fetch(item: tuple[int, str]) -> Path | None:
        index, rel_path = item
        dest = mdn_raw / f"{index:02d}.md"
        try:
            return download(MDN_BASE + rel_path, dest, timeout=30)
        except Exception:
            # A moved MDN page must not break the whole build.
            if dest.exists():
                dest.unlink()
            return None

    with ThreadPoolExecutor(max_workers=8) as executor:
        paths = [path for path in executor.map(fetch, enumerate(MDN_PATHS)) if path]
    if not paths:
        raise RuntimeError("no MDN documents were fetched")

    documents: list[str] = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        title_match = TITLE_RE.search(text)
        title = title_match.group(1).strip() if title_match else ""
        documents.append(title + "\n" + strip_mdn_markdown(text))
    return documents


def stackexchange_tags(raw_dir: Path) -> list[dict]:
    dest = raw_dir / "stackexchange_tags.json"
    existed = dest.exists() and dest.stat().st_size > 0
    if not existed:
        download(STACKEXCHANGE_TAGS_URL, dest)
    data = json.loads(dest.read_text(encoding="utf-8"))
    items = [
        {"name": item["name"], "count": item["count"]}
        for item in data.get("items", [])
        if not item.get("is_moderator_only") and not item.get("is_required")
    ]
    items.sort(key=lambda item: item["name"])
    if not existed:
        write_json(dest, {"items": items})
    return items


def subtitle_texts(raw_dir: Path) -> list[str]:
    pinned = raw_dir / "subtitle_texts.json.gz"
    if pinned.exists():
        with gzip.open(pinned, "rt", encoding="utf-8") as handle:
            texts = json.load(handle)
        if not texts:
            raise RuntimeError("pinned subtitle corpus is empty")
        return texts

    import pyarrow.parquet as pq

    zip_path = download(SUBTITLES_URL, raw_dir / "subtitles.zip")
    extract_dir = raw_dir / "subtitles_extracted"
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        names = [name for name in archive.namelist() if name.endswith(".parquet")]
        if not names:
            return []
        parquet_path = extract_dir / Path(names[0]).name
        if not parquet_path.exists():
            archive.extract(names[0], extract_dir)

    texts: list[str] = []
    table = pq.ParquetFile(parquet_path)
    for batch in table.iter_batches(batch_size=1000, columns=["text"]):
        for value in batch.column(0).to_pylist():
            if isinstance(value, str) and value.strip():
                texts.append(value.strip())
            if len(texts) >= SUBTITLE_ROW_LIMIT:
                if not texts:
                    raise RuntimeError("subtitle corpus produced no texts")
                return texts
    if not texts:
        raise RuntimeError("subtitle corpus produced no texts")
    return texts


def phrase_rows(raw_dir: Path) -> list[tuple[str, int, int]]:
    counter: Counter[str] = Counter()
    word_counts: dict[str, int] = {}

    def consume(lines) -> None:
        for row in csv.DictReader(lines):
            keyword = (row.get("keyword") or "").strip().lower()
            if not keyword:
                continue
            counter[keyword] += 1
            try:
                word_counts[keyword] = int(row.get("word_count") or 0)
            except ValueError:
                word_counts[keyword] = 0

    pinned = raw_dir / "suggestions.csv"
    if pinned.exists():
        with pinned.open("r", encoding="utf-8") as handle:
            consume(handle)
    else:
        zip_path = download(KAGGLE_PHRASES_URL, raw_dir / "kaggle_phrases.zip")
        with zipfile.ZipFile(zip_path) as archive:
            with archive.open("suggestions.csv") as handle:
                consume(line.decode("utf-8") for line in handle)

    if not counter:
        raise RuntimeError("phrase fixture produced no keywords")
    ranked = rank_by_score(counter.items())[:50_000]
    return [(keyword, count, word_counts.get(keyword, 0)) for keyword, count in ranked]


def web_bigram_counts(raw_dir: Path) -> Counter:
    """Load Norvig's web bigram counts, pinned for reproducible builds."""
    pinned = raw_dir / "norvig_bigrams.tsv.gz"
    if not pinned.exists():
        source = download(NORVIG_BIGRAM_URL, raw_dir / "count_2w.txt")
        pairs: dict[str, int] = {}
        with source.open("r", encoding="utf-8") as handle:
            for line in handle:
                gram, count_s = line.rsplit("\t", 1)
                tokens = tokenize(gram)
                if len(tokens) == 2:
                    pair = " ".join(tokens)
                    pairs[pair] = max(pairs.get(pair, 0), int(count_s))
        write_gz_tsv(
            pinned,
            [f"{pair}\t{count}" for pair, count in sorted(pairs.items())],
        )
    counts: Counter = Counter()
    with gzip.open(pinned, "rt", encoding="utf-8") as handle:
        for line in handle:
            gram, count_s = line.rstrip("\n").split("\t", 1)
            counts[gram] = int(count_s)
    return counts


def build_words(raw_dir: Path, output_dir: Path) -> int:
    import wordfreq

    source = download(BASE_WORDS_URL, raw_dir / "words_alpha.txt")
    words = {
        line.strip().lower()
        for line in source.read_text(encoding="utf-8").splitlines()
        if line.strip() and line.strip().isalpha()
    }
    frequencies = wordfreq.get_frequency_dict("en", wordlist="large")
    dest = output_dir / "words_popularity.tsv"
    with dest.open("w", encoding="utf-8") as handle:
        for word in sorted(words):
            score = max(float(frequencies.get(word, 0.0)), SCORE_FLOOR)
            handle.write(f"{word}\t{score:.12g}\n")
    return len(words)


def write_term_file(path: Path, scores: dict[str, float], source: str,
                    limit: int) -> int:
    ranked = rank_by_score(scores.items())[:limit]
    write_gz_tsv(
        path,
        [f"{term}\t{score:.12g}\t{source}" for term, score in ranked],
    )
    return len(ranked)


def build_domain_terms(raw_dir: Path, generated: Path,
                       general_texts: list[str], food_texts: list[str]) -> dict:
    tech_scores: dict[str, float] = {}
    for document in mdn_documents(raw_dir):
        counts, _ = count_ngrams([document], max_n=1)
        for term, count in counts[1].items():
            tech_scores[term] = max(tech_scores.get(term, 0.0), count / 100.0)
    max_tag_count = 1
    tags = stackexchange_tags(raw_dir)
    max_tag_count = max((tag["count"] for tag in tags), default=1)
    for tag in tags:
        term = tag["name"].lower()
        tech_scores[term] = max(tech_scores.get(term, 0.0),
                                tag["count"] / max_tag_count)

    tech_scores = {term: score for term, score in tech_scores.items()
                   if term not in STOPWORDS and len(term) > 1}
    food_counts, _ = count_ngrams(food_texts, max_n=1)
    max_food = max(food_counts[1].values(), default=1)
    food_scores = {
        term: count / max_food
        for term, count in food_counts[1].items()
        if term not in STOPWORDS and len(term) > 1
    }

    return {
        "technology_terms_rows": write_term_file(
            generated / "technology_terms.tsv.gz", tech_scores, "mdn+stackoverflow", 20_000
        ),
        "food_terms_rows": write_term_file(
            generated / "food_terms.tsv.gz", food_scores, "wikipedia", 10_000
        ),
    }


def write_notice(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("""# Notices and licenses

This product bundles derived statistical data. All typed text stays on the
user's laptop and is never sent to a network service.

## Sources

- **dwyl/english-words** — base English word list (`words_alpha.txt`).
  License: Unlicense / public domain.
  https://github.com/dwyl/english-words

- **wordfreq 3.1.1** — word frequency estimates, called from Python at build
  time. Code license: Apache-2.0. Data license: Creative Commons
  Attribution-ShareAlike 4.0. Attribution: Robyn Speer, "wordfreq".
  https://github.com/rspeer/wordfreq

- **Wikipedia** — formal and food-domain text extracts. License:
  CC BY-SA 3.0/4.0 depending on article revision. Attribution: Wikipedia
  contributors. Used as the approved substitute for Project Gutenberg, which
  was unavailable at build time.
  https://en.wikipedia.org/

- **Peter Norvig / Google Web Trillion Word Corpus** — 258,200 English bigram
  counts (`count_2w.txt`), used as a log-scaled general-language baseline for
  next-word context. The counts are derived from the Google Web Trillion Word
  Corpus distributed by the Linguistic Data Consortium; Norvig's accompanying
  code is MIT licensed. Attribution: Peter Norvig.
  https://norvig.com/ngrams/

- **OpenSubtitles-derived film subtitle corpus** (`nytes1/subtitles-and-ads-of-550-films-with-acb-ratings`)
  — informal n-gram sample. Kaggle dataset license: MIT. Original subtitles
  originate from the OpenSubtitles project and are attributed accordingly.
  https://www.kaggle.com/datasets/nytes1/subtitles-and-ads-of-550-films-with-acb-ratings
  http://www.opensubtitles.org/

- **MDN Web Docs** — technology vocabulary. Prose license: CC-BY-SA 2.5.
  Code examples: CC0 (added on or after 2010-08-20) or MIT with attribution
  (earlier). Attribution: MDN contributors.
  https://github.com/mdn/content

- **Stack Exchange** — Stack Overflow tag counts. License: CC BY-SA 4.0 with
  attribution. Attribution: Stack Exchange network contributors. Source links
  and author credit requirements are documented by Stack Exchange.
  https://stackoverflow.com/help/licensing

- **Kaggle `krishnadubeyyy/autocomplete-keywords-10-english-markets`** —
  phrase fixture for high-confidence continuations. License: CC BY 4.0.
  Attribution: Krishna Dubeyyy.
  https://www.kaggle.com/datasets/krishnadubeyyy/autocomplete-keywords-10-english-markets

## Note on wordfreq

wordfreq's own documentation says not to convert its wordlists to CSV because
CSV has no place for attribution. This product does not redistribute the raw
wordfreq wordlist; it computes derived scores inside this Python build script
and records attribution in this file.
""", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=Path("data/pinned"))
    parser.add_argument("--output-dir", type=Path, default=Path("data"))
    parser.add_argument("--notice", type=Path, default=Path("NOTICE.md"))
    args = parser.parse_args()

    raw_dir = args.raw_dir
    output_dir = args.output_dir
    generated = output_dir / "generated"
    generated.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    general_texts = wiki_extracts(raw_dir, "general", GENERAL_WIKI_TITLES)
    food_texts = wiki_extracts(raw_dir, "food", FOOD_WIKI_TITLES)

    formal_counts, formal_tokens = count_ngrams(general_texts, max_n=5)
    informal_counts, informal_tokens = count_ngrams(subtitle_texts(raw_dir), max_n=5)

    web_counts = web_bigram_counts(raw_dir)
    web_overlay = Counter()
    for gram, count in web_counts.items():
        scaled = int(math.log10(1 + count) * WEB_BIGRAM_LOG_SCALE)
        if scaled > 0:
            web_overlay[gram] = scaled
    for counts in (formal_counts, informal_counts):
        counts[2].update(web_overlay)

    write_gz_tsv(generated / "ngrams_formal.tsv.gz", ngram_lines(formal_counts))
    write_gz_tsv(generated / "ngrams_informal.tsv.gz", ngram_lines(informal_counts))

    word_count = build_words(raw_dir, output_dir)

    phrases = phrase_rows(raw_dir)
    write_gz_tsv(
        generated / "phrases.tsv.gz",
        [f"{keyword}\t{count}\t{word_count_value}"
         for keyword, count, word_count_value in phrases],
    )

    manifest_counts = build_domain_terms(raw_dir, generated, general_texts, food_texts)
    manifest_counts.update({
        "words": word_count,
        "formal_tokens": formal_tokens,
        "informal_tokens": informal_tokens,
        "phrase_rows": len(phrases),
        "web_bigrams": len(web_overlay),
    })

    write_notice(args.notice)

    output_files = [output_dir / "words_popularity.tsv"] + [
        path for path in sorted(generated.glob("*")) if path.name != "manifest.json"
    ]
    total_bytes = sum(path.stat().st_size for path in output_files)
    if total_bytes > MAX_TOTAL_BYTES:
        raise RuntimeError(
            f"Bundled data is {total_bytes} bytes, over the {MAX_TOTAL_BYTES} byte limit"
        )

    manifest = {
        "build_version": 1,
        "max_total_bytes": MAX_TOTAL_BYTES,
        "total_bytes": total_bytes,
        "counts": manifest_counts,
        "limits": {
            "top_limits": TOP_LIMITS,
            "subtitle_row_limit": SUBTITLE_ROW_LIMIT,
            "score_floor": SCORE_FLOOR,
        },
        "notes": [
            "Domain term files exclude a built-in English stopword list.",
            "Pinned raw inputs in data/pinned make rebuilds reproducible without network.",
            "Unknown wordfreq words receive the documented score floor.",
            "Web bigrams from Norvig are log-scaled into order-2 counts; corpus "
            "counts still decide formality.",
        ],
        "sources": {
            str(path.relative_to(raw_dir)): {
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
            for path in sorted(raw_dir.rglob("*"))
            if path.is_file()
        },
        "outputs": {
            str(path.relative_to(output_dir)): {
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
            for path in output_files
        },
    }
    write_json(generated / "manifest.json", manifest)

    print(f"Built {len(output_files)} output files, {total_bytes} bytes total")
    print(f"Words: {word_count:,}; formal tokens: {formal_tokens:,}; "
          f"informal tokens: {informal_tokens:,}; phrases: {len(phrases):,}")


if __name__ == "__main__":
    main()
