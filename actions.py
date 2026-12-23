"""System control actions for Jarvis: apps, volume, brightness, web, files, commands."""

from __future__ import annotations

import configparser
import datetime
import os
import re
import shutil
import subprocess
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import config


@dataclass
class ActionResult:
    ok: bool
    message: str
    needs_confirmation: bool = False
    pending_command: Optional[str] = None


# ---------------------------------------------------------------------------
# App launching
# ---------------------------------------------------------------------------

APP_ALIASES: dict[str, list[str]] = {
    "chrome": ["google-chrome", "com.google.Chrome", "chromium"],
    "google chrome": ["google-chrome", "com.google.Chrome"],
    "browser": ["google-chrome", "com.google.Chrome", "firefox", "microsoft-edge"],
    "edge": ["com.microsoft.Edge", "microsoft-edge"],
    "microsoft edge": ["com.microsoft.Edge", "microsoft-edge"],
    "firefox": ["firefox"],
    "vscode": ["com.microsoft.VSCode", "code"],
    "vs code": ["com.microsoft.VSCode", "code"],
    "code": ["com.microsoft.VSCode", "code"],
    "visual studio code": ["com.microsoft.VSCode", "code"],
    "terminal": ["ptyxis", "gnome-terminal", "konsole", "xterm"],
    "files": ["nautilus", "org.gnome.Nautilus"],
    "file manager": ["nautilus", "org.gnome.Nautilus"],
    "calculator": ["gnome-calculator", "org.gnome.Calculator"],
    "settings": ["gnome-control-center"],
    "system monitor": ["gnome-system-monitor"],
    "text editor": ["gnome-text-editor", "gedit"],
    "github desktop": ["github-desktop"],
    "github": ["github-desktop"],
    "docker": ["docker-desktop"],
    "docker desktop": ["docker-desktop"],
}


def _find_desktop_entries() -> dict[str, str]:
    """Map lowercased desktop app names to their desktop IDs."""
    entries: dict[str, str] = {}
    dirs = [
        Path.home() / ".local" / "share" / "applications",
        Path("/usr/share/applications"),
        Path("/var/lib/snapd/desktop/applications"),
    ]
    for directory in dirs:
        if not directory.is_dir():
            continue
        for desktop_file in directory.glob("*.desktop"):
            desktop_id = desktop_file.stem
            entries.setdefault(desktop_id.lower(), desktop_id)
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read(desktop_file, encoding="utf-8")
                if cp.has_section("Desktop Entry"):
                    if cp.getboolean("Desktop Entry", "NoDisplay", fallback=False):
                        continue
                    name = cp.get("Desktop Entry", "Name", fallback="").strip()
                    if name:
                        entries[name.lower()] = desktop_id
            except Exception:
                continue
    return entries


def _spawn_detached(cmd: list[str]) -> None:
    subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def open_app(app_name: str) -> ActionResult:
    cleaned = app_name.strip().lower()
    if not cleaned:
        return ActionResult(False, "Which app would you like me to open?")

    # 1. Check aliases first
    candidates = APP_ALIASES.get(cleaned, [])
    for candidate in candidates:
        exe = shutil.which(candidate)
        if exe:
            _spawn_detached([exe])
            return ActionResult(True, f"Opening {app_name}.")
        if shutil.which("gtk-launch"):
            # Verify desktop file exists before launching
            for base in (
                Path("/usr/share/applications"),
                Path.home() / ".local/share/applications",
            ):
                if (base / f"{candidate}.desktop").exists():
                    _spawn_detached(["gtk-launch", candidate])
                    return ActionResult(True, f"Opening {app_name}.")

    # 2. Check direct executable on PATH
    direct_exe = shutil.which(cleaned.replace(" ", "-")) or shutil.which(cleaned)
    if direct_exe:
        _spawn_detached([direct_exe])
        return ActionResult(True, f"Opening {app_name}.")

    # 3. Search .desktop entries by exact or substring match
    entries = _find_desktop_entries()
    match_id = entries.get(cleaned)
    if not match_id:
        for name, desktop_id in entries.items():
            if cleaned in name:
                match_id = desktop_id
                break
    if match_id and shutil.which("gtk-launch"):
        _spawn_detached(["gtk-launch", match_id])
        return ActionResult(True, f"Opening {app_name}.")

    return ActionResult(False, f"I couldn't find an app called {app_name}.")


# ---------------------------------------------------------------------------
# Volume control (PipeWire wpctl primary, amixer fallback)
# ---------------------------------------------------------------------------

def get_volume() -> ActionResult:
    if shutil.which("wpctl"):
        proc = subprocess.run(
            ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            match = re.search(r"([0-9.]+)", proc.stdout)
            if match:
                pct = round(float(match.group(1)) * 100)
                muted = "MUTED" in proc.stdout.upper()
                state = " and muted" if muted else ""
                return ActionResult(True, f"Volume is at {pct} percent{state}.")
    return ActionResult(False, "I couldn't read the current volume.")


def set_volume(percent: int) -> ActionResult:
    pct = max(0, min(100, int(percent)))
    if shutil.which("wpctl"):
        proc = subprocess.run(
            ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{pct}%"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            # Unmute automatically when user sets a positive volume
            if pct > 0:
                subprocess.run(
                    ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"],
                    capture_output=True,
                    timeout=5,
                )
            return ActionResult(True, f"Volume set to {pct} percent.")
    if shutil.which("amixer"):
        proc = subprocess.run(
            ["amixer", "-q", "sset", "Master", f"{pct}%"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return ActionResult(True, f"Volume set to {pct} percent.")
    return ActionResult(False, "No supported volume control tool was found.")


def change_volume(delta: int) -> ActionResult:
    delta = int(delta)
    if shutil.which("wpctl"):
        # Compute clamped target from current volume
        proc = subprocess.run(
            ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            match = re.search(r"([0-9.]+)", proc.stdout)
            if match:
                current = round(float(match.group(1)) * 100)
                return set_volume(current + delta)
        sign = "+" if delta >= 0 else "-"
        step = abs(delta)
        proc = subprocess.run(
            ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{step}%{sign}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return ActionResult(True, f"Adjusted volume by {delta} percent.")
    return ActionResult(False, "Could not adjust volume.")


def set_mute(muted: Optional[bool]) -> ActionResult:
    if shutil.which("wpctl"):
        arg = "toggle" if muted is None else ("1" if muted else "0")
        proc = subprocess.run(
            ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", arg],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            if muted is True:
                return ActionResult(True, "Audio muted.")
            if muted is False:
                return ActionResult(True, "Audio unmuted.")
            return ActionResult(True, "Toggled mute.")
    return ActionResult(False, "Could not change mute state.")


# ---------------------------------------------------------------------------
# Brightness control
# ---------------------------------------------------------------------------

def _get_ddc_brightness() -> Optional[int]:
    if not shutil.which("ddcutil"):
        return None
    try:
        proc = subprocess.run(
            ["ddcutil", "getvcp", "10", "--brief"],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode == 0:
            # Format: VCP 10 C 75 100
            parts = proc.stdout.strip().split()
            if len(parts) >= 4:
                return int(parts[3])
    except Exception:
        pass
    return None


def set_brightness(percent: int) -> ActionResult:
    pct = max(5, min(100, int(percent)))

    # 1. Laptop backlight via brightnessctl
    if shutil.which("brightnessctl"):
        proc = subprocess.run(
            ["brightnessctl", "set", f"{pct}%"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return ActionResult(True, f"Brightness set to {pct} percent.")

    # 2. External HDMI/DisplayPort monitor via ddcutil
    if shutil.which("ddcutil"):
        proc = subprocess.run(
            ["ddcutil", "setvcp", "10", str(pct)],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode == 0:
            return ActionResult(True, f"Monitor brightness set to {pct} percent.")
        return ActionResult(
            False,
            "ddcutil is installed, but couldn't talk to your monitor. Check DDC/CI settings or i2c permissions.",
        )

    # 3. GNOME DBus brightness (works on laptops / supported displays)
    if shutil.which("gdbus"):
        proc = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.gnome.SettingsDaemon.Power",
                "--object-path",
                "/org/gnome/SettingsDaemon/Power",
                "--method",
                "org.freedesktop.DBus.Properties.Set",
                "org.gnome.SettingsDaemon.Power.Screen",
                "Brightness",
                f"<int32 {pct}>",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return ActionResult(True, f"Brightness set to {pct} percent.")

    return ActionResult(
        False,
        "No backlight device found on this desktop HDMI monitor. Install ddcutil with: sudo apt install ddcutil",
    )


def change_brightness(delta: int) -> ActionResult:
    delta = int(delta)
    if shutil.which("brightnessctl"):
        sign = "+" if delta >= 0 else "-"
        step = abs(delta)
        arg = f"{step}%{sign}" if sign == "+" else f"{step}%-"
        proc = subprocess.run(
            ["brightnessctl", "set", arg],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return ActionResult(True, f"Adjusted brightness by {delta} percent.")

    current = _get_ddc_brightness()
    if current is not None:
        return set_brightness(current + delta)

    return ActionResult(
        False,
        "Brightness control needs ddcutil on a desktop HDMI monitor. Install it with: sudo apt install ddcutil",
    )


# ---------------------------------------------------------------------------
# Web search & URLs
# ---------------------------------------------------------------------------

def web_search(query: str, engine: str = "google") -> ActionResult:
    query = query.strip()
    if not query:
        return ActionResult(False, "What would you like me to search for?")
    encoded = urllib.parse.quote_plus(query)
    if engine == "youtube":
        url = f"https://www.youtube.com/results?search_query={encoded}"
        label = f"Searching YouTube for {query}."
    else:
        url = f"https://www.google.com/search?q={encoded}"
        label = f"Searching the web for {query}."
    try:
        webbrowser.open(url)
        return ActionResult(True, label)
    except Exception:
        if shutil.which("xdg-open"):
            _spawn_detached(["xdg-open", url])
            return ActionResult(True, label)
        return ActionResult(False, "I couldn't open a browser to search.")


def open_url(url: str) -> ActionResult:
    url = url.strip()
    if not url:
        return ActionResult(False, "Which website should I open?")
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    try:
        webbrowser.open(url)
        return ActionResult(True, f"Opening {url}.")
    except Exception:
        if shutil.which("xdg-open"):
            _spawn_detached(["xdg-open", url])
            return ActionResult(True, f"Opening {url}.")
        return ActionResult(False, f"Couldn't open {url}.")


# ---------------------------------------------------------------------------
# File operations (safe, home-directory scoped)
# ---------------------------------------------------------------------------

FOLDER_ALIASES: dict[str, Path] = {
    "home": Path.home(),
    "desktop": Path.home() / "Desktop",
    "downloads": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "pictures": Path.home() / "Pictures",
    "videos": Path.home() / "Videos",
    "music": Path.home() / "Music",
    "jarvis": config.BASE_DIR,
}

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".cache", "snap"}


def _resolve_folder(name: str) -> Optional[Path]:
    key = name.strip().lower()
    if key in FOLDER_ALIASES:
        path = FOLDER_ALIASES[key]
        return path if path.exists() else None
    candidate = Path(name).expanduser()
    if candidate.exists():
        return candidate
    return None


def find_files(query: str, max_results: int = 8) -> ActionResult:
    query = query.strip().lower()
    if not query:
        return ActionResult(False, "What file name should I search for?")
    matches: list[Path] = []
    home = Path.home()
    for root, dirs, files in os.walk(home):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        depth = len(Path(root).relative_to(home).parts)
        if depth > 4:
            dirs[:] = []
            continue
        for entry in files + dirs:
            if query in entry.lower():
                matches.append(Path(root) / entry)
                if len(matches) >= max_results:
                    break
        if len(matches) >= max_results:
            break

    if not matches:
        return ActionResult(False, f"I didn't find any files matching {query}.")

    summary = ", ".join(m.name for m in matches[:4])
    lines = "\n".join(f"  - {m}" for m in matches)
    more = f" and {len(matches) - 4} more" if len(matches) > 4 else ""
    return ActionResult(True, f"Found {len(matches)} matches: {summary}{more}.\n{lines}")


def open_path(target: str) -> ActionResult:
    folder = _resolve_folder(target)
    if folder is not None:
        _spawn_detached(["xdg-open", str(folder)])
        return ActionResult(True, f"Opening {folder.name}.")

    # Fallback: search by name and open first match
    query = target.strip().lower()
    home = Path.home()
    for root, dirs, files in os.walk(home):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        if len(Path(root).relative_to(home).parts) > 4:
            dirs[:] = []
            continue
        for entry in files + dirs:
            if query in entry.lower():
                found = Path(root) / entry
                _spawn_detached(["xdg-open", str(found)])
                return ActionResult(True, f"Opening {found.name}.")
    return ActionResult(False, f"I couldn't find a file or folder called {target}.")


def list_files(folder_name: str = "desktop") -> ActionResult:
    folder = _resolve_folder(folder_name)
    if folder is None or not folder.is_dir():
        return ActionResult(False, f"I couldn't find the folder {folder_name}.")
    items = sorted(p.name for p in folder.iterdir() if not p.name.startswith("."))
    if not items:
        return ActionResult(True, f"Your {folder.name} folder is empty.")
    shown = ", ".join(items[:10])
    extra = f" and {len(items) - 10} more" if len(items) > 10 else ""
    return ActionResult(True, f"In {folder.name}: {shown}{extra}.")


def create_note(filename: str, content: str) -> ActionResult:
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", filename.strip()) or "note.txt"
    if not safe_name.endswith((".txt", ".md")):
        safe_name += ".txt"
    notes_dir = Path.home() / "Documents"
    notes_dir.mkdir(parents=True, exist_ok=True)
    target = notes_dir / safe_name
    if target.exists():
        return ActionResult(False, f"{safe_name} already exists in Documents.")
    target.write_text(content + "\n", encoding="utf-8")
    return ActionResult(True, f"Saved note to {target}.")


# ---------------------------------------------------------------------------
# Shell command runner (with safety checks)
# ---------------------------------------------------------------------------

def _is_blocked(command: str) -> bool:
    return any(re.search(pat, command, re.IGNORECASE) for pat in config.BLOCKED_COMMAND_PATTERNS)


def _needs_confirmation(command: str) -> bool:
    return any(re.search(pat, command, re.IGNORECASE) for pat in config.CONFIRM_COMMAND_PATTERNS)


def run_command(command: str, confirmed: bool = False) -> ActionResult:
    command = command.strip()
    if not command:
        return ActionResult(False, "Which command should I run?")

    if _is_blocked(command):
        return ActionResult(False, f"I refused to run that dangerous command: {command}")

    if not confirmed and _needs_confirmation(command):
        return ActionResult(
            True,
            f"That command could make system changes: {command}. Say yes or confirm to run it.",
            needs_confirmation=True,
            pending_command=command,
        )

    try:
        proc = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=config.COMMAND_TIMEOUT,
            cwd=str(Path.home()),
        )
    except subprocess.TimeoutExpired:
        return ActionResult(False, f"Command timed out after {config.COMMAND_TIMEOUT} seconds.")
    except Exception as exc:
        return ActionResult(False, f"Failed to run command: {exc}")

    output = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode == 0:
        if not output:
            return ActionResult(True, "Command finished with no output.")
        short = output if len(output) <= 300 else output[:300] + "..."
        return ActionResult(True, f"Done. Output:\n{short}")
    else:
        reason = err or output or f"exit code {proc.returncode}"
        short = reason if len(reason) <= 250 else reason[:250] + "..."
        return ActionResult(False, f"Command failed: {short}")


# ---------------------------------------------------------------------------
# Quick system info helpers
# ---------------------------------------------------------------------------

def get_time() -> ActionResult:
    now = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
    return ActionResult(True, f"It's {now}.")


def get_date() -> ActionResult:
    today = datetime.datetime.now().strftime("%A, %B %d, %Y")
    return ActionResult(True, f"Today is {today}.")


def get_system_status() -> ActionResult:
    usage = shutil.disk_usage("/")
    free_gb = usage.free / (1024**3)
    mem_line = ""
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
        total = int(re.search(r"MemTotal:\s+(\d+)", meminfo).group(1)) / (1024**2)
        avail = int(re.search(r"MemAvailable:\s+(\d+)", meminfo).group(1)) / (1024**2)
        mem_line = f" RAM available: {avail:.1f} of {total:.1f} GB."
    except Exception:
        pass
    vol = get_volume().message
    return ActionResult(True, f"Disk free: {free_gb:.1f} GB.{mem_line} {vol}")


# Convenience dispatcher for structured LLM tool calls
def execute_tool(tool: str, args: dict) -> ActionResult:
    tool = (tool or "").strip().lower()
    args = args or {}
    if tool == "open_app":
        return open_app(str(args.get("app", "")))
    if tool == "set_volume":
        return set_volume(int(args.get("percent", 50)))
    if tool == "change_volume":
        return change_volume(int(args.get("delta", 10)))
    if tool == "get_volume":
        return get_volume()
    if tool == "mute":
        return set_mute(True)
    if tool == "unmute":
        return set_mute(False)
    if tool == "set_brightness":
        return set_brightness(int(args.get("percent", 70)))
    if tool == "change_brightness":
        return change_brightness(int(args.get("delta", 15)))
    if tool == "web_search":
        return web_search(str(args.get("query", "")), str(args.get("engine", "google")))
    if tool == "open_url":
        return open_url(str(args.get("url", "")))
    if tool == "find_files":
        return find_files(str(args.get("query", "")))
    if tool == "open_path":
        return open_path(str(args.get("target", "")))
    if tool == "list_files":
        return list_files(str(args.get("folder", "desktop")))
    if tool == "create_note":
        return create_note(str(args.get("filename", "note.txt")), str(args.get("content", "")))
    if tool == "run_command":
        return run_command(str(args.get("command", "")))
    if tool == "get_time":
        return get_time()
    if tool == "get_date":
        return get_date()
    if tool == "system_status":
        return get_system_status()
    return ActionResult(False, f"Unknown action: {tool}")
