# Autocomplete Writing Assistant (V1)

An offline desktop writing assistant backed by a deterministic trie word index,
statistical n-gram continuations, a local FastAPI service bound to `127.0.0.1`,
and a Chrome Manifest V3 extension for the bundled demo editor.

- **Offline after install:** no model downloads, no cloud APIs, no keys, no telemetry.
- **Local-only:** typed text stays on your laptop (`127.0.0.1:8765`).
- **Compact data:** all bundled data is under 12 MB (50 MB budget).

## Quick Install & Run

```bash
./install.sh
```

`install.sh` sets up `.venv`, installs pinned runtime dependencies, verifies the
bundled dataset checksums (`python main.py check`), starts the local service on
`http://127.0.0.1:8765`, and opens the Writing Pad demo editor.

### Load the Chrome Extension (MV3)

1. Open `chrome://extensions` in Chrome and enable **Developer mode**.
2. Click **Load unpacked** and select the [`extension/`](extension) folder.
3. Open `http://127.0.0.1:8765/` and start typing.
   - Use **ArrowUp / ArrowDown** to cycle suggestions, **Tab** to accept, **Esc** to dismiss.
   - Click the extension toolbar icon to change `topic`, `formality`, `scope`, `presentation`, or toggle debug confidence/source display.

## Manual Setup & Commands

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Start the local FastAPI service (127.0.0.1:8765)
python server.py

# CLI engine demo, parity check, and prefix query
python main.py demo
python main.py check
python main.py query app -k 5
```

## Controls

| Control | Options | Effect |
|---|---|---|
| `topic` | `general`, `technology`, `food` | Boosts domain vocabulary from bundled tech/food term files |
| `formality` | `formal`, `informal` | Switches between formal and informal n-gram corpora + style lexicon |
| `scope` | `current-only`, `include-next` | Completes current word only, or predicts next word / 2–5 word phrases |
| `presentation` | `popup`, `ghost` | Renders suggestions as a caret dropdown menu or inline ghost text |

Multi-word continuations (`2–5` words) only promote when corpus support is `>= 50`
occurrences and `phrase_count / context_count >= 0.30`.

## Testing & Linting

```bash
pip install -e ".[dev]"
ruff check .
node --check editor/editor.js extension/popup.js extension/content.js
pytest -v
```

To also run the byte-identical dataset rebuild test (`tests/test_data.py`),
install build dependencies (`pip install -e ".[build]"` or `wordfreq==3.1.1`).

## Files

- `autocomplete.py` — `TrieIndex` with per-node top-`k` cache and brute-force benchmark
- `continuation.py` — `DomainProfile`, `ProfileRegistry`, `NgramContinuation`, `WritingAssistant`
- `server.py` — Local FastAPI service (`/health`, `/settings`, `/suggest`, demo editor)
- `editor/` — Bundled plain HTML/CSS/JS Writing Pad
- `extension/` — Chrome MV3 extension (`manifest.json`, popup controls, content script)
- `main.py` — CLI (`demo`, `check`, `query`)
- `scripts/build_data.py` — Deterministic dataset builder using `data/pinned/`
- `PRODUCT.md` — V1 scope and phase contract
- `NOTICE.md` — Data source attributions and licenses
