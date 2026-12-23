#!/usr/bin/env python3
"""Jarvis — Free local voice assistant for Linux."""

from __future__ import annotations

import argparse
import sys

import actions
import brain
import config
import speech


YES_WORDS = {"yes", "yeah", "yep", "confirm", "do it", "go ahead", "proceed", "run it"}


def _confirm_and_handle(
    utterance: str, pending_cmd: str | None, voice: speech.VoiceEngine | None = None
) -> str | None:
    """Process one utterance, handling pending command confirmation if active."""
    low = utterance.strip().lower().strip(".!?,")
    if pending_cmd is not None:
        if any(word in low for word in YES_WORDS):
            result = actions.run_command(pending_cmd, confirmed=True)
            speech.speak(result.message)
        else:
            speech.speak("Cancelled.")
        return None

    result = brain.handle_utterance(utterance)
    speech.speak(result.message)
    if result.needs_confirmation and result.pending_command:
        if voice is not None:
            reply = voice.listen_command(max_seconds=5.0)
            print(f"You: {reply}", flush=True)
            if any(word in reply.lower() for word in YES_WORDS):
                confirmed = actions.run_command(result.pending_command, confirmed=True)
                speech.speak(confirmed.message)
            else:
                speech.speak("Cancelled.")
            return None
        return result.pending_command
    return None


def run_text_mode() -> None:
    print("Jarvis text mode. Type commands (or 'exit' to quit).\n")
    pending_cmd: str | None = None
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break
        if not text:
            continue
        if text.lower() in {"exit", "quit", "bye"}:
            speech.speak("Goodbye.")
            break
        pending_cmd = _confirm_and_handle(text, pending_cmd)


def run_voice_mode() -> None:
    try:
        voice = speech.VoiceEngine()
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    print("Jarvis is ready. Say 'Hey Jarvis' followed by a command. (Ctrl+C to quit)\n")
    speech.speak("Jarvis online. Say hey Jarvis whenever you need me.")

    while True:
        try:
            print("[Listening for 'Hey Jarvis'...]", flush=True)
            trailing = voice.listen_for_wake()
            if trailing:
                command = trailing
            else:
                speech.speak("Yes?")
                print("[Listening for command...]", flush=True)
                command = voice.listen_command()

            if not command:
                speech.speak("I didn't catch that.")
                continue

            print(f"You: {command}", flush=True)
            if command.lower().strip() in {"stop jarvis", "exit", "quit", "go to sleep"}:
                speech.speak("Going offline. Goodbye.")
                break

            _confirm_and_handle(command, None, voice=voice)
        except KeyboardInterrupt:
            print("\nStopping Jarvis.")
            break
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis free Linux voice assistant")
    parser.add_argument("--text", action="store_true", help="Run in interactive text mode")
    parser.add_argument("--once", type=str, help="Execute a single command and exit")
    parser.add_argument("--no-tts", action="store_true", help="Disable spoken audio output")
    parser.add_argument(
        "--online-stt",
        action="store_true",
        help="Use free Google Web Speech for commands (wake word stays offline)",
    )
    args = parser.parse_args()

    if args.no_tts:
        config.ENABLE_TTS = False
    if args.online_stt:
        config.USE_ONLINE_STT = True

    if args.once:
        result = brain.handle_utterance(args.once)
        speech.speak(result.message)
        if result.needs_confirmation and result.pending_command:
            print("(Run interactively to confirm this command.)")
        sys.exit(0 if result.ok else 1)

    if args.text:
        run_text_mode()
    else:
        run_voice_mode()


if __name__ == "__main__":
    main()

