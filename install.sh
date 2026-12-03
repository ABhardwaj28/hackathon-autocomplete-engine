#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_DIR="$ROOT_DIR/.venv"
HOST="127.0.0.1"
PORT="8765"
CHECK_ONLY=0

if [[ "${1:-}" == "--check-only" ]]; then
  CHECK_ONLY=1
fi

if [[ ! -d "$VENV_DIR" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install --quiet -r "$ROOT_DIR/requirements.txt"
"$VENV_DIR/bin/python" "$ROOT_DIR/main.py" check

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  echo "Install check complete (.venv ready)."
  exit 0
fi

echo "Starting local service on http://${HOST}:${PORT} ..."
"$VENV_DIR/bin/python" "$ROOT_DIR/server.py" &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT

for _ in $(seq 1 40); do
  if curl --noproxy "*" -sf "http://${HOST}:${PORT}/health" >/dev/null 2>&1; then
    break
  fi
  sleep 0.25
done

if ! curl --noproxy "*" -sf "http://${HOST}:${PORT}/health" >/dev/null 2>&1; then
  echo "Local service failed to start on http://${HOST}:${PORT}" >&2
  exit 1
fi

echo ""
echo "Local service is running at http://${HOST}:${PORT}/"
echo "Load the Chrome MV3 extension:"
echo "  1. Open chrome://extensions in Chrome and enable Developer mode."
echo "  2. Click 'Load unpacked' and select: $ROOT_DIR/extension"
echo "  3. Open http://${HOST}:${PORT}/ in Chrome to use the Writing Pad."
echo ""
echo "Press Ctrl+C to stop the local service."

if command -v open >/dev/null 2>&1; then
  open "http://${HOST}:${PORT}/" >/dev/null 2>&1 || true
fi

wait "$SERVER_PID"
