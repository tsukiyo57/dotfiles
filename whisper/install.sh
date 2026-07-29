#!/bin/bash
# Install Whisper HTTP server into a dedicated venv
set -e

VENV="$HOME/.local/share/whisper-server/venv"

echo "Creating venv at $VENV ..."
python3 -m venv "$VENV"

echo "Installing openai-whisper and flask..."
"$VENV/bin/pip" install openai-whisper flask

echo ""
echo "Done. Run the server with: whisper-server"
echo "Model: large-v3-turbo (cached at ~/.cache/whisper/)"
echo "VS Code extension connects to: http://localhost:4444"
