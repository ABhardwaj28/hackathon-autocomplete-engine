#!/usr/bin/env bash
set -euo pipefail

# Push this repository to a Hugging Face Docker Space.
# Usage: ./scripts/deploy_hf.sh <hf-username>/<space-name> [--dry-run]

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <hf-username>/<space-name> [--dry-run]" >&2
  exit 1
fi

SPACE="$1"
DRY_RUN="${2:-}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

git -C "$ROOT_DIR" archive HEAD | tar -x -C "$TMP_DIR"

python3 - "$TMP_DIR/README.md" << 'PY'
import sys
from pathlib import Path

readme = Path(sys.argv[1])
header = """---
title: Autocomplete Writing Assistant
emoji: "✍️"
colorFrom: green
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

"""
readme.write_text(header + readme.read_text(encoding="utf-8"), encoding="utf-8")
PY

if [[ "$DRY_RUN" == "--dry-run" ]]; then
  echo "Prepared Hugging Face Space bundle in $TMP_DIR (dry-run)."
  head -n 10 "$TMP_DIR/README.md"
  exit 0
fi

git -C "$TMP_DIR" init -b main
git -C "$TMP_DIR" add -A
git -C "$TMP_DIR" commit -m "Deploy Autocomplete Writing Assistant to Hugging Face Spaces"
git -C "$TMP_DIR" push --force "https://huggingface.co/spaces/${SPACE}" main

echo "Deployed! Visit: https://huggingface.co/spaces/${SPACE}"
