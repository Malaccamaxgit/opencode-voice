"""Windows communications echo-cancellation capture for open speakers.

The helper process opens the selected capture endpoint with
``AudioCategory_Communications``, selects the configured render endpoint as its
echo-cancellation reference, checks that the system AEC effect is active, and
streams cleaned mono float32 PCM over stdout. No audio is written to disk.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, IO

import numpy as np


class AecError(RuntimeError):
    pass


def helper_path() -> Path:
    return Path(__file__).resolve().parent / "bin" / "windows-aec-helper.exe"


def available() -> bool:
    return sys.platform == "win32" and helper_path().is_file()


class WindowsAecSession:
    """Own one echo-cancelled microphone stream for a single answer."""

    max_seconds = 300.0

    def __init__(
        self,
        input_name: str,
        output_name: str,
        *,
        log: Callable[..., None] | None = None,
        popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
    ):
        self.input_name = str(input_name)
        self.output_name = str(output_name)
        self.log = log
        self._popen = popen
        self._process: subprocess.Popen[bytes] | None = None
        self._reader: threading.Thread | None = None
        self._status: threading.Thread | None = None
        self._cond = threading.Condition()
        self._buffer = bytearray()
        self._status_lines: dict[str, str] = {}
        self._started = threading.Event()
        self._ended = False
        self._error: str | None = None
        self.rate = 0
        self.device = self.input_name
        self.reference = self.output_name

    def _fail(self, message: str) -> None:
        with self._cond:
            self._error = message
            self._ended = True
            self._cond.notify_all()
        self._started.set()

    def _read_status(self, pipe: IO[bytes]) -> None:
        try:
            for raw in iter(pipe.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                self._status_lines[key] = value
                if key == "capture_started" and value == "yes":
                    rate = int(self._status_lines.get("capture_rate") or 0)
                    is_float = self._status_lines.get("capture_float") == "yes"
                    is_raw = self._status_lines.get("capture_raw") == "yes"
                    try:
                        bits = int(self._status_lines.get("capture_bits") or 0)
                    except ValueError:
                        bits = 0
                    converted_pcm = bits in (16, 32)
                    if rate <= 0 or is_raw or not (is_float or converted_pcm):
                        self._fail("capture stream has an unsupported format")
                        return
                    self.rate = rate
                    self._started.set()
                elif key == "capture_error":
                    self._fail(value or "capture helper failed")
                    return
        except Exception as exc:
            self._fail(str(exc))
            return
        if not self._started.is_set():
            self._fail("capture helper exited before capture started")

    def _read_audio(self, pipe: IO[bytes]) -> None:
        try:
            while True:
                chunk = pipe.read(16384)
                if not chunk:
                    break
                with self._cond:
                    self._buffer.extend(chunk)
                    self._cond.notify_all()
        except Exception as exc:
            with self._cond:
                if self._error is None:
                    self._error = str(exc)
                self._ended = True
                self._cond.notify_all()
            return
        with self._cond:
            self._ended = True
            if self._error is None:
                self._error = "capture stream ended"
            self._cond.notify_all()

    def start(self, timeout: float = 6.0) -> None:
        if not available():
            raise AecError("Windows echo-cancellation helper is unavailable")
        command = [
            str(helper_path()),
            "--input",
            self.input_name,
            "--output",
            self.output_name,
            "--seconds",
            f"{self.max_seconds:.0f}",
        ]
        try:
            self._process = self._popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as exc:
            raise AecError(f"cannot start capture helper: {exc}") from exc
        if self._process.stdout is None or self._process.stderr is None:
            self.close()
            raise AecError("capture helper has no audio pipe")
        self._reader = threading.Thread(
            target=self._read_audio, args=(self._process.stdout,), name="voice-aec-reader", daemon=True
        )
        self._status = threading.Thread(
            target=self._read_status, args=(self._process.stderr,), name="voice-aec-status", daemon=True
        )
        self._reader.start()
        self._status.start()
        self._started.wait(timeout)
        if self._error or self.rate <= 0:
            # Give the status thread a moment to publish the bounded error.
            if self._status is not None:
                self._status.join(timeout=0.2)
            message = self._error or (
                "capture helper timed out" if self._started.is_set() is False else "capture failed"
            )
            self.close()
            raise AecError(message)

    def read(self, frames: int) -> np.ndarray:
        """Return exactly `frames` mono float32 samples, or raise when capture ends."""
        if frames <= 0:
            return np.zeros(0, dtype=np.float32)
        wanted = frames * 4
        deadline = time.monotonic() + 5.0
        with self._cond:
            while len(self._buffer) < wanted and not self._ended:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AecError("capture stream stalled")
                self._cond.wait(min(remaining, 0.25))
            if len(self._buffer) < wanted:
                raise AecError(self._error or "capture stream ended")
            data = bytes(self._buffer[:wanted])
            del self._buffer[:wanted]
        return np.frombuffer(data, dtype="<f4").astype(np.float32, copy=True)

    def close(self) -> None:
        process = self._process
        self._process = None
        if process is not None:
            try:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=1.0)
            except Exception:
                pass
            for pipe in (process.stdin, process.stdout, process.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
        for thread in (self._reader, self._status):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=1.0)
        self._reader = None
        self._status = None
        with self._cond:
            self._buffer.clear()
            self._ended = True
            self._cond.notify_all()
