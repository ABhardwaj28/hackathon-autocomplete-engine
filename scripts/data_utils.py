"""Shared constants and helpers for the data builder and its tests."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable, TypeVar

MAX_TOTAL_BYTES = 50 * 1024 * 1024

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "had",
    "has", "have", "he", "her", "his", "i", "in", "is", "it", "its", "of",
    "on", "or", "our", "she", "that", "the", "their", "them", "there",
    "these", "they", "this", "to", "was", "we", "were", "will", "with",
    "you", "your",
}

T = TypeVar("T")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rank_by_score(items: Iterable[tuple[str, T]]) -> list[tuple[str, T]]:
    """Deterministic ranking: highest score first, then name ascending."""
    return sorted(items, key=lambda item: (-item[1], item[0]))
