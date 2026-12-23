"""Intent router: instant local rules + free local Ollama (llama3.2) fallback."""

from __future__ import annotations

import json
import re
from typing import Optional

import requests

import actions
import config

# Number words sometimes produced by offline Vosk STT (e.g., "set volume to fifty")
_WORD_NUMS = {
    "zero": 0, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
    "one hundred": 100, "half": 50, "max": 100, "full": 100, "minimum": 10,
}

SYSTEM_PROMPT = """You are Jarvis, a concise Linux desktop voice assistant.
Pick the best action for the user's request and respond ONLY with a single JSON object.

Available tools:
- {"tool": "open_app", "args": {"app": "<name>"}}
- {"tool": "set_volume", "args": {"percent": 0-100}} (only when user names a number/level)
- {"tool": "change_volume", "args": {"delta": -100 to 100}} (use for relative requests like too loud, quieter, louder, turn down, turn up; e.g. -15 or +15)
- {"tool": "get_volume", "args": {}}
- {"tool": "mute", "args": {}}
- {"tool": "unmute", "args": {}}
- {"tool": "set_brightness", "args": {"percent": 5-100}}
- {"tool": "change_brightness", "args": {"delta": -100 to 100}}
- {"tool": "web_search", "args": {"query": "<text>", "engine": "google|youtube"}}
- {"tool": "open_url", "args": {"url": "<domain or url>"}}
- {"tool": "find_files", "args": {"query": "<filename part>"}}
- {"tool": "open_path", "args": {"target": "<folder or file name>"}}
- {"tool": "list_files", "args": {"folder": "desktop|downloads|documents|home|pictures|videos|music"}}
- {"tool": "create_note", "args": {"filename": "<name.txt>", "content": "<text>"}}
- {"tool": "run_command", "args": {"command": "<safe bash command>"}}
- {"tool": "get_time", "args": {}}
- {"tool": "get_date", "args": {}}
- {"tool": "system_status", "args": {}}
- {"tool": "reply", "args": {"text": "<short spoken reply under 25 words>"}}

Output raw JSON only, no markdown fences."""


def _extract_percent(text: str) -> Optional[int]:
    m = re.search(r"\b(\d{1,3})\s*(?:%|percent)?\b", text)
    if m:
        return int(m.group(1))
    for word, val in _WORD_NUMS.items():
        if re.search(rf"\b{re.escape(word)}\b", text):
            return val
    return None


def _strip_leading_wake(text: str) -> str:
    low = text.strip()
    for phrase in config.WAKE_PHRASES:
        if low.lower().startswith(phrase):
            low = low[len(phrase) :].lstrip(" ,.:;")
            break
    return low.strip()


def _fast_route(text: str) -> Optional[actions.ActionResult]:
    """Zero-latency deterministic routing for common voice commands."""
    raw = _strip_leading_wake(text)
    low = raw.lower().strip(" .?!,")
    if not low:
        return None

    # --- Time / Date / Status ---
    if re.search(r"\b(what time|current time|time is it)\b", low):
        return actions.get_time()
    if re.search(r"\b(what date|today'?s date|what day is it)\b", low):
        return actions.get_date()
    if re.search(r"\b(system status|disk space|free space|free storage|storage|ram usage|memory usage|how much ram)\b", low):
        return actions.get_system_status()

    # --- Volume ---
    if re.search(r"\b(unmute)\b", low):
        return actions.set_mute(False)
    if re.search(r"\b(mute)\b", low) and "unmute" not in low:
        return actions.set_mute(True)
    if re.search(r"\b(what'?s the volume|current volume|get volume|check volume)\b", low):
        return actions.get_volume()
    if "volume" in low or "sound" in low:
        if re.search(r"\b(up|increase|raise|louder|turn up)\b", low):
            amt = _extract_percent(low) or 10
            return actions.change_volume(amt)
        if re.search(r"\b(down|decrease|lower|quieter|turn down)\b", low):
            amt = _extract_percent(low) or 10
            return actions.change_volume(-amt)
        pct = _extract_percent(low)
        if pct is not None:
            return actions.set_volume(pct)

    # --- Brightness ---
    if "brightness" in low or "screen" in low:
        if re.search(r"\b(up|increase|raise|brighter|turn up)\b", low):
            amt = _extract_percent(low) or 15
            return actions.change_brightness(amt)
        if re.search(r"\b(down|decrease|lower|dim|dimmer|turn down)\b", low):
            amt = _extract_percent(low) or 15
            return actions.change_brightness(-amt)
        if "brightness" in low:
            pct = _extract_percent(low)
            if pct is not None:
                return actions.set_brightness(pct)

    # --- Web search ---
    m = re.match(r"^(?:search\s+)?youtube\s+(?:for\s+)?(.+)$", low)
    if m:
        return actions.web_search(m.group(1), engine="youtube")
    m = re.match(r"^(?:search|google|look up|search the web for|search for)\s+(?:for\s+)?(.+)$", low)
    if m:
        query = re.sub(r"\s+on\s+youtube$", "", m.group(1))
        engine = "youtube" if m.group(1).endswith(" on youtube") else "google"
        return actions.web_search(query, engine=engine)

    # --- Run shell command ---
    m = re.match(r"^(?:run|execute)(?:\s+the)?(?:\s+command)?\s+(.+)$", raw, re.IGNORECASE)
    if m:
        return actions.run_command(m.group(1))

    # --- Files ---
    m = re.match(r"^(?:find|locate|search files? for)\s+(?:the\s+)?(?:file\s+)?(.+)$", low)
    if m:
        return actions.find_files(m.group(1))
    m = re.match(r"^(?:list|show)\s+(?:files\s+)?(?:in|on)\s+(?:my\s+)?(.+?)(?:\s+folder)?$", low)
    if m:
        return actions.list_files(m.group(1))

    # --- Open URL / folder / app ---
    m = re.match(r"^(?:open|launch|start)\s+(?:the\s+)?(.+)$", low)
    if m:
        target = m.group(1).strip()
        # Website domain like github.com or youtube.com
        if re.match(r"^[a-z0-9.-]+\.(com|org|net|io|dev|in|edu|gov|ai)(/.*)?$", target):
            return actions.open_url(target)
        # Known user folders
        if target in actions.FOLDER_ALIASES or target.rstrip("s") in actions.FOLDER_ALIASES:
            key = target if target in actions.FOLDER_ALIASES else target.rstrip("s")
            return actions.open_path(key)
        if target.startswith(("~/")):
            return actions.open_path(target)
        return actions.open_app(target)

    return None


def _ask_ollama(text: str) -> actions.ActionResult:
    """Ask local Ollama llama3.2 model to choose a tool or reply concisely."""
    payload = {
        "model": config.OLLAMA_MODEL,
        "stream": False,
        "format": "json",
        "keep_alive": "15m",
        "options": {"temperature": 0.1, "num_predict": 80},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
    }
    try:
        resp = requests.post(config.OLLAMA_URL, json=payload, timeout=config.OLLAMA_TIMEOUT)
        resp.raise_for_status()
        content = resp.json().get("message", {}).get("content", "").strip()
        data = json.loads(content)
    except requests.ConnectionError:
        return actions.ActionResult(
            False,
            "I didn't understand that command, and Ollama isn't running. Start it with: ollama serve",
        )
    except Exception as exc:
        return actions.ActionResult(False, f"Sorry, I couldn't process that ({exc}).")

    tool = str(data.get("tool", "reply")).strip().lower()
    args = data.get("args", {})
    if not isinstance(args, dict):
        args = {}

    if tool == "reply":
        return actions.ActionResult(True, str(args.get("text", "I'm not sure how to help with that.")))
    return actions.execute_tool(tool, args)


def handle_utterance(text: str) -> actions.ActionResult:
    """Route a user utterance via fast rules first, then local Ollama."""
    cleaned = _strip_leading_wake(text)
    if not cleaned:
        return actions.ActionResult(True, "Yes, I'm listening.")
    fast = _fast_route(cleaned)
    if fast is not None:
        return fast
    return _ask_ollama(cleaned)

