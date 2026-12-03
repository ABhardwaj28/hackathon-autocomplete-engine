#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
OUT_ZIP="$DIST_DIR/autocomplete-extension.zip"

mkdir -p "$DIST_DIR"
rm -f "$OUT_ZIP"

(
  cd "$ROOT_DIR/extension"
  zip -rq "$OUT_ZIP" . -x "*.DS_Store"
)

echo "Packaged Chrome extension: $OUT_ZIP"
ls -lh "$OUT_ZIP"
