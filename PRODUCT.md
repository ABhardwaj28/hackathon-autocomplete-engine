# Product Spec — Autocomplete Writing Assistant

## What it is

A writing assistant for a normal person typing a normal document. It helps finish the word currently being typed and, optionally, the next word(s). It runs as a **Chrome MV3 extension** backed by a **Python FastAPI service** (local `127.0.0.1` by default, or self-hosted via Docker/cloud).

Local mode is **fully offline after install** with **no model download**. When configured with a remote API URL, user-consented personalization remains strictly local in browser storage.

## Who it is for

A person writing an ordinary document on a laptop who wants less typing and fewer interrupted thoughts.

## V1 scope

- Platform: **Chrome extension (MV3)** first. Other browsers later.
- Surface: a **bundled demo editor page**. Universal website support is future scope.
- Runtime: local Python service bound to `127.0.0.1`. No cloud, keys, accounts, database, or telemetry.
- Engine: bundled statistical word frequencies and n-gram counts only. No model download.
- Bundled local data budget: **<= 50 MB**.
- Typed text never leaves the laptop.

## User controls

The user can set four controls:

1. `topic`: `general` | `technology` | `food` | `phrase`
2. `formality`: `formal` | `informal`
3. `scope`: `current-only` | `include-next`
4. `presentation`: `popup` | `ghost`

## Include-next policy

- Default to exactly **one** next word.
- Promote to a **2–5 word continuation** only when both conditions hold:
  - the phrase occurs at least **50 times** in the bundled corpus; and
  - `phrase_count / context_count >= 0.30`.
- Show confidence/source only in debug output, not in the normal UI.
- Use a context window of the last **12 tokens** and n-grams up to **5**.

## Formality mechanism

Formal and informal are implemented as a heuristic in V1: separate n-gram counts from a formal corpus and an informal corpus, plus a small style lexicon. This is not true style transfer.

## Data sources

| Purpose | Source | License / constraint |
|---|---|---|
| Base word list | `dwyl/english-words` (`words_alpha.txt`) | Unlicense / public domain |
| Word frequencies | `wordfreq` 3.1.1, called from Python at build time | Apache-2.0 code; CC-BY-SA 4.0 data; attribute; do not export to CSV |
| Formal n-grams | Small curated Project Gutenberg subset | Public domain in US; attribute by courtesy |
| Informal n-grams | Small OpenSubtitles-derived sample | Attribution required |
| Technology vocabulary | MDN content + Stack Exchange tag counts | MDN CC-BY-SA 2.5 prose / CC0–MIT code; Stack Exchange CC BY-SA 4.0 with strict attribution |
| Food vocabulary | Small Wikipedia food/cooking subset | CC BY-SA; attribution required |
| Phrase fixture | Kaggle `krishnadubeyyy/autocomplete-keywords-10-english-markets` | CC BY 4.0; attribution required |

All sources and licenses will be recorded in `NOTICE.md` during Phase 1. That file does not exist yet.

The Kaggle dataset `zq1200/google-autocomplete-data-for-dataset` is **not** used as core data: it is tiny, single-topic, and scraped from Google.

## Non-goals / future scope

### V2 — Approved (Items 1, 2, 3 + Public API/Extension)
- **Item 1 (On-device personalization):** Opt-in, consent-based local learning stored strictly in browser `chrome.storage.local` (with clear/reset); learned words and transitions are never sent to the server.
- **Item 2 (Universal site support):** Chrome MV3 extension uses `optional_host_permissions` (`http://*/*`, `https://*/*`) + `activeTab` + `scripting` with per-site user activation; supports `<textarea>`, `<input type="text|search|email">`, and `contenteditable`, while excluding password and sensitive fields.
- **Item 3 (Phrase mode profile):** `topic` adds `phrase` (`general` | `technology` | `food` | `phrase`) backed by `phrases.tsv.gz`.
- **Public API / extension distribution:** `server.py` supports env-configured bind host/port, CORS origins, optional `AA_API_KEY`, and rate limiting (keeping `127.0.0.1:8765` as local default), plus `Dockerfile`, `render.yaml`, and extension zip packaging.
- **Excluded:** iPhone and Android keyboard extensions (Item 4) remain future scope.

### V3 — Approved (Landing Page)
- Landing page served at `/` with live Writing Pad, `/download/extension.zip`, and `/suggest` API quickstart.

### Never in V1
- Model download, cloud API, accounts, auth, database, keys, telemetry, arbitrary URL crawling, universal site injection, mobile keyboards, landing page.

## Phases

- **Phase 0:** This document — scope freeze.
- **Phase 1:** Data pipeline + `NOTICE.md` + reproducibility and size checks.
- **Phase 2:** Engine refactor — n-gram continuation, domain profiles, controls, metrics.
- **Phase 3:** Local FastAPI service on `127.0.0.1`.
- **Phase 4:** Chrome MV3 extension with bundled demo editor.
- **Phase 5:** Packaging, CI, install script, README.
- **Phase 6:** Ship V1 with clean-machine verification and final code-review.

Pause after each phase for approval. Commit at the end of each phase.

## Acceptance

- Phase 1: rebuild byte-identical; `NOTICE.md` covers every source; data <= 50 MB.
- Phase 2: existing 8 tests pass; one-word default verified; multi-word only above threshold.
- Phase 3: `/suggest` returns the correct shape; service binds only to localhost.
- Phase 4: extension works in the demo editor; all four controls work; both presentations work.
- Phase 5: clean-machine setup works; CI passes.
- Phase 6: documented, repeatable install and demo.
