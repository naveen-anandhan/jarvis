"""Configuration for Jarvis voice assistant."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = BASE_DIR / "models" / "vosk-model-small-en-us-0.15"
VOSK_MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"

# Wake word phrases (lowercased)
WAKE_PHRASES = (
    "hey jarvis",
    "hi jarvis",
    "ok jarvis",
    "okay jarvis",
    "hello jarvis",
    "yo jarvis",
)

# Audio capture settings
SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_BYTES = 8000  # 0.25s of 16kHz 16-bit mono PCM (2 bytes/sample)
COMMAND_MAX_SECONDS = 8.0
SILENCE_SECONDS = 1.6
SILENCE_RMS_THRESHOLD = 350  # 16-bit PCM amplitude threshold

# Optional online STT boost for commands only (wake word stays 100% offline).
# Uses SpeechRecognition's free Google Web Speech endpoint when True.
USE_ONLINE_STT = False

# Text-to-Speech (free neural voice via edge-tts, with offline spd-say fallback)
TTS_VOICE = "en-GB-RyanNeural"
TTS_RATE = "+5%"
ENABLE_TTS = True

# Local LLM (uses Ollama already installed on this machine)
OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "llama3.2:latest"
OLLAMA_TIMEOUT = 60

# Safety: commands matching these patterns are blocked completely
BLOCKED_COMMAND_PATTERNS = (
    r"\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+/\s*$",
    r"\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+/\*",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r":\(\)\s*\{\s*:\|:&\s*\};:",
    r">\s*/dev/sd[a-z]",
    r"\bchmod\s+-R\s+777\s+/\s*$",
)

# Safety: commands matching these patterns require confirmation before running
CONFIRM_COMMAND_PATTERNS = (
    r"\brm\s+",
    r"\bsudo\b",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bpoweroff\b",
    r"\bkill\b",
    r"\bkillall\b",
    r"\bpkill\b",
    r"\bapt\s+(remove|purge|autoremove)\b",
    r"\bmv\s+.*\s+/dev/null",
    r"\bsystemctl\s+(stop|disable|restart|poweroff|reboot)\b",
)

COMMAND_TIMEOUT = 15

