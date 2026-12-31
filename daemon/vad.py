"""Streaming Silero voice activity detection with the bundled v6 model and onnxruntime."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import numpy as np

SAMPLE_RATE = 16000
WINDOW = 512  # samples per decision: 32 ms at 16 kHz
CONTEXT = 64
MODEL_PATH = Path(__file__).resolve().parent / "assets" / "silero_vad_v6.onnx"


class SpeechDetector(Protocol):
    """Speech probability from 0 to 1 for one 512-sample window at 16 kHz. Holds state for one capture."""

    speech_start: float
    speech_continue: float

    def __call__(self, window: np.ndarray) -> float: ...


@lru_cache(maxsize=1)
def _vad_session() -> Any:
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    options.log_severity_level = 4
    return onnxruntime.InferenceSession(
        str(MODEL_PATH),
        providers=["CPUExecutionProvider"],
        sess_options=options,
    )


class SileroDetector:
    """Return the speech probability of consecutive 512-sample windows."""

    def __init__(self) -> None:
        self.speech_start = 0.5
        self.speech_continue = 0.35
        self._session = _vad_session()
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros(CONTEXT, dtype=np.float32)

    def __call__(self, window: np.ndarray) -> float:
        frame = np.concatenate([self._context, window])[None].astype(np.float32)
        output, self._h, self._c = self._session.run(None, {"input": frame, "h": self._h, "c": self._c})
        self._context = window[-CONTEXT:]
        return float(np.ravel(output)[0])


def create_detector() -> SpeechDetector:
    return SileroDetector()
