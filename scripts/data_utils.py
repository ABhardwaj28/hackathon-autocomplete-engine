"""Shared constants and helpers for the data builder and its tests."""

from __future__ import annotations

import gzip
import hashlib
import re
from pathlib import Path
from typing import Iterable, TypeVar

MAX_TOTAL_BYTES = 50 * 1024 * 1024
TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "had",
    "has", "have", "he", "her", "his", "i", "in", "is", "it", "its", "of",
    "on", "or", "our", "she", "that", "the", "their", "them", "there",
    "these", "they", "this", "to", "was", "we", "were", "will", "with",
    "you", "your",
}

T = TypeVar("T")


def tokenize(text: str) -> list[str]:
    """Split text into lowercase word tokens consistently across build and runtime."""
    return TOKEN_RE.findall(text.lower())


def write_gz_tsv(path: Path, lines: Iterable[str]) -> None:
    """Write deterministic gzip TSV (mtime=0) so rebuilds are byte-identical."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            for line in lines:
                gz.write((line + "\n").encode("utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rank_by_score(items: Iterable[tuple[str, T]]) -> list[tuple[str, T]]:
    """Deterministic ranking: highest score first, then name ascending."""
    return sorted(items, key=lambda item: (-item[1], item[0]))
