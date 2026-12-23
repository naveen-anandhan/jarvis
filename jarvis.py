#!/usr/bin/env python3
"""Jarvis — Free local voice assistant for Linux with optional animated HUD."""

from __future__ import annotations

import argparse
import sys
import threading

import actions
import brain
import config
import speech
import ui as ui_module


YES_WORDS = {"yes", "yeah", "yep", "confirm", "do it", "go ahead", "proceed", "run it"}


class JarvisSession:
    """Coordinates commands, confirmations, speech, and optional live HUD."""

    def __init__(self, hud: ui_module.JarvisUI | None = None) -> None:
        self.hud = hud
        self.pending_command: str | None = None
        self._lock = threading.Lock()

    def _ui(self, *args, **kwargs) -> None:
        if self.hud is not None:
            self.hud.update(*args, **kwargs)

    def _speak(self, text: str, state: str = "speaking", label: str | None = None) -> None:
        self._ui(state, label=label, reply=text, add_history=("jarvis", text))
        speech.speak(text)

    def resolve_confirmation(self, approved: bool) -> None:
        with self._lock:
            cmd = self.pending_command
            self.pending_command = None
        if cmd is None:
            return
        self._ui("thinking", pending_command=None)
        if approved:
            result = actions.run_command(cmd, confirmed=True)
            state = "speaking" if result.ok else "error"
            self._speak(result.message, state=state)
        else:
            self._speak("Cancelled.")
        self._ui("idle", pending_command=None)

    def handle_text(self, utterance: str, voice: speech.VoiceEngine | None = None) -> None:
        utterance = utterance.strip()
        if not utterance:
            return
        low = utterance.lower().strip(".!?,")

        with self._lock:
            pending = self.pending_command

        if pending is not None:
            self.resolve_confirmation(any(word in low for word in YES_WORDS))
            return

        self._ui("thinking", heard=utterance, reply="Thinking...", add_history=("user", utterance))
        result = brain.handle_utterance(utterance)

        if result.needs_confirmation and result.pending_command:
            with self._lock:
                self.pending_command = result.pending_command
            self._ui(
                "confirm",
                reply=result.message,
                pending_command=result.pending_command,
                add_history=("jarvis", result.message),
            )
            speech.speak(result.message)
            if voice is not None:
                self._ui("listening", label="CONFIRM (YES/NO)")
                reply = voice.listen_command(max_seconds=5.0)
                print(f"You: {reply}", flush=True)
                self._ui(heard=reply)
                self.resolve_confirmation(any(word in reply.lower() for word in YES_WORDS))
            return

        state = "speaking" if result.ok else "error"
        self._speak(result.message, state=state)
        self._ui("idle", pending_command=None)


def run_text_mode(use_ui: bool = False, port: int = ui_module.DEFAULT_PORT) -> None:
    session = JarvisSession()
    hud: ui_module.JarvisUI | None = None
    if use_ui:
        hud = ui_module.JarvisUI(
            mode="text",
            port=port,
            on_command=session.handle_text,
            on_confirm=session.resolve_confirmation,
        )
        session.hud = hud
        hud.start(open_window=True)
        print(f"Jarvis HUD running at {hud.url()}")

    print("Jarvis text mode. Type commands here or in the HUD (or 'exit' to quit).\n")
    try:
        while True:
            try:
                text = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye!")
                break
            if not text:
                continue
            if text.lower() in {"exit", "quit", "bye"}:
                session._speak("Goodbye.")
                break
            session.handle_text(text)
    finally:
        if hud is not None:
            hud.stop()


def run_voice_mode(use_ui: bool = False, port: int = ui_module.DEFAULT_PORT) -> None:
    try:
        voice = speech.VoiceEngine()
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    session = JarvisSession()
    hud: ui_module.JarvisUI | None = None
    if use_ui:
        hud = ui_module.JarvisUI(
            mode="voice",
            port=port,
            on_command=session.handle_text,
            on_confirm=session.resolve_confirmation,
        )
        session.hud = hud
        hud.start(open_window=True)
        print(f"Jarvis HUD running at {hud.url()}")

    print("Jarvis is ready. Say 'Hey Jarvis' followed by a command. (Ctrl+C to quit)\n")
    session._speak("Jarvis online. Say hey Jarvis whenever you need me.")
    session._ui("idle")

    try:
        while True:
            try:
                print("[Listening for 'Hey Jarvis'...]", flush=True)
                session._ui("idle", label="SAY 'HEY JARVIS'", heard="")
                trailing = voice.listen_for_wake()

                if trailing:
                    command = trailing
                else:
                    session._ui("speaking", label="AWAKE")
                    speech.speak("Yes?")
                    session._ui("listening", label="LISTENING", reply="Listening...")
                    print("[Listening for command...]", flush=True)
                    command = voice.listen_command()

                if not command:
                    session._speak("I didn't catch that.")
                    session._ui("idle")
                    continue

                print(f"You: {command}", flush=True)
                if command.lower().strip() in {"stop jarvis", "exit", "quit", "go to sleep"}:
                    session._speak("Going offline. Goodbye.")
                    break

                session.handle_text(command, voice=voice)
            except KeyboardInterrupt:
                print("\nStopping Jarvis.")
                break
            except Exception as exc:
                print(f"Error: {exc}", file=sys.stderr)
                session._ui("error", reply=str(exc))
    finally:
        if hud is not None:
            hud.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis free Linux voice assistant")
    parser.add_argument("--text", action="store_true", help="Run in interactive text mode")
    parser.add_argument("--ui", action="store_true", help="Open the animated Arc Reactor HUD")
    parser.add_argument(
        "--port", type=int, default=ui_module.DEFAULT_PORT, help="Port for the local HUD server"
    )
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
        run_text_mode(use_ui=args.ui, port=args.port)
    else:
        run_voice_mode(use_ui=args.ui, port=args.port)


if __name__ == "__main__":
    main()
