"""Wake-gated listening state: the early command capture and the command window."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from . import audio_io
from .errors import CaptureError

COMMAND_WINDOW_SECONDS = 15.0


class WakeGate:
    """Own the wake precapture thread record and the deadline for the command after a wake phrase."""

    def __init__(self, log: Callable[[str], None]):
        self._log = log
        self._command_until = 0.0
        self._precapture: dict[str, Any] | None = None
        # A record is visible to cancel() only once its thread runs, so join() is always valid.
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        return self._precapture is not None

    def arm(self) -> None:
        self._command_until = time.monotonic() + COMMAND_WINDOW_SECONDS

    def disarm(self) -> None:
        self._command_until = 0.0

    def awaiting(self, speech_started_at: float) -> bool:
        return speech_started_at < self._command_until

    def start(self, cfg: dict[str, Any]) -> None:
        """Open the command capture immediately after a wake-gated utterance ends."""
        cancel = threading.Event()
        done = threading.Event()
        record: dict[str, Any] = {"cancel": cancel, "done": done, "result": None}

        def capture() -> None:
            try:
                record["result"] = audio_io.record_utterance(cfg, cancel, self._log, start_timeout_s=15.0)
            except Exception as exc:
                record["result"] = CaptureError(exc)
            finally:
                done.set()

        thread = threading.Thread(target=capture, name="voice-wake-precapture", daemon=True)
        record["thread"] = thread
        with self._lock:
            if self._precapture is not None:
                return
            thread.start()
            self._precapture = record

    def _pop(self) -> dict[str, Any] | None:
        with self._lock:
            record, self._precapture = self._precapture, None
        return record

    def cancel(self) -> None:
        record = self._pop()
        if record is None:
            return
        record["cancel"].set()
        thread = record.get("thread")
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def take(self, cancel_event: threading.Event) -> Any | None:
        record = self._pop()
        if record is None:
            return None
        while not record["done"].wait(0.05):
            if cancel_event.is_set():
                record["cancel"].set()
                record["done"].wait(0.5)
                return None
        result = record["result"]
        if isinstance(result, CaptureError):
            raise result.error
        return result
