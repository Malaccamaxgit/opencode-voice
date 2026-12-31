"""Engine-neutral speech synthesis contract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np


@dataclass
class SynthesisResult:
    samples: np.ndarray  # mono float32, 1-D, not empty
    sample_rate: int


class SpeechSynthesizer(Protocol):
    """One speech synthesis engine adapter. The shared runtime applies speed.

    An adapter exception must never contain input text, transcript text or audio data.
    """

    def load(self) -> None: ...

    def reconfigure(self, config: dict[str, Any]) -> None: ...

    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult: ...

    def describe(self) -> dict[str, Any]: ...

    def close(self) -> None: ...
