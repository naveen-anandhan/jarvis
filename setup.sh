#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$DIR/.venv"
MODEL_DIR="$DIR/models/vosk-model-small-en-us-0.15"
ZIP_PATH="$DIR/models/vosk-small.zip"
URL="https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"

echo "=== Setting up Jarvis ==="

# 1. Create Python virtual environment if needed
if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "Creating virtual environment in $VENV_DIR..."
  python3 -m venv "$VENV_DIR"
fi

# 2. Install lightweight Python dependencies
echo "Installing Python packages..."
"$VENV_DIR/bin/pip" install --no-cache-dir -q --upgrade pip
"$VENV_DIR/bin/pip" install --no-cache-dir -q -r "$DIR/requirements.txt"

# 3. Download lightweight offline English Vosk model (~40 MB)
mkdir -p "$DIR/models"
if [ -d "$MODEL_DIR" ]; then
  echo "OK: Vosk offline model already exists at $MODEL_DIR"
else
  echo "Downloading lightweight offline English model (~40 MB)..."
  curl -L --fail --progress-bar "$URL" -o "$ZIP_PATH"
  python3 -m zipfile -e "$ZIP_PATH" "$DIR/models"
  rm -f "$ZIP_PATH"
  echo "OK: Extracted to $MODEL_DIR"
fi

# 4. System tool check
echo ""
echo "=== System Check ==="
check_cmd() {
  if command -v "$1" >/dev/null 2>&1; then
    echo "  OK: $1"
  else
    echo "  MISSING: $1  ($2)"
  fi
}
if command -v pw-record >/dev/null 2>&1; then
  echo "  OK: pw-record (mic capture)"
else
  check_cmd arecord "install alsa-utils or pipewire-bin"
fi
if command -v wpctl >/dev/null 2>&1; then
  echo "  OK: wpctl (volume control)"
else
  check_cmd amixer "install alsa-utils"
fi
check_cmd ffplay "install ffmpeg for neural Edge-TTS playback"
check_cmd spd-say "optional offline TTS fallback: install speech-dispatcher"
if command -v brightnessctl >/dev/null 2>&1; then
  echo "  OK: brightnessctl (laptop brightness)"
elif command -v ddcutil >/dev/null 2>&1; then
  echo "  OK: ddcutil (external monitor brightness)"
else
  echo "  INFO: Neither brightnessctl nor ddcutil found (install brightnessctl on laptops)"
fi
check_cmd ollama "optional local LLM for natural phrasing: https://ollama.com"

echo ""
echo "=== Ready! ==="
echo "  Voice mode:  $VENV_DIR/bin/python $DIR/jarvis.py"
echo "  Text mode:   $VENV_DIR/bin/python $DIR/jarvis.py --text"
