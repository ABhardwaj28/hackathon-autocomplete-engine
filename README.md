# WriteAhead (V2)

WriteAhead is an autocomplete writing assistant backed by a deterministic trie word index, statistical
n-gram and phrase continuations, a FastAPI service, and a Chrome Manifest V3
extension with consent-based local personalization and optional universal site
support.

Ideas that are **not** committed scope — grammar correction, a coding assistant,
and stronger accuracy options — are recorded in [`FUTURE_SCOPE.md`](FUTURE_SCOPE.md).

## Smart mode (opt-in)

The default engine stays offline, download-free, and within the 50 MB data budget.
Smart mode is an explicit toggle that downloads a verified 117 MB local model
(well under the agreed 300 MB cap) and uses it to replace the fast n-gram guess
before your next keystroke. Typed text is never uploaded; the model download is
the only network call. On the public writing pad the runtime is fetched from a
CDN. In the Chrome extension, Manifest V3 forbids remote code, so use a local
model instead: `pip install -e ".[smart]"` and set `AA_SMART_MODEL_PATH` to a
GGUF file. See `docs/CODE_MAP.md`.

## Learn the code

New here? Read [`docs/CODE_MAP.md`](docs/CODE_MAP.md). It groups every file by
purpose and gives a reading order for the core product: data → trie → continuation
→ API → browser UI. The runtime modules stay at the repository root because the
Docker/Render deployment copies them by path.

## Quick Local Run

```bash
./install.sh
```

`install.sh` creates `.venv`, installs pinned dependencies, verifies bundled
checksums (`python main.py check`), starts the local service on
`http://127.0.0.1:8765`, and launches Chrome with the unpacked extension.

Or open `http://127.0.0.1:8765/` directly — the landing page at `/` includes the
live Writing Pad, a `Download Extension (.zip)` button (`/download/extension.zip`),
and an interactive `/suggest` quickstart. It works standalone and hands off to
the Chrome extension when loaded.

## Public API Deployment & Shareable Extension

### 1. Host the API publicly (Free, No Docker, No Credit Card — Render Python)

**Recommended free host: Render Native Python Web Service** (512 MB RAM, no Docker
and no credit card required; the server uses ~262 MB peak RSS across all 8
profiles via `CompactPrefixIndex`):

1. Sign in at `https://dashboard.render.com` with GitHub.
2. Click **New → Blueprint** (or **New → Web Service**), select `ABhardwaj28/hackathon-autocomplete-engine`, and click **Apply** ([render.yaml](render.yaml) configures `runtime: python`, `pip install .`, and `uvicorn`).
3. Your live `https://<service>.onrender.com` URL serves `/download/extension.zip`, `/docs`, and `/suggest` (as well as `/`).
4. For instant static page loads while the API wakes up, `.github/workflows/pages.yml` deploys `editor/` + UI scripts to GitHub Pages (`https://abhardwaj28.github.io/hackathon-autocomplete-engine/`), pointing API, docs, and extension downloads to `https://autocomplete-writing-assistant.onrender.com`.

Environment variables:

- `AA_ALLOW_REMOTE=1` — enables remote binding (`0.0.0.0`) and configurable CORS (`AA_CORS_ORIGINS`, default `*`).
- `AA_PORT` / `PORT` — listening port (defaults to `8765` locally, `7860` in Docker).
- `AA_INDEX_MODE` — `compact` (default in API for ~262 MB RAM) or `trie`.
- `AA_API_KEY` — optional shared key required via `X-API-Key` on `/suggest` and `/settings`.
- `AA_RATE_LIMIT_PER_MIN` — optional per-IP limit (default `120` in `render.yaml`/Docker, `0` locally).

For Docker hosts (`Dockerfile` is also included):

```bash
docker build -t autocomplete-assistant .
docker run -p 7860:7860 -e AA_API_KEY=your-secret autocomplete-assistant
```

### 2. Package & share the Chrome extension

```bash
./scripts/package_extension.sh
```

This creates `dist/autocomplete-extension.zip` (or download from `/download/extension.zip`
on a live server, which pre-bakes that server's URL into `config.js` and `manifest.json`).
Users unzip it, load it via `chrome://extensions` → **Developer mode** → **Load unpacked**, and:
- Click **Enable on site** in the popup to grant per-site permission on any webpage (`textarea`, `text`/`search`/`email` `input`, `contenteditable`; password and payment fields are skipped).
- Optionally customize **API Endpoint → Server URL** (remote endpoints require `https://`; local `127.0.0.1`/`localhost` allows `http://`) and **API Key** in the extension popup.
- In unauthenticated public mode (`AA_ALLOW_REMOTE=1` without `AA_API_KEY`), `POST /settings` returns `403` so visitors cannot overwrite global defaults; per-request query controls still work.
- Toggle **Learn from my typing (local only)** for consent-based on-device personalization stored solely in `chrome.storage.local` (never sent to the API).

## Controls

| Control | Options | Effect |
|---|---|---|
| `topic` | `general`, `technology`, `food`, `phrase` | Boosts domain vocabulary or predicts from the phrase profile (`phrases.tsv.gz`) |
| `formality` | `formal`, `informal` | Switches between formal and informal n-gram corpora + style lexicon |
| `scope` | `current-only`, `include-next` | Completes current word only, or predicts next word / 2–5 word phrases |
| `presentation` | `popup`, `ghost` | Renders suggestions as a caret dropdown menu or inline ghost text |

Multi-word continuations (`2–5` words) in `general`/`technology`/`food` promote
only when corpus support is `>= 50` and `phrase_count / context_count >= 0.30`.

When you type part of a word, its ranking uses the words you already typed: the
multi-word n-gram counts conditioned on that context come first: candidates are
drawn from the words that actually follow the previous words, not from the global
top list, and global word frequency is only a small fallback. Debug output labels
these suggestions
`context:ngram:N` (N is 2–5); with no matching context they stay labelled `trie`.
Context coverage comes from 258,200 web bigrams from Peter Norvig's Google Web
Trillion Word Corpus sample, log-scaled into the order-2 tables alongside the
Wikipedia/subtitle counts that still control formality. See `NOTICE.md`.
With `scope=current-only`, completion stays purely global-frequency based.

## CLI, Testing & Linting

```bash
python main.py demo
python main.py check
python main.py query app -k 5

pip install -e ".[dev,build]"
ruff check .
node --check editor/editor.js extension/config.js extension/personalizer.js extension/smart-client.js extension/popup.js extension/content.js extension/background.js extension/theme-init.js
pytest tests -v
```

All tests live in [`tests/`](tests/). Two checks were removed as unnecessary: the
slow byte-identical dataset rebuild (up to 15 minutes), and the legacy
`generate_dataset` immutability assertion for the old MD5 generator. The bundled
data is still verified by the SHA-256 manifest in `data/generated/manifest.json`
through `tests/test_data.py`. Context-aware ranking is covered by
`tests/test_continuation.py::test_prefix_ranking_uses_context`.

## Notices

All data sources, licenses, and attributions are recorded in [NOTICE.md](NOTICE.md).
Product scope is frozen in [PRODUCT.md](PRODUCT.md).
