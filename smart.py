"""Shared contract for opt-in language-model completions.

The default engine in ``autocomplete.py`` and ``continuation.py`` is unchanged.
This module only defines how a model is asked for continuations, how its output is
validated, and how it falls back to the existing engine.

Nothing here downloads or runs a model. A caller supplies a model callable that
returns raw text; the browser and local-server runtimes added later implement it.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from scripts.data_utils import tokenize

CONTEXT_TOKENS = 12
SMART_SOURCE = "smart:local"
LOCAL_CONTEXT_TOKENS = 512
LOCAL_MAX_TOKENS = 64


@dataclass(frozen=True)
class SmartRequest:
    prefix: str = ""
    context: str = ""
    topic: str = "general"
    formality: str = "formal"
    scope: str = "include-next"
    max_suggestions: int = 5


@dataclass(frozen=True)
class SmartSuggestion:
    text: str
    source: str = SMART_SOURCE


@dataclass(frozen=True)
class SmartResult:
    suggestions: list[SmartSuggestion]
    latency_ms: float = 0.0
    degraded: bool = False


ModelFn = Callable[[str], str]
FallbackFn = Callable[[], Sequence[SmartSuggestion]]


def build_prompt(request: SmartRequest) -> str:
    """Build a short prompt using only the recent context and the typed prefix."""
    tokens = tokenize(request.context)[-CONTEXT_TOKENS:]
    context = " ".join(tokens)
    return (
        "Continue the text with the single most likely next word or short phrase. "
        f"Reply only with a JSON array of at most {request.max_suggestions} strings, "
        "with no explanation.\n"
        f"Topic: {request.topic}. Formality: {request.formality}.\n"
        f"Text: {context}\n"
        f"Typed prefix: {request.prefix}"
    )


def _json_payload(raw: str) -> list[object]:
    """Parse a JSON array, tolerating a model that adds prose around it."""
    text = str(raw or "").strip()
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        start, end = text.find("["), text.rfind("]")
        if start < 0 or end <= start:
            return []
        try:
            parsed = json.loads(text[start : end + 1])
        except (TypeError, ValueError):
            return []
    return parsed if isinstance(parsed, list) else []


def validate_output(
    raw: str,
    request: SmartRequest,
    vocabulary: Collection[str] | None = None,
) -> list[SmartSuggestion]:
    """Keep only plausible, prefix-matching, known continuations."""
    parsed = _json_payload(raw)
    if not parsed:
        return []

    prefix = request.prefix.lower()
    seen: set[str] = set()
    result: list[SmartSuggestion] = []
    for item in parsed:
        if not isinstance(item, str):
            continue
        text = item.strip().lower()
        if not text or text in seen:
            continue
        if prefix and not text.startswith(prefix):
            continue
        if vocabulary is not None and text not in vocabulary:
            continue
        seen.add(text)
        result.append(SmartSuggestion(text=text))
        if len(result) >= request.max_suggestions:
            break
    return result


def merge_suggestions(
    smart: Sequence[SmartSuggestion],
    fallback: Sequence[SmartSuggestion],
    k: int,
) -> list[SmartSuggestion]:
    """Put model suggestions first, then fill gaps from the fast engine."""
    merged: list[SmartSuggestion] = []
    seen: set[str] = set()
    for item in [*smart, *fallback]:
        key = item.text.lower()
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(item)
        if len(merged) >= k:
            break
    return merged


class SmartAssistant:
    """Runs a model when available and always returns a usable result."""

    def complete(
        self,
        request: SmartRequest,
        model: ModelFn,
        fallback: FallbackFn,
        vocabulary: Collection[str] | None = None,
    ) -> SmartResult:
        started = time.perf_counter()
        try:
            raw = model(build_prompt(request))
            smart = validate_output(raw, request, vocabulary)
            if not smart:
                raise ValueError("model returned no valid suggestions")
        except Exception:
            result = list(fallback())
            degraded = True
        else:
            result = merge_suggestions(smart, fallback(), request.max_suggestions)
            degraded = False
        return SmartResult(
            suggestions=result[: request.max_suggestions],
            latency_ms=(time.perf_counter() - started) * 1000.0,
            degraded=degraded,
        )


def create_local_model(model_path: str) -> ModelFn | None:
    """Create a model callable from a user-supplied GGUF path, if llama-cpp is installed.

    Returns None when the path is empty or the optional dependency is missing; the
    caller then keeps the n-gram engine as the only runtime.
    """
    if not model_path:
        return None
    try:
        from llama_cpp import Llama
    except ImportError:
        return None

    llama = Llama(
        model_path=model_path,
        n_ctx=LOCAL_CONTEXT_TOKENS,
        n_batch=LOCAL_CONTEXT_TOKENS,
        verbose=False,
    )

    def model(prompt: str) -> str:
        completion = llama(
            prompt=prompt,
            max_tokens=LOCAL_MAX_TOKENS,
            temperature=0.0,
            stop=["\n", "Text:", "Typed prefix:"],
        )
        return completion["choices"][0]["text"]

    return model
