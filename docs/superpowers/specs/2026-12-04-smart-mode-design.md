# Design: opt-in local Smart Mode

**Status: draft for approval. Nothing here is built yet.**

## Product-owner decisions

- Hard one-time model download cap: **300 MB**. The consent screen discloses the
  actual size before download.
- Fetching weights from a public CDN is **acceptable**. The only network call is
  the model download with integrity verification; typed text is never uploaded.
  The UI must say this plainly so the privacy claim stays honest.
- Show the fast n-gram result immediately, then **replace it with the smart result**
  when ready. The model path must be optimised for response time (see below).
- Smart Mode is available on **both the landing page and the extension**.
- The optional local-server model is **user-supplied** (GGUF path/config). There is
  no product-managed download for the server runtime.

## Intent

WriteAhead's default engine is a frequency engine. It produces words that are
statistically common after the previous token, not words that make sense in the
sentence. That is why `my name` suggests `of` instead of `is`, and why ghost text
can read as nonsense. Smart Mode adds an optional local language model that can
read the whole context and produce coherent completions, while the default
product stays offline, download-free, and under the 50 MB data budget.

## Goals

- An explicit opt-in "Smart mode" control in the extension popup and on the
  landing page.
- In Smart Mode, suggestions come from a small local model; the existing trie and
  n-gram engine remains the default and the fallback.
- The browser is the default runtime so public-site users benefit without
  installing anything locally. A local Python server model is an optional upgrade
  for people who run the server.
- Typed text never leaves the device. No telemetry, accounts, or cloud calls.
- A clear download consent, progress state, and way to delete the model.
- Graceful fallback when the model is unavailable, unsupported, slow, or fails.

## Non-goals

- Changing the default engine, bundled data, or 50 MB budget.
- A remote/cloud LLM, chat UI, or code-assistant mode in this phase.
- Rewriting text the user already wrote; Smart Mode completes what they type.
- Guaranteeing correct grammar in every case — a small model reduces nonsense but
  does not understand intent perfectly.

## Constraints

- Default mode stays fully offline after install, with no model download.
- Model weights are downloaded only after opt-in, with an explicit size disclosure.
- Manifest V3 forbids remote code: the runtime must be bundled with the extension;
  weights are data, not executable code.
- WebGPU is not universal. A WASM fallback may be much slower; Smart Mode should
  refuse to engage if neither is usable rather than degrading the typing experience.
- The current engine must remain fast enough to run as fallback and to validate
  model output against the bundled vocabulary.
- Model weights must fit the 300 MB cap; larger models are not eligible, regardless
  of quality.

## Approaches considered

1. **Browser-only.** Simplest privacy story and works on the public site. Rejected
   as the final shape because local installs cannot use a stronger model.
2. **Local-server-only.** Better models and easier debugging, but only users who
   run the Python server benefit. Rejected as the default.
3. **Both, browser default (chosen).** One completion contract shared by two
   runtimes. Browser model is the standard Smart Mode; local server model is an
   opt-in upgrade. Costs roughly two integrations, but serves both audiences.

## Chosen design

### Shared contract

A single `complete(request, model)` interface with input
`{ prefix, context, topic, formality, scope, maxSuggestions }` and output
`[{ text, source }]`. Both runtimes implement it. The existing `WritingAssistant`
stays untouched for default mode; a `SmartAssistant` wrapper decides which engine
to call and validates model output before it reaches the UI.

### Prompt and safety

- Prompt includes the recent context and the typed prefix, and asks for a short
  ranked list of continuations in a strict machine-readable format.
- Model output is filtered: only tokens matching the existing word list/pattern
  are accepted, duplicates are removed, and results are capped at `k`.
- If the model disagrees with the prefix or emits malformed output, fall back to
  the n-gram result for that request. Never insert unvalidated text.

### Browser runtime (default)

- A bundled runtime file and an opt-in weights download, cached in browser storage
  (OPFS/Cache API rather than `chrome.storage.local`, which has small quotas).
- UI states: Off → Consent/downloading (with size and progress) → Ready → Failed,
  plus a "Remove model" action.
- Inference is abortable and debounced; stale requests are discarded just as they
  are today.
- The landing page reuses the same client script that the extension injects, so
  the public pad and real websites behave identically.

### Latency plan

The n-gram result is shown immediately; the smart result replaces it only when it
arrives before the next keystroke. To make that window useful:

- Begin the weights download and a warm-up inference as part of opt-in consent,
  before the user starts typing.
- Keep the loaded model resident in the page/service worker; never reload weights
  per keystroke.
- Cap context at the existing 12 tokens and output at 5 short continuations.
- Prefer WebGPU; use WASM only as a fallback, and disable Smart Mode if neither is
  available.
- Reuse cached completions for identical `(context, prefix, settings)` pairs and
  abort superseded requests.
- Target: p95 under 700 ms after warm-up. If a result arrives later, keep the
  n-gram suggestion rather than replacing it mid-typing.
- Report measured latency in debug output so the target can be verified.

### Local server runtime (optional upgrade)

- New endpoint on the local FastAPI service, enabled only with an explicit
  **user-supplied GGUF path**, using a local llama.cpp-compatible runtime. The
  product does not download or manage this model, so there is no consent/progress/
  delete flow for the server path.
- Same contract and output validation as the browser runtime.
- When both are available, the extension uses the local server model only if the
  user selects it; otherwise the browser model wins.

### UI and consent

- Toolbar popup: "Smart mode" toggle, model status line, download/delete actions,
  and a plain-language note that the model runs on the device. The consent text
  also states that weights are fetched once from a CDN, and that typed text is
  never uploaded.
- Debug output labels suggestions `smart:local` or `smart:server`.
- Normal UI still hides confidence/source, as required by `PRODUCT.md`.

### Rollout order

1. Contract, wrapper, consent UI, and fallback with a mocked model.
2. Browser runtime and real weights behind the same toggle.
3. Local server runtime as an opt-in upgrade.
4. Evaluate quality/latency before any change to defaults.

## Decisions left to the builder

- Exact model family, parameter size, and quantisation, provided it fits the
  agreed download size and licence terms.
- Runtime library and WASM/WebGPU integration details.
- Where weights are hosted and how integrity is verified.
- Cache location and eviction strategy.
- Whether Smart Mode merges with or replaces n-gram suggestions when both are
  available (my call: merge, with Smart Mode first, unless a test shows it hurts).

All product-owner questions are resolved in the decisions section above. The
remaining items are builder decisions listed in the previous section.
