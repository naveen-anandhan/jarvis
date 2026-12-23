"""Speech I/O for Jarvis: PipeWire mic capture, offline Vosk wake word & STT, Edge-TTS voice."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
from typing import Optional

import config

# Only speak a concise first line (don't read full file paths/shell dumps aloud)
def _clean_for_speech(text: str) -> str:
    first_block = text.split("\n")[0].strip()
    first_block = re.sub(r"https?://\S+", "that link", first_block)
    first_block = first_block.replace("`", "").replace("*", "")
    return first_block[:240]


def speak(text: str) -> None:
    """Speak text using free neural edge-tts, with instant offline spd-say fallback."""
    print(f"Jarvis: {text}", flush=True)
    if not config.ENABLE_TTS:
        return
    spoken = _clean_for_speech(text)
    if not spoken:
        return

    # 1. Try edge-tts (natural British Jarvis voice) + ffplay
    if shutil.which("ffplay"):
        tmp_path = None
        try:
            import edge_tts

            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                tmp_path = tmp.name

            async def _synth() -> None:
                comm = edge_tts.Communicate(
                    spoken,
                    voice=config.TTS_VOICE,
                    rate=config.TTS_RATE,
                )
                await comm.save(tmp_path)

            asyncio.run(_synth())
            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                subprocess.run(
                    [
                        "ffplay",
                        "-nodisp",
                        "-autoexit",
                        "-loglevel",
                        "quiet",
                        tmp_path,
                    ],
                    timeout=20,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
        except Exception:
            pass
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    # 2. Offline fallback via spd-say
    if shutil.which("spd-say"):
        try:
            subprocess.run(
                ["spd-say", "--wait", spoken],
                timeout=15,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass


def _rms_s16le(pcm: bytes) -> float:
    count = len(pcm) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    mean_sq = sum(s * s for s in samples) / count
    return math.sqrt(mean_sq)


class AudioStream:
    """Streams 16 kHz mono s16le PCM from PipeWire (pw-record) or ALSA (arecord)."""

    def __init__(self) -> None:
        self.proc: Optional[subprocess.Popen[bytes]] = None

    def _build_cmd(self) -> list[str]:
        if shutil.which("pw-record"):
            return [
                "pw-record",
                f"--rate={config.SAMPLE_RATE}",
                f"--channels={config.CHANNELS}",
                "--format=s16",
                "-",
            ]
        if shutil.which("arecord"):
            return [
                "arecord",
                "-q",
                "-f",
                "S16_LE",
                "-r",
                str(config.SAMPLE_RATE),
                "-c",
                str(config.CHANNELS),
                "-t",
                "raw",
                "-",
            ]
        raise RuntimeError("Neither pw-record nor arecord is installed.")

    def start(self) -> None:
        self.stop()
        self.proc = subprocess.Popen(
            self._build_cmd(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )

    def read(self, nbytes: int = config.CHUNK_BYTES) -> bytes:
        if self.proc is None or self.proc.stdout is None:
            return b""
        data = self.proc.stdout.read(nbytes)
        return data or b""

    def stop(self) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None


class VoiceEngine:
    """Offline wake-word detector and command recognizer backed by Vosk."""

    def __init__(self) -> None:
        if not config.MODEL_DIR.exists():
            raise FileNotFoundError(
                f"Vosk model not found at {config.MODEL_DIR}. Run ./setup.sh first."
            )
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        self.model = Model(str(config.MODEL_DIR))
        self.stream = AudioStream()
        self._kaldi_cls = KaldiRecognizer

    def _extract_after_wake(self, text: str) -> Optional[str]:
        low = text.lower().strip()
        for phrase in config.WAKE_PHRASES:
            idx = low.find(phrase)
            if idx != -1:
                return low[idx + len(phrase) :].strip(" ,.")
        return None

    def listen_for_wake(self) -> str:
        """
        Block until wake phrase is heard.
        Returns any trailing command words spoken in the same breath (may be '').
        """
        rec = self._kaldi_cls(self.model, config.SAMPLE_RATE)
        self.stream.start()
        try:
            while True:
                data = self.stream.read(config.CHUNK_BYTES)
                if not data:
                    time.sleep(0.05)
                    continue
                if rec.AcceptWaveform(data):
                    res = json.loads(rec.Result())
                    trailing = self._extract_after_wake(res.get("text", ""))
                    if trailing is not None:
                        return trailing
                else:
                    partial = json.loads(rec.PartialResult()).get("partial", "")
                    if self._extract_after_wake(partial) is not None:
                        # Small grace period to let user finish saying a single-breath command
                        time.sleep(0.35)
                        extra = self.stream.read(config.CHUNK_BYTES)
                        if extra:
                            rec.AcceptWaveform(extra)
                        final_text = json.loads(rec.FinalResult()).get("text", "")
                        trailing = self._extract_after_wake(final_text)
                        return trailing if trailing is not None else ""
        finally:
            self.stream.stop()

    def _transcribe_online(self, pcm_bytes: bytes) -> Optional[str]:
        if not config.USE_ONLINE_STT or not pcm_bytes:
            return None
        try:
            import speech_recognition as sr

            recognizer = sr.Recognizer()
            audio = sr.AudioData(pcm_bytes, config.SAMPLE_RATE, 2)
            return recognizer.recognize_google(audio).strip()
        except Exception:
            return None

    def listen_command(self, max_seconds: float = config.COMMAND_MAX_SECONDS) -> str:
        """Record a spoken command until silence or timeout and return text."""
        rec = self._kaldi_cls(self.model, config.SAMPLE_RATE)
        pcm_chunks: list[bytes] = []
        heard_speech = False
        silence_time = 0.0
        start = time.monotonic()

        self.stream.start()
        try:
            while (time.monotonic() - start) < max_seconds:
                data = self.stream.read(config.CHUNK_BYTES)
                if not data:
                    time.sleep(0.05)
                    continue
                pcm_chunks.append(data)
                rec.AcceptWaveform(data)
                rms = _rms_s16le(data)
                chunk_sec = len(data) / (config.SAMPLE_RATE * 2)
                if rms >= config.SILENCE_RMS_THRESHOLD:
                    heard_speech = True
                    silence_time = 0.0
                elif heard_speech:
                    silence_time += chunk_sec
                    if silence_time >= config.SILENCE_SECONDS:
                        break
        finally:
            self.stream.stop()

        if config.USE_ONLINE_STT and heard_speech:
            online_text = self._transcribe_online(b"".join(pcm_chunks))
            if online_text:
                return online_text

        final_res = json.loads(rec.FinalResult())
        return final_res.get("text", "").strip()
