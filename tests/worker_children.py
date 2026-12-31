"""Child-side runtimes used by the generic inference worker tests."""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable


class FakeWorkerRuntime:
    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.config = dict(config)
        self.log = log
        self.loads = 0

    def load(self) -> None:
        self.loads += 1
        self.log(f"loaded {self.config.get('name', '')}".strip())

    def reconfigure(self, config: dict[str, Any]) -> None:
        self.config = dict(config)
        self.log(f"reconfigured {self.config.get('name', '')}".strip())

    def describe(self) -> dict[str, Any]:
        described = self.config.get("describe")
        if isinstance(described, dict):
            return dict(described)
        return {"name": self.config.get("name"), "pid": os.getpid()}

    def load_count(self) -> int:
        return self.loads

    def config_value(self) -> dict[str, Any]:
        return dict(self.config)

    def pid(self) -> int:
        return os.getpid()

    def echo(self, value: Any) -> tuple[int, Any]:
        return (os.getpid(), value)

    def slow_echo(self, value: Any, delay: float) -> tuple[int, Any]:
        self.log(f"echo start {value}")
        time.sleep(float(delay))
        return (os.getpid(), value)

    def sleep(self, seconds: float) -> str:
        self.log("sleeping")
        time.sleep(float(seconds))
        return "late"

    def fail(self, message: str) -> None:
        raise RuntimeError(message)

    def close(self) -> None:
        pass


class FailingLoadRuntime(FakeWorkerRuntime):
    def load(self) -> None:
        raise RuntimeError("load failed")


class FakeSttWorkerRuntime(FakeWorkerRuntime):
    def transcribe(self, audio, languages=None, language=None):
        from daemon.stt import SttResult

        return SttResult(
            text="hello",
            language=language or "en",
            language_probability=0.99,
            detected_language=language or "en",
            detected_probability=0.99,
            min_word_probability=0.99,
        )


class BlockingSynthesizeRuntime(FakeWorkerRuntime):
    def synthesize(self, text, language=None, voice=None, speed=None):
        self.log("synthesize-blocked")
        threading.Event().wait()


class GatedSynthesizeRuntime(FakeWorkerRuntime):
    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        super().__init__(config, log)
        self._gate = config["gate"]
        self._active = False

    def synthesize(self, text, language=None, voice=None, speed=None):
        if self._active:
            self.log("overlap")
            raise RuntimeError("overlap")
        self._active = True
        self.log(f"start {text}")
        try:
            if text == "First.":
                self._gate.wait(10)
            self.log(f"end {text}")
            return ([0.0] * 160, 16000)
        finally:
            self._active = False
