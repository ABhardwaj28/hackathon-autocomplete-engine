# Implementation plan: opt-in local Smart Mode

Based on `docs/superpowers/specs/2026-12-04-smart-mode-design.md` (approved).
This plan contains no code. Each phase ends with a runnable check.

## Objective

Add an opt-in language-model completion path that produces coherent continuations,
while the default trie/n-gram engine, its 50 MB budget, and its offline/privacy
guarantees stay unchanged. Browser model is the default Smart Mode; a local server
model supplied by the user is an optional upgrade.

## Ground rules

- Never change `/suggest` response shape for non-smart callers; existing tests pin
  it exactly.
- No model weights in git, no model download without consent, no telemetry.
- Typed text is only sent to local code. The CDN is used solely to fetch weights.
- Every phase leaves the product fully working with Smart Mode off.

## Phase 1 — Contract and wrapper, with a mocked model

1. Create `smart.py` with:
   - `SmartRequest` (prefix, context, topic, formality, scope, max_suggestions).
   - `SmartSuggestion` (text, source) and `SmartResult` (suggestions, latency_ms).
   - `build_prompt(request)` producing a short instruction plus the last 12 tokens
     and the typed prefix, asking for a strict JSON list.
   - `validate_output(raw, request, vocabulary)` returning only known words that
     start with the prefix, deduplicated and capped at `max_suggestions`.
   - `merge_suggestions(smart, fallback, k)` — Smart first, fallback fills gaps.
   - `SmartAssistant` with `complete(request, model, fallback)` that catches model
     errors and always returns the fallback engine result.
2. Add `tests/test_smart.py`: prompt contents, malformed JSON, unknown words,
   duplicate removal, cap, merge order, and fallback on model failure.
3. Verification: `python3 -m pytest tests -q`; default behaviour unchanged.

## Phase 2 — API surface for a local model, still mocked

1. In `server.py`:
   - Add `GET /smart-suggest` with the same validated query parameters as
     `/suggest` plus `k`; call `SmartAssistant` with the configured local model.
   - Add `GET /smart-status` reporting availability, runtime name, and whether a
     model path is configured. Never report raw file paths to unauthenticated
     callers in public mode.
   - Read `AA_SMART_MODEL_PATH` from env. When unset, `/smart-suggest` returns an
     explicit `unavailable` result and no model is imported.
   - Add an optional dependency group `smart` in `pyproject.toml` for
     `llama-cpp-python`; keep it out of the default install and Docker image.
2. Tests in `tests/test_server.py` with a fake model injected through
   `create_app(...)` — no real weights in CI.
3. Verification: `python3 -m pytest tests -q` plus `python3 -m ruff check .`.

## Phase 3 — Consent UI and state machine (mock runtime)

1. `extension/popup.html` / `popup.css` / `popup.js`:
   - "Smart mode" toggle, status line (`Off`, `Downloading N MB`, `Warming up`,
     `Ready`, `Failed`, `Unsupported`), and "Remove model" action.
   - Consent text: model runs on device, weights fetched once from CDN, typed text
     never uploaded.
   - Preference stored in `chrome.storage.local`.
2. `editor/index.html` / `editor.css` / `editor.js`: equivalent control on the
   public writing pad, preference in `localStorage`.
3. `extension/content.js`: read the preference; when off, change nothing. When on
   but runtime is unavailable, keep n-gram behaviour and expose status through the
   existing `aa-settings-updated` event.
4. Extend `tests/test_extension.py` JS harness for the toggle states and the
   "off means no extra request" rule.
5. Verification: JS `node --check`, `python3 -m pytest tests -q`, browser review of
   both surfaces.

## Phase 4 — Browser runtime (default Smart Mode)

1. Add `extension/smart-runtime.js` and `extension/smart-worker.js` (or offscreen
   document) so inference does not block page scripting. Bundle the runtime with
   the extension; do not load executable code from the CDN.
2. Model loader:
   - CDN URL and SHA-256 pinned in source, download only after consent.
   - Store weights in OPFS/Cache API, not `chrome.storage.local`.
   - Verify hash, resume/retry on failure, delete on demand.
3. Inference:
   - Warm up at opt-in; keep model resident.
   - WebGPU preferred, WASM fallback, disable Smart Mode if neither works.
   - 12-token context, at most 5 continuations, abort stale requests, cache
     identical `(context, prefix, settings)` pairs.
   - Expose `latency_ms` through the shared contract.
4. Integrate into `content.js`: issue the normal `/suggest` request first and
   render it immediately; when the smart result arrives before the next keystroke
   and is valid, replace the visible suggestion set. Debug source `smart:local`.
5. Verification: mocked-runtime JS harness for replace/no-replace timing, plus a
   manual browser run with a small test model behind a local flag.

## Phase 5 — Local server runtime (optional upgrade)

1. Implement the `llama-cpp-python` backend behind `AA_SMART_MODEL_PATH` in a new
   `smart_server.py` or inside `smart.py`, loaded lazily.
2. `/smart-suggest` uses it; `/smart-status` reports `server` availability.
3. Popup gains a choice of runtime (`Browser` default / `Local server`) shown only
   when `/smart-status` says the server model is configured.
4. Debug source `smart:server`. No product-managed download or delete for this path.
5. Verification: tests with a fake backend; confirm Docker/Render images still
   build without the `smart` extra installed.

## Phase 6 — Evaluation, docs, and guard

1. Measure quality and latency on a fixed set of sample sentences from the
   complaint that prompted this work (`my name`, `finish the`, `i want to`).
2. Add debug latency output; confirm p95 under 700 ms after warm-up or keep the
   n-gram result.
3. Update `README.md`, `docs/CODE_MAP.md`, and `FUTURE_SCOPE.md`: Smart Mode is
   opt-in, its privacy boundary, the 300 MB cap, and the CDN carve-out.
4. Confirm the default product still has no model download and stays under 50 MB.
5. Final full check: ruff, JS syntax, all tests, `python main.py check`, and a
   browser pass on the public page and the popup.

## Definition of done

- Default mode is byte-for-byte the same behaviour as today.
- Smart Mode can be turned on only through an explicit consent action.
- Coherent suggestions replace the n-gram result when the model is ready and
  valid; otherwise the n-gram result stays.
- No typed text is uploaded; the only network activity is the disclosed weights
  download.
- All tests and lint checks pass, and the design's latency target is measured, not
  assumed.
