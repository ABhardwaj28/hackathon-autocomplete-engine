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

"$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || {
  echo "Python >= 3.11 is required." >&2
  exit 1
}

if [[ ! -d "$VENV_DIR" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install --quiet -e "$ROOT_DIR"
"$VENV_DIR/bin/python" "$ROOT_DIR/main.py" check

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  echo "Install check complete (.venv ready)."
  exit 0
fi

echo "Starting local service on http://${HOST}:${PORT} ..."
"$VENV_DIR/bin/python" "$ROOT_DIR/server.py" &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT

READY=0
for _ in $(seq 1 40); do
  if curl --noproxy "*" -sf "http://${HOST}:${PORT}/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.25
done

if [[ "$READY" -ne 1 ]]; then
  echo "Local service failed to start on http://${HOST}:${PORT}" >&2
  exit 1
fi

echo ""
echo "Local service is running at http://${HOST}:${PORT}/"
echo "Unpacked Chrome MV3 extension path: $ROOT_DIR/extension"
echo "If Chrome does not auto-load the extension, open chrome://extensions,"
echo "enable Developer mode, click 'Load unpacked', and select that folder."
echo ""
echo "Press Ctrl+C to stop the local service."

if [[ -d "/Applications/Google Chrome.app" ]]; then
  open -na "Google Chrome" --args \
    --user-data-dir="$VENV_DIR/chrome-profile" \
    --load-extension="$ROOT_DIR/extension" \
    "http://${HOST}:${PORT}/" >/dev/null 2>&1 || true
elif command -v google-chrome >/dev/null 2>&1; then
  google-chrome \
    --user-data-dir="$VENV_DIR/chrome-profile" \
    --load-extension="$ROOT_DIR/extension" \
    "http://${HOST}:${PORT}/" >/dev/null 2>&1 &
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open "http://${HOST}:${PORT}/" >/dev/null 2>&1 || true
fi

wait "$SERVER_PID"
