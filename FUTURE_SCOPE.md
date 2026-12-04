# Future scope — ideas, not commitments

This file records ideas that came up while building WriteAhead. `PRODUCT.md`
remains the frozen product contract. The opt-in local-model direction (idea 3,
hybrid) was later approved and is being implemented; the rest is still unapproved.

## Why this file exists

The current engine is a frequency engine, not an understanding engine. It can say
“`can` is the most common word after `the` in this corpus,” but it cannot know
which word the writer meant. That ambiguity is inherent to n-grams and is the
practical ceiling of a free, offline, 50 MB product. Ghost text makes the ceiling
visible: it renders the engine's single best guess inline, so a weak guess reads
as a wrong word.

The ideas below are ways to push that ceiling without quietly breaking the
promises that define the product.

## Idea 1 — Grammatically correct suggestions

There are two different wishes hiding behind this phrase, and they need different
things:

- **Context-fit ranking:** suggest words that are statistically likely *after the
  words already typed*. This is what the engine already does, and it can be
  improved with better statistics. No rewriting, no model required.
- **Rewrite/checking:** flag and correct mistakes in text already written. That is
  a different feature: it needs a checking layer over whole sentences, an
  explanation UI, and a decision about whether corrections are suggested or
  applied. It does not fit the current "insert the next word" interaction.

A lightweight version of the first is possible within the current scope. The
second is a new product.

## Idea 2 — Coding assistant

Code completion has a different vocabulary, tokenization, and notion of context
(brackets, indentation, imports, symbols). Reusing the prose n-gram engine would
produce plausible-looking but wrong code. A coding mode would need its own corpus
or model, its own eligibility rules in the content script, and a clear boundary
from prose mode. It is not a small extension of the current engine.

## Idea 3 — Making suggestions more accurate within a free scope

| Option | What it buys | What it costs |
|---|---|---|
| Better statistics — larger/cleaner corpora, proper interpolation or Katz backoff, light part-of-speech filtering | Incremental accuracy, still fully offline and deterministic | Still a guesser; ambiguity remains; more build-time work and data |
| Opt-in small local model — quantized 100–300M params, on-device or local server | Much better grammar and long-range context; private after download | Breaks "no model download" and the 50 MB bundled-data budget unless strictly opt-in |
| Free remote LLM API | Best accuracy by a wide margin | Typed text leaves the device; depends on keys, quotas, and an external service |
| Hybrid "Smart" mode | Keeps the fast offline default; asks a stronger model only when local confidence is low | Needs an explicit confidence signal, consent, disclosure, and a fallback story |

**Recommended direction:** the hybrid. The current engine stays the default and
keeps its privacy and offline guarantees. An opt-in "Smart" mode would engage a
stronger model only for uncertain cases, labelled clearly in the UI. This is a
proposal, not a decision.

## Guardrails for any of the above

- Default mode stays offline after install, with no model download.
- Typed text stays on the device by default; any remote or model-assisted mode is
  opt-in and says so where the user turns it on.
- The 50 MB bundled-data budget applies to the default product.
- No accounts, telemetry, arbitrary URL crawling, or mobile keyboards.
- Confidence and source remain debug-only in the normal UI.

## Possible order, if approved later

1. Improve statistics and expose a confidence signal internally.
2. Decide whether ghost text needs a higher evidence bar than popup mode.
3. Prototype an opt-in Smart mode behind a flag, with disclosure.
4. Evaluate a separate coding mode only after the prose path is settled.

Open questions: what "accurate" means to real users; whether a wrong ghost word is
worse than no ghost; how much latency is acceptable; and who pays for any remote
inference. These need answers before any implementation.
