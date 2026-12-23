"""Zero-dependency local web HUD server for Jarvis (Arc Reactor UI + SSE live state)."""

from __future__ import annotations

import json
import queue
import shutil
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

import config

WEB_INDEX = config.BASE_DIR / "web" / "index.html"
DEFAULT_PORT = 8765


class JarvisUI:
    """Broadcasts live Jarvis state updates to an animated browser/app-mode HUD."""

    def __init__(
        self,
        mode: str = "voice",
        port: int = DEFAULT_PORT,
        on_command: Optional[Callable[[str], None]] = None,
        on_confirm: Optional[Callable[[bool], None]] = None,
    ) -> None:
        self.port = port
        self.on_command = on_command
        self.on_confirm = on_confirm
        self._lock = threading.Lock()
        self._clients: list[queue.Queue[str]] = []
        self._state: dict = {
            "state": "idle",
            "label": "STANDBY",
            "mode": mode,
            "heard": "",
            "reply": "Systems online. Ready for your command.",
            "pending_command": None,
            "history": [],
        }
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._state, history=list(self._state["history"]))

    def update(
        self,
        state: Optional[str] = None,
        *,
        label: Optional[str] = None,
        heard: Optional[str] = None,
        reply: Optional[str] = None,
        pending_command: Optional[str] = "__KEEP__",
        add_history: Optional[tuple[str, str]] = None,
    ) -> None:
        with self._lock:
            if state is not None:
                self._state["state"] = state
                self._state["label"] = label
            elif label is not None:
                self._state["label"] = label
            if heard is not None:
                self._state["heard"] = heard
            if reply is not None:
                self._state["reply"] = reply
            if pending_command != "__KEEP__":
                self._state["pending_command"] = pending_command
            if add_history is not None:
                role, text = add_history
                self._state["history"].append({"role": role, "text": text})
                if len(self._state["history"]) > 40:
                    self._state["history"] = self._state["history"][-40:]
            payload = json.dumps(self._state)
            clients = list(self._clients)

        for q in clients:
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass

    def _subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._lock:
            self._clients.append(q)
        return q

    def _unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def start(self, open_window: bool = True) -> None:
        ui = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return  # keep terminal clean

            def _send_json(self, code: int, obj: dict) -> None:
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path in ("/", "/index.html"):
                    html = WEB_INDEX.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.end_headers()
                    self.wfile.write(html)
                    return

                if self.path == "/state":
                    self._send_json(200, ui.snapshot())
                    return

                if self.path == "/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    q = ui._subscribe()
                    try:
                        # Push current snapshot immediately on connect
                        init_data = json.dumps(ui.snapshot())
                        self.wfile.write(f"data: {init_data}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        while True:
                            try:
                                msg = q.get(timeout=15)
                                self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                                self.wfile.flush()
                            except queue.Empty:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    finally:
                        ui._unsubscribe(q)
                    return

                self._send_json(404, {"error": "Not found"})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or 0)
                body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    data = json.loads(body.decode("utf-8"))
                except Exception:
                    data = {}

                if self.path == "/command":
                    text = str(data.get("text", "")).strip()
                    if not text:
                        self._send_json(400, {"error": "Empty command"})
                        return
                    if ui.on_command is not None:
                        threading.Thread(
                            target=ui.on_command, args=(text,), daemon=True
                        ).start()
                    self._send_json(200, {"ok": True})
                    return

                if self.path == "/confirm":
                    approved = bool(data.get("approved", False))
                    if ui.on_confirm is not None:
                        threading.Thread(
                            target=ui.on_confirm, args=(approved,), daemon=True
                        ).start()
                    self._send_json(200, {"ok": True})
                    return

                self._send_json(404, {"error": "Not found"})

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

        if open_window:
            self.open_window()

    def open_window(self) -> None:
        """Open the HUD as a clean frameless app window when Chrome/Edge is available."""
        url = self.url()
        for browser in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            exe = shutil.which(browser)
            if exe:
                subprocess.Popen(
                    [exe, f"--app={url}", "--window-size=860,640"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return
        webbrowser.open(url)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
