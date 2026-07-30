#!/bin/bash
# Whisper HTTP server for VS Code whisper-assistant extension
# Requires: run ./whisper/install.sh first

set -e

PORT="${PORT:-4444}"
WHISPER_MODEL="${WHISPER_MODEL:-large-v3-turbo}"
WHISPER_DEVICE="${WHISPER_DEVICE:-cpu}"
VENV="$HOME/.local/share/whisper-server/venv"

if [ ! -f "$VENV/bin/python3" ]; then
  echo "[ERROR] venv not found. Run: ./setup.sh --whisper"
  exit 1
fi

export PORT="$PORT"
export WHISPER_MODEL="$WHISPER_MODEL"
export WHISPER_DEVICE="$WHISPER_DEVICE"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# server.py is installed alongside this script as whisper-server.py
SERVER_PY="$SCRIPT_DIR/whisper-server.py"
[ -f "$SERVER_PY" ] || SERVER_PY="$SCRIPT_DIR/server.py"
exec "$VENV/bin/python3" "$SERVER_PY"
