#!/bin/bash
# LM Studio setup: PATH configuration
set -e

LMSTUDIO_BIN="$HOME/.lmstudio/bin"
BASHRC="$HOME/.bashrc"
EXPORT_LINE="export PATH=\"\$PATH:$LMSTUDIO_BIN\""

if grep -qF "$LMSTUDIO_BIN" "$BASHRC" 2>/dev/null; then
  echo "[INFO]  LM Studio PATH already in $BASHRC"
else
  echo "" >> "$BASHRC"
  echo "# LM Studio CLI" >> "$BASHRC"
  echo "$EXPORT_LINE" >> "$BASHRC"
  echo "[INFO]  Added LM Studio PATH to $BASHRC"
fi

echo ""
echo "LM Studio setup complete."
echo "Run 'source ~/.bashrc' or open a new terminal to apply PATH."
echo ""
echo "Install LM Studio (ARM64):"
echo "  Download from https://lmstudio.ai/ and run the installer."
echo ""
echo "Re-download models (~180 GB total):"
echo "  lms get mmnga-o/llm-jp-4-32b-a3b-thinking-gguf"
echo "  lms get lmstudio-community/LFM2.5-1.2B-Instruct-GGUF"
echo "  lms get lmstudio-community/gemma-4-26B-A4B-it-GGUF"
echo "  lms get lmstudio-community/gpt-oss-120b-GGUF"
echo "  lms get lmstudio-community/NVIDIA-Nemotron-3-Super-120B-A12B-GGUF"
