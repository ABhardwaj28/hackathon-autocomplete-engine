# WriteAhead code map

A guide to what each part of the repository does and where to start reading.
The runtime modules stay at the repository root on purpose: `Dockerfile`,
`render.yaml`, and the installers copy those files by path, so moving them would
break the live deployment. This document is the "sections" view of the repo.

## Read in this order

1. `PRODUCT.md` — what the product promises (controls, thresholds, privacy).
2. `autocomplete.py` — how a prefix becomes ranked words.
3. `continuation.py` — how the next word/phrase is chosen.
4. `server.py` — how the engine becomes an HTTP API.
5. `editor/` — the public landing page and writing pad.
6. `extension/` — the Chrome extension.

You can understand the entire product from steps 2–4. Everything else is data,
delivery, or UI.

## Section map

| Section | Files | What it does |
|---|---|---|
| Product contract | `PRODUCT.md`, `NOTICE.md`, `README.md` | Scope, data licences, setup. |
| Core engine | `autocomplete.py`, `continuation.py`, `smart.py` | Word completion, next-word prediction, and the opt-in Smart Mode contract. Pure Python, stdlib only. |
| Service | `server.py`, `main.py` | FastAPI app, settings, auth/rate limits, `/suggest`, `/smart-suggest`, `/smart-status`, CLI. |
| Data pipeline | `scripts/build_data.py`, `scripts/data_utils.py` | Build-time only. Turns pinned sources into bundled data. |
| Bundled data | `data/words_popularity.tsv`, `data/generated/*.tsv.gz`, `data/generated/manifest.json` | 370k scored words, formal/informal n-grams, phrases, domain terms, checksums. |
| Demo / landing page | `editor/index.html`, `editor/editor.css`, `editor/editor.js` | Public page, live writing pad, controls, API quickstart, theme, engine wake retry. |
| Browser extension | `extension/*` | MV3 extension: control popup, page injection, suggestion UI, local learning. |
| Deployment | `Dockerfile`, `render.yaml`, `scripts/deploy_hf.sh`, `scripts/package_extension.sh`, `.github/workflows/` | Docker/Render/HF deploys, zip packaging, CI, GitHub Pages. |
| Tests | `tests/` | All automated checks in one place. |

## The two suggestions

The assistant answers two different questions:

- **Current word** — you typed `app`, it should offer `approach`, `application`.
  Handled by `autocomplete.py`: a trie keeps a min-heap of the top-k words under
  every node, so lookup doesn't scan all 370k words. `CompactPrefixIndex` is the
  low-memory variant used in production (cache for prefixes ≤3 chars, bisect
  beyond that).
- **Next word / phrase** — you typed `the history of ` and it should offer what
  comes next. Handled by `continuation.py`: n-grams of order 1–5 over the last 12
  tokens, longest-context-first backoff, domain/style boosts, and a phrase table.
  A multi-word continuation is only promoted when count ≥ 50 and
  count/context ≥ 0.30.

`NgramContinuation.prefix_candidates()` finds words that actually follow the
previous words and match the typed prefix, so a contextually right word that is
globally unpopular can still be suggested. `rank_prefix()` normalizes those
context scores against the best candidate before blending in a small global
fallback, and debug labels the result `context:ngram:N`.

`WritingAssistant.suggest()` chooses between them: a non-empty `prefix` means
current word; otherwise it runs the continuation path unless scope is
`current-only`.

## Request flow

```
typing in pad or webpage
  -> extension/content.js  extract prefix + context, debounce 35 ms
  -> GET /suggest?q=...&context=...&topic=...&formality=...
  -> server.py             saved settings + query overrides
       prefix present  -> TrieIndex / CompactPrefixIndex
       otherwise       -> ProfileRegistry -> NgramContinuation
  -> merge with optional local personalizer (never leaves the browser)
  -> popup dropdown or inline ghost text
```

`server.py` also owns: atomic settings persistence (`SettingsStore`), per-IP
sliding-window `RateLimiter`, optional `X-API-Key`, TrustedHost/CORS rules, and
the dynamic `/download/extension.zip` that bakes the server's URL into the zip.

## Data flow (build time only)

```
data/pinned/                 scripts/build_data.py
  words_alpha.txt     ---->  data/words_popularity.tsv
  Wikipedia extracts  ---->  ngrams_formal.tsv.gz
  subtitle corpus     ---->  ngrams_informal.tsv.gz
  Norvig web bigrams  ---->  order-2 baseline inside both n-gram tables
  MDN + StackExchange ---->  technology_terms.tsv.gz
  Wikipedia food      ---->  food_terms.tsv.gz
  Kaggle phrases      ---->  phrases.tsv.gz
                             manifest.json (SHA-256 of every input and output)
```

`scripts/data_utils.py` supplies the shared tokenizer, stopword list, deterministic
gzip writer (`mtime=0`), and the 50 MB bundled-data budget. The app never regenerates
data at runtime — `main.py check` verifies the shipped file against the manifest.

## Browser UI

- `editor/editor.js` also implements the engine wake-up retry. It follows a
  three-minute deadline with a 15 s per-request timeout and a manual **Try again**
  action, so a sleeping Render instance can't leave the page stuck on "waking".
- `extension/background.js` relays fetches through the service worker so page CSP
  can't block them, and injects scripts into sites the user explicitly enabled.
- `extension/content.js` decides which fields are eligible (textarea, text/search/
  email input, contenteditable), skips password/payment fields, and renders the
  popup or ghost hint using a mirror element for caret position. With Smart Mode
  on, it asks `smart-client.js` for a model result and replaces the fast result
  before the next keystroke if the output validates. The suggestion
  is accepted with Tab, Enter, or Ctrl+Space — chosen globally or per site in the
  popup — and intercepted in the capture phase while suggestions are open so a
  site's own Tab handler (notably Gmail) cannot win. It also reads the focused
  field's computed colours so the suggestion popup follows the website theme.
- `extension/personalizer.js` keeps word/bigram counts in `chrome.storage.local`
  only. Themes and settings are separate preferences; typed text is never stored
  server-side.
- `smart-client.js` is the browser Smart Mode client: it uses Chrome's built-in
  LanguageModel when present, otherwise loads the verified ONNX model and calls
  `/smart-suggest`. It validates, dedupes, caches, and aborts stale requests.
- `smart-model-loader.js` downloads a 117 MB quantized SmolLM2 model from Hugging
  Face, verifies its SHA-256, caches it in the Cache API, and can delete it. The
  runtime library is fetched from a CDN on the public page; Manifest V3 forbids
  remote code in the extension, so the Chrome path relies on a user-supplied GGUF
  through `AA_SMART_MODEL_PATH` with the optional `smart` dependency.
- `theme-init.js` runs before the popup stylesheet so manual dark mode has no flash.

## Where to change things

| I want to… | Edit |
|---|---|
| Change how words are ranked | `autocomplete.py` (`TrieIndex`, `CompactPrefixIndex`) |
| Change next-word/phrase prediction | `continuation.py` (`_suggest_ngrams`, `_promote`) |
| Add or change a user control | enums in `continuation.py`; `SettingsModel` in `server.py`; selects in `editor/index.html` and `extension/popup.html` |
| Change suggestion appearance | `editor/editor.css` (page overrides) and `extension/content.css` (shared with real sites) |
| Change auth, CORS, or limits | `create_app()` in `server.py` |
| Change wake-up behaviour | `runStatusCheck()` / `scheduleWakeRetry()` in `editor/editor.js` |
| Add a bundled dataset | `scripts/build_data.py`, then update `data/generated/manifest.json` via a rebuild |
| Add a test | `tests/` (one file per area is the existing pattern) |

## Tests

All tests are under `tests/` and run with `pytest tests -v`:

- `test_autocomplete.py` — trie and compact index vs brute force.
- `test_continuation.py` — promotion rules, profiles, controls, coverage.
- `test_server.py` — endpoints, settings persistence, security, zip generation.
- `test_extension.py` — JS harnesses for the personalizer and content script.
- `test_data.py` — data budget, manifest checksums, licence notices.

The former byte-identical rebuild test took up to 15 minutes and needed build-only
dependencies, so it was removed from the default suite. Manifest checksums are
still verified by `test_data.py`.
