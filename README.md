# Jarvis — Free Local Voice Assistant for Linux

A lightweight, **\$0** voice assistant for Ubuntu/Linux (PipeWire + GNOME/Wayland compatible).

- **Wake word & STT:** Offline `vosk` (~40 MB model, listens locally with zero cloud traffic while idle)
- **Voice (TTS):** Free neural voice via `edge-tts` (`en-GB-RyanNeural`), with offline `spd-say` fallback
- **Brain:** Instant local rule router + optional local **Ollama** (`llama3.2:latest`) for natural phrasing & questions
- **Audio I/O:** PipeWire (`pw-record`, `wpctl`, `ffplay`) with ALSA fallback (`arecord`, `amixer`)

## Setup on a New Linux Laptop

```bash
git clone https://github.com/naveen-anandhan/jarvis.git
cd jarvis
chmod +x setup.sh jarvis.py
./setup.sh
```

`setup.sh` creates `.venv`, installs the lightweight Python packages, downloads the offline Vosk English model (~40 MB), and checks your audio/brightness/Ollama tools.

*(Optional)* For open-ended natural commands and questions, install Ollama and pull `llama3.2`:
```bash
ollama pull llama3.2:latest
ollama serve
```

## Usage

### Voice mode ("Hey Jarvis")
```bash
.venv/bin/python jarvis.py
```
Optional flags:
- `--online-stt` — Uses free Google Web Speech for higher command accuracy (wake word stays 100% offline).
- `--no-tts` — Text output only (no spoken replies).

### Text mode (no microphone required)
```bash
.venv/bin/python jarvis.py --text
```

### Single command mode
```bash
.venv/bin/python jarvis.py --once "what time is it"
```

## Example Commands

- **Apps:** *"Hey Jarvis, open Chrome"* / *"open VS Code"* / *"open terminal"* / *"open files"* / *"open calculator"*
- **Volume:** *"volume up"* / *"volume down"* / *"set volume to 50"* / *"mute"* / *"unmute"*
- **Brightness:** *"set brightness to 70"* / *"brightness up"* / *"dim the screen"*
  - Laptops: `sudo apt install brightnessctl`
  - External monitors (DDC/CI): `sudo apt install ddcutil`
- **Web search:** *"search for Python tutorials"* / *"YouTube lo-fi music"* / *"open github.com"*
- **Files:** *"list files on desktop"* / *"find resume"* / *"open downloads"*
- **Commands:** *"run command ls"* / *"run command whoami"* / *"system status"*
  - Risky commands (`rm`, `sudo`, `shutdown`, `reboot`, etc.) always ask for confirmation first.
  - Catastrophic commands (`rm -rf /`, `mkfs`, `dd`) are blocked completely.
- **Stop:** *"Hey Jarvis, stop Jarvis"* or press `Ctrl+C`.

## Quick Troubleshooting

- **Can't hear Jarvis?** Check your speaker volume or run `.venv/bin/python jarvis.py --once "set volume to 50"`.
- **Neural voice silent?** Make sure `ffmpeg` (`ffplay`) is installed (`sudo apt install ffmpeg`). Otherwise Jarvis falls back to `spd-say`.
- **Brightness doesn't work?** Install `brightnessctl` on laptops (`sudo apt install brightnessctl`).
