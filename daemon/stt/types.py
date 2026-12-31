"""Engine-neutral speech recognition contracts and result types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, Sequence

import numpy as np


@dataclass(frozen=True)
class SttCapabilities:
    """What a recognizer can supply. Policy reads these, not engine names."""

    has_language_id: bool
    has_word_confidence: bool
    needs_gpu: bool
    supported_devices: tuple[str, ...]
    requires_readback: bool = False
    confidence_threshold: float | None = None
    confidence_thresholds: dict[str, float] | None = None


@dataclass
class SttResult:
    text: str
    language: str = ""
    language_probability: float = 0.0
    detected_language: str = ""
    detected_probability: float = 0.0
    min_word_probability: float | None = None
    duration_s: float = 0.0
    transcribe_ms: int = 0

    def info(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "language_probability": self.language_probability,
            "detected_language": self.detected_language,
            "detected_probability": self.detected_probability,
            "min_word_probability": self.min_word_probability,
            "duration_s": self.duration_s,
            "transcribe_ms": self.transcribe_ms,
        }


class SpeechRecognizer(Protocol):
    """A recognizer accepts explicit language or returns text without identification.

    When capabilities().has_language_id is true, identify(audio, candidates) must be callable.
    An adapter exception must never contain input text, transcript text or audio data.
    """

    device: str
    compute_type: str
    warning: str | None

    def load(self) -> None: ...

    def reconfigure(self, config: dict[str, Any]) -> None: ...

    def make_identifier(self) -> LanguageIdentifier | None: ...

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> SttResult: ...

    def describe(self) -> dict[str, Any]: ...

    def capabilities(self) -> SttCapabilities: ...

    def validate_languages(self, languages: Sequence[str]) -> None: ...

    def close(self) -> None: ...


class LanguageIdentifier(Protocol):
    """Audio-only language probabilities for the allowed candidate codes."""

    name: str

    def load(self) -> None: ...

    def identify(self, audio: np.ndarray, candidates: Sequence[str]) -> dict[str, float]: ...

    def close(self) -> None: ...
