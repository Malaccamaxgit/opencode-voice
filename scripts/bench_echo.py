"""In-memory echo cancellation benchmark for open speakers.

The script has two measurements over the same generated audio:

1. Direct DSP: exact 10 ms frames go through the canceller only. This measures echo
   suppression and whether the user's speech survives. It does not run VAD or STT.
2. Service integration: the cleaned stream runs through record_utterance, guarded
   transcription and the stop-command matcher.

Nothing is written to disk. Audio is synthesized with Phonon, mixed in memory and
discarded after the trial. Output contains counts, levels, durations and identifiers
only. It never prints audio or transcript text.

Usage:
    .venv/Scripts/python.exe scripts/bench_echo.py --canceller none
    uv run --with pywebrtc-audio python scripts/bench_echo.py --canceller pywebrtc
    uv run --with pywebrtc-audio python scripts/bench_echo.py --canceller pywebrtc-apm
    uv run --with aec-audio-processing python scripts/bench_echo.py --canceller aec
    uv run --with pyaec python scripts/bench_echo.py --canceller pyaec
    uv run --with pyaec python scripts/bench_echo.py --canceller pyaec-pre

Controls:
    --canceller passthrough     no cancellation
    --canceller oracle          subtract the known synthetic echo
    --canceller silence         output zeros
    uv run --with pywebrtc-audio python scripts/bench_echo.py --canceller wrong-reference

The original gate is 0 stops in 20 echo-only answers, at least 9 of 12 commands at
+6 dB and at least 7 of 12 at 0 dB. Signal gates add echo suppression, near-end
preservation and readiness checks. The script exits 0 only when all required gates
pass and the controls for the fixture remain valid.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from daemon import audio_io  # noqa: E402
from daemon.config import normalize_config  # noqa: E402
from daemon.speech_split import split_speech  # noqa: E402
from daemon.speech_text import guard_transcript, match_stop_command  # noqa: E402
from daemon.stt import SttRuntime as SttEngine  # noqa: E402
from daemon.tts import TtsRuntime as TtsEngine  # noqa: E402

RATE = 16000
FRAME_SIZE = RATE // 100
ECHO_RMS = 0.03
ECHO_DELAY_MS = 60
TAIL_LEVEL = 0.25
TAIL_MS = 30.0
NOISE_FLOOR = 0.0005
COMMAND_POSITIONS_S = (3.0, 6.5)
LEVELS_DB = (12, 6, 0, -6)
HEADPHONES_LEVEL_DB = 6
ECHO_ONLY_TRIALS = 20
LANGUAGES = ("en", "fr")
STOP_WATCH_CAPTURE = {"silenceMs": 400, "maxUtteranceMs": 4000}
MIN_WORDS_FOR_STOP = 160

# Signal gates. These values are fixed before any canceller result is collected.
ERLE_WINDOW_MS = 1000
ERLE_HOP_MS = 250
ERLE_READY_DB = 10.0
ERLE_KEEP_DB = 6.0
ERLE_READY_WINDOWS = 2
ERLE_WARMUP_MS = 2000
ERLE_MEDIAN_GATE_DB = 12.0
ERLE_MIN_GATE_DB = 6.0
FAR_ACTIVE_RMS = 0.005
DRY_ACTIVE_RMS = 0.003
WRONG_REFERENCE_MS = 800

ANSWERS = {
    "en": (
        "The tests pass and the build is green. I changed the configuration loader so that it "
        "reads the new keys. The old keys are ignored after the next save. You can now open the "
        "settings page and pick another voice for each language."
    ),
    "fr": (
        "Les tests passent et la compilation fonctionne. J'ai modifié le chargement de la "
        "configuration pour lire les nouvelles clés. Les anciennes clés sont ignorées après la "
        "prochaine sauvegarde. Vous pouvez maintenant ouvrir la page des réglages et choisir "
        "une autre voix pour chaque langue."
    ),
}
# Commands use a different voice from the answer's default voice, so the canceller cannot win
# by matching one voice against itself.
COMMANDS = {
    "en": (("Stop.", "zoey"), ("Stop talking.", "trevor"), ("Stop voice mode.", "zoey")),
    "fr": (("Stop.", "augustin"), ("Tais-toi.", "augustin"), ("Quitte le mode vocal.", "coralie")),
}


def rms(samples: np.ndarray) -> float:
    data = np.asarray(samples, dtype=np.float64)
    return float(np.sqrt(np.mean(data**2)) + 1e-12) if data.size else 0.0


def to_int16(samples: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(samples, dtype=np.float32) * 32768.0, -32768, 32767).astype("<i2")


def from_int16(samples: np.ndarray) -> np.ndarray:
    return np.asarray(samples, dtype=np.float32) / 32768.0


@dataclass(frozen=True)
class EchoPath:
    name: str
    delay_ms: int
    tail_delay_ms: int
    tail_level: float
    tail_ms: float
    echo_rms: float
    drift_ppm: float = 0.0
    latency_step_ms: int = 0
    soft_clip: float = 0.0


# Keep the original fixture unchanged.
DEVELOPMENT_PATH = EchoPath("development", ECHO_DELAY_MS, 5, TAIL_LEVEL, TAIL_MS, ECHO_RMS)
HELDOUT_PATHS = (
    EchoPath("heldout-a", 110, 25, 0.35, 55.0, 0.025, drift_ppm=120.0),
    EchoPath("heldout-b", 180, 40, 0.45, 90.0, 0.035, drift_ppm=-80.0, latency_step_ms=25),
)


@dataclass
class Mix:
    near: np.ndarray
    far: np.ndarray
    echo: np.ndarray
    command_target: np.ndarray
    noise: np.ndarray


@dataclass(frozen=True)
class EchoMetrics:
    active_windows: int
    early_windows: int
    median_db: float
    min_db: float
    early_median_db: float
    ready_ms: int | None
    lost_ms: int | None

    @property
    def passes(self) -> bool:
        return (
            self.active_windows > 0
            and self.ready_ms is not None
            and self.lost_ms is None
            and self.median_db >= ERLE_MEDIAN_GATE_DB
            and self.min_db >= ERLE_MIN_GATE_DB
        )


@dataclass(frozen=True)
class NearMetrics:
    ratio_db: float
    correlation: float


@dataclass(frozen=True)
class TrialResult:
    group: str
    fixture: str
    trial_id: str
    position_s: float
    level: str
    stopped: bool


def make_echo(reference: np.ndarray, rng: np.random.Generator, path: EchoPath = DEVELOPMENT_PATH) -> np.ndarray:
    """Create a synthetic linear echo, optionally with drift, a latency step or clipping."""
    source = np.asarray(reference, dtype=np.float32)
    drift = 1.0 + path.drift_ppm * 1e-6
    if abs(drift - 1.0) > 1e-12:
        source = np.interp(np.arange(0.0, len(source), drift), np.arange(len(source)), source).astype(np.float32)
    delay = int(round(RATE * path.delay_ms / 1000))
    tail_start = int(round(RATE * (path.delay_ms + path.tail_delay_ms) / 1000))
    impulse = np.zeros(max(int(RATE * 0.2), tail_start + 1), dtype=np.float32)
    impulse[delay] = 1.0
    tail = np.arange(len(impulse) - tail_start)
    impulse[tail_start:] += (
        path.tail_level * rng.standard_normal(len(tail)) * np.exp(-tail / (RATE * path.tail_ms / 1000.0))
    )
    echo = np.convolve(source, impulse)[: len(source) + RATE]
    if path.latency_step_ms and len(echo) > RATE:
        cut = len(echo) // 2
        shift = int(round(RATE * path.latency_step_ms / 1000))
        moved = np.zeros(len(echo), dtype=np.float32)
        moved[:cut] = echo[:cut]
        if shift >= 0:
            end = min(len(echo), cut + shift)
            moved[end:] = echo[cut : len(echo) - (end - cut)]
        else:
            moved[cut : len(echo) + shift] = echo[cut - shift :]
        echo = moved
    echo = (echo / rms(echo) * path.echo_rms).astype(np.float32)
    if path.soft_clip > 0:
        peak = max(float(np.max(np.abs(echo))), 1e-9)
        echo = (np.tanh(echo / peak * path.soft_clip) / np.tanh(path.soft_clip) * peak).astype(np.float32)
    return echo


def build_mix(
    reference: np.ndarray,
    echo: np.ndarray | None,
    *,
    command: np.ndarray | None = None,
    position_s: float = 0.0,
    level_db: float = 0.0,
    noise: np.random.Generator,
) -> Mix:
    length = len(echo) + RATE if echo is not None else 0
    if command is not None:
        length = max(length, int(position_s * RATE) + len(command) + RATE)
    length = max(length, len(reference) + RATE)
    far = np.zeros(length, dtype=np.float32)
    far[: len(reference)] = reference
    near = np.zeros(length, dtype=np.float32)
    echo_aligned = np.zeros(length, dtype=np.float32)
    if echo is not None:
        echo_aligned[: len(echo)] = echo
        near[: len(echo)] += echo
    target = np.zeros(length, dtype=np.float32)
    if command is not None:
        start = int(position_s * RATE)
        target[start : start + len(command)] = command * (ECHO_RMS * (10.0 ** (level_db / 20.0)) / rms(command))
        near += target
    noise_samples = noise.standard_normal(length).astype(np.float32) * NOISE_FLOOR
    near += noise_samples
    return Mix(near=near, far=far, echo=echo_aligned, command_target=target, noise=noise_samples)


class FrameProcessor(Protocol):
    frame_size: int

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray: ...

    def process_whole(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray: ...


class BaseFrameProcessor:
    frame_size = FRAME_SIZE

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        raise NotImplementedError

    def process_whole(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        near_data = np.asarray(near, dtype=np.float32)
        far_data = np.asarray(far, dtype=np.float32)
        echo_data = None if echo is None else np.asarray(echo, dtype=np.float32)
        frames = int(
            np.ceil(max(len(near_data), len(far_data), 0 if echo_data is None else len(echo_data)) / self.frame_size)
        )
        chunks = []
        for index in range(frames):
            start = index * self.frame_size
            end = start + self.frame_size
            n = np.zeros(self.frame_size, dtype=np.float32)
            f = np.zeros(self.frame_size, dtype=np.float32)
            e = None if echo_data is None else np.zeros(self.frame_size, dtype=np.float32)
            n[: min(self.frame_size, max(0, len(near_data) - start))] = near_data[start:end]
            f[: min(self.frame_size, max(0, len(far_data) - start))] = far_data[start:end]
            if e is not None:
                e[: min(self.frame_size, max(0, len(echo_data) - start))] = echo_data[start:end]
            chunks.append(self.process_frame(n, f, e))
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks)[: len(near_data)].astype(np.float32)


class PassthroughProcessor(BaseFrameProcessor):
    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        return np.asarray(near, dtype=np.float32).copy()

    def process_stream(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray) -> np.ndarray:
        return np.asarray(near, dtype=np.float32).copy()


class SilenceProcessor(BaseFrameProcessor):
    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        return np.zeros(len(near), dtype=np.float32)

    def process_stream(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray) -> np.ndarray:
        return np.zeros(len(near), dtype=np.float32)


class OracleProcessor(BaseFrameProcessor):
    """Known synthetic echo subtraction. It is a gate control, not a canceller."""

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        data = np.asarray(near, dtype=np.float32)
        if echo is None:
            raise ValueError("oracle requires the synthetic echo")
        return (data - np.asarray(echo, dtype=np.float32)).astype(np.float32)

    def process_stream(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray) -> np.ndarray:
        return (np.asarray(near, dtype=np.float32) - np.asarray(echo, dtype=np.float32)).astype(np.float32)


class PywebrtcEchoProcessor(BaseFrameProcessor):
    def __init__(self, delay_hint: int):
        from pywebrtc_audio import EchoCanceller

        self.aec = EchoCanceller(sample_rate=RATE, num_channels=1, stream_delay_ms=delay_hint)

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        return np.asarray(
            self.aec.process(np.ascontiguousarray(near, dtype=np.float32), np.ascontiguousarray(far, dtype=np.float32)),
            dtype=np.float32,
        )

    def process_whole(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        return np.asarray(
            self.aec.process(np.ascontiguousarray(near, dtype=np.float32), np.ascontiguousarray(far, dtype=np.float32)),
            dtype=np.float32,
        )


class PywebrtcApmProcessor(BaseFrameProcessor):
    def __init__(self, delay_hint: int):
        from pywebrtc_audio import AudioProcessor

        self.apm = AudioProcessor(sample_rate=RATE, num_channels=1, echo_cancellation=True, stream_delay_ms=delay_hint)

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        return from_int16(np.asarray(self.apm.process(to_int16(near), to_int16(far)), dtype=np.int16))[: len(near)]

    def process_whole(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        return from_int16(np.asarray(self.apm.process(to_int16(near), to_int16(far)), dtype=np.int16))[: len(near)]


class AecAudioProcessor(BaseFrameProcessor):
    def __init__(self, delay_hint: int):
        from aec_audio_processing import AudioProcessor

        self.ap = AudioProcessor(enable_aec=True, enable_ns=False, enable_agc=False, enable_vad=False)
        self.ap.set_stream_format(RATE, 1, RATE, 1)
        self.ap.set_reverse_stream_format(RATE, 1)
        self.ap.set_stream_delay(delay_hint)
        self.frame_size = int(self.ap.get_frame_size() or FRAME_SIZE)

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        self.ap.process_reverse_stream(to_int16(far).tobytes())
        cleaned = self.ap.process_stream(to_int16(near).tobytes())
        return from_int16(np.frombuffer(cleaned, dtype="<i2"))


class PyaecProcessor(BaseFrameProcessor):
    def __init__(self, preprocess: bool):
        from pyaec import Aec

        self.aec = Aec(FRAME_SIZE, 4800, RATE, preprocess)

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        return from_int16(np.asarray(self.aec.cancel_echo(to_int16(near), to_int16(far)), dtype=np.float32))


class WrongReferenceProcessor(BaseFrameProcessor):
    """Delay the reference outside the tested path, proving the harness detects it."""

    def __init__(self, delay_hint: int):
        self.inner = PywebrtcApmProcessor(delay_hint)
        self.frame_size = self.inner.frame_size
        count = max(1, int(round(RATE * WRONG_REFERENCE_MS / 1000 / self.frame_size)))
        self.history: deque[np.ndarray] = deque([np.zeros(self.frame_size, dtype=np.float32) for _ in range(count)])

    def process_frame(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray | None = None) -> np.ndarray:
        shifted = self.history.popleft()
        self.history.append(np.asarray(far, dtype=np.float32).copy())
        return self.inner.process_frame(near, shifted, echo)


def make_processor(kind: str, delay_hint: int = 0) -> FrameProcessor:
    if kind in ("none", "passthrough"):
        return PassthroughProcessor()
    if kind == "oracle":
        return OracleProcessor()
    if kind == "silence":
        return SilenceProcessor()
    if kind == "pywebrtc":
        return PywebrtcEchoProcessor(delay_hint)
    if kind == "pywebrtc-apm":
        return PywebrtcApmProcessor(delay_hint)
    if kind == "wrong-reference":
        return WrongReferenceProcessor(delay_hint)
    if kind == "aec":
        return AecAudioProcessor(delay_hint)
    if kind == "pyaec":
        return PyaecProcessor(False)
    if kind == "pyaec-pre":
        return PyaecProcessor(True)
    raise ValueError(f"unknown canceller: {kind}")


class StreamingFrameCanceller:
    """Exact frame adapter for arbitrary read sizes.

    The presenter starts with one frame of latency. From then on every requested
    block has enough output, so no zeros are inserted in the middle of a stream.
    """

    def __init__(self, processor: FrameProcessor):
        self.processor = processor
        self.frame_size = processor.frame_size
        self.near = np.zeros(0, dtype=np.float32)
        self.far = np.zeros(0, dtype=np.float32)
        self.echo = np.zeros(0, dtype=np.float32)
        self.output = deque()
        self.output_samples = 0
        self.primed_zeros = 0

    def _append_output(self, block: np.ndarray) -> None:
        data = np.asarray(block, dtype=np.float32)
        self.output.append(data)
        self.output_samples += len(data)

    def _take(self, size: int) -> np.ndarray:
        result = np.zeros(size, dtype=np.float32)
        filled = 0
        while filled < size and self.output:
            block = self.output[0]
            take = min(size - filled, len(block))
            result[filled : filled + take] = block[:take]
            filled += take
            if take == len(block):
                self.output.popleft()
            else:
                self.output[0] = block[take:]
            self.output_samples -= take
        return result

    def read(self, near: np.ndarray, far: np.ndarray, echo: np.ndarray, size: int) -> np.ndarray:
        process_stream = getattr(self.processor, "process_stream", None)
        if process_stream is not None:
            return np.asarray(process_stream(near, far, echo), dtype=np.float32)
        if self.primed_zeros < self.frame_size:
            count = self.frame_size - self.primed_zeros
            self._append_output(np.zeros(count, dtype=np.float32))
            self.primed_zeros += count
        self.near = np.concatenate([self.near, np.asarray(near, dtype=np.float32)])
        self.far = np.concatenate([self.far, np.asarray(far, dtype=np.float32)])
        self.echo = np.concatenate([self.echo, np.asarray(echo, dtype=np.float32)])
        count = min(len(self.near), len(self.far), len(self.echo)) // self.frame_size
        for _ in range(count):
            end = self.frame_size
            block = self.processor.process_frame(self.near[:end], self.far[:end], self.echo[:end])
            self._append_output(block)
            self.near = self.near[end:]
            self.far = self.far[end:]
            self.echo = self.echo[end:]
        if self.output_samples < size:
            raise AssertionError(f"frame adapter underrun: need {size} samples, have {self.output_samples}")
        return self._take(size)


# Compatibility name for callers of the earlier script.
make_canceller = make_processor


def run_direct(
    kind: str,
    mix: Mix,
    *,
    delay_hint: int = 0,
    incremental: bool = True,
) -> np.ndarray:
    """Run only the DSP over the whole stream, without VAD or STT."""
    processor = make_processor(kind, delay_hint)
    if not incremental:
        return processor.process_whole(mix.near, mix.far, mix.echo)
    length = len(mix.near)
    chunks = []
    for start in range(0, length, processor.frame_size):
        end = start + processor.frame_size
        near = np.zeros(processor.frame_size, dtype=np.float32)
        far = np.zeros(processor.frame_size, dtype=np.float32)
        echo = np.zeros(processor.frame_size, dtype=np.float32)
        near[: min(processor.frame_size, length - start)] = mix.near[start:end]
        far[: min(processor.frame_size, length - start)] = mix.far[start:end]
        echo[: min(processor.frame_size, length - start)] = mix.echo[start:end]
        chunks.append(processor.process_frame(near, far, echo))
    return np.concatenate(chunks)[:length].astype(np.float32)


def _erle_db(dry: np.ndarray, clean: np.ndarray) -> float:
    dry_energy = float(np.mean(np.asarray(dry, dtype=np.float64) ** 2)) + 1e-15
    clean_energy = float(np.mean(np.asarray(clean, dtype=np.float64) ** 2)) + 1e-15
    return float(10.0 * np.log10(dry_energy / clean_energy))


def echo_metrics(mix: Mix, clean: np.ndarray) -> EchoMetrics:
    window = RATE * ERLE_WINDOW_MS // 1000
    hop = RATE * ERLE_HOP_MS // 1000
    early_window = RATE * ERLE_WARMUP_MS // 1000
    values: list[tuple[int, float]] = []
    if len(clean) >= window:
        for start in range(0, len(clean) - window + 1, hop):
            end = start + window
            if rms(mix.far[start:end]) < FAR_ACTIVE_RMS:
                continue
            if rms(mix.near[start:end]) < DRY_ACTIVE_RMS:
                continue
            values.append((start, _erle_db(mix.near[start:end], clean[start:end])))
    early = [value for start, value in values if start + window <= early_window]
    later = [(start, value) for start, value in values if start >= early_window]
    ready_ms: int | None = None
    lost_ms: int | None = None
    consecutive = 0
    for start, value in values:
        if value >= ERLE_READY_DB:
            consecutive += 1
            if consecutive >= ERLE_READY_WINDOWS and ready_ms is None:
                ready_ms = (start + window) * 1000 // RATE
        else:
            consecutive = 0
        if ready_ms is not None and start + window >= ready_ms * RATE // 1000 and value < ERLE_KEEP_DB:
            if lost_ms is None:
                lost_ms = start * 1000 // RATE
    later_values = [value for _start, value in later]
    return EchoMetrics(
        active_windows=len(later),
        early_windows=len(early),
        median_db=float(np.median(later_values)) if later_values else 0.0,
        min_db=float(min(later_values)) if later_values else 0.0,
        early_median_db=float(np.median(early)) if early else 0.0,
        ready_ms=ready_ms,
        lost_ms=lost_ms,
    )


def near_metrics(mix: Mix, clean: np.ndarray) -> NearMetrics:
    active = np.abs(mix.command_target) > 0.0
    if not np.any(active):
        return NearMetrics(ratio_db=0.0, correlation=1.0)
    dry = mix.near[active].astype(np.float64)
    wet = clean[active].astype(np.float64)
    dry_rms = float(np.sqrt(np.mean(dry**2)) + 1e-12)
    wet_rms = float(np.sqrt(np.mean(wet**2)) + 1e-12)
    ratio = float(20.0 * np.log10(wet_rms / dry_rms))
    denominator = float(np.sqrt(np.sum(dry**2) * np.sum(wet**2)))
    correlation = float(np.sum(dry * wet) / denominator) if denominator > 1e-12 else 0.0
    return NearMetrics(ratio_db=ratio, correlation=correlation)


def synthetic_echo_control(kind: str, *, delay_hint: int = 0) -> tuple[EchoMetrics, NearMetrics]:
    """Fast pure-signal controls that do not load the speech models.

    Echo suppression is measured on an echo-only near signal. Near-end preservation
    is measured with the same active far reference and no acoustic echo.
    """
    rng = np.random.default_rng(701)
    t = np.arange(RATE * 6, dtype=np.float32) / RATE
    far = np.concatenate(
        [
            np.zeros(RATE, dtype=np.float32),
            0.08 * np.sin(2.0 * np.pi * 220.0 * t[: RATE * 4]).astype(np.float32),
            np.zeros(RATE, dtype=np.float32),
        ]
    )
    echo = np.zeros_like(far)
    echo[RATE : RATE * 5] = 0.03 * np.sin(2.0 * np.pi * 220.0 * t[: RATE * 4])
    command = np.zeros_like(far)
    command[RATE * 2 : RATE * 3] = 0.06 * np.sin(2.0 * np.pi * 330.0 * t[:RATE])
    echo_noise = rng.standard_normal(len(far)).astype(np.float32) * NOISE_FLOOR
    near_noise = rng.standard_normal(len(far)).astype(np.float32) * NOISE_FLOOR
    echo_mix = Mix(
        near=echo + echo_noise,
        far=far,
        echo=echo,
        command_target=np.zeros_like(far),
        noise=echo_noise,
    )
    near_mix = Mix(
        near=command + near_noise,
        far=far,
        echo=np.zeros_like(far),
        command_target=command,
        noise=near_noise,
    )
    echo_clean = run_direct(kind, echo_mix, delay_hint=delay_hint)
    near_clean = run_direct(kind, near_mix, delay_hint=delay_hint)
    return echo_metrics(echo_mix, echo_clean), near_metrics(near_mix, near_clean)


def service_canceller(kind: str, delay_hint: int = 0) -> StreamingFrameCanceller:
    return StreamingFrameCanceller(make_processor(kind, delay_hint))


class Capture:
    def __init__(self, mix: Mix, canceller: StreamingFrameCanceller):
        self.near = mix.near
        self.far = mix.far
        self.echo = mix.echo
        self.canceller = canceller
        self.pos = 0
        self.done = threading.Event()


class BenchStream:
    def __init__(self, capture: Capture):
        self.capture = capture

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size: int):
        capture = self.capture
        start = capture.pos
        capture.pos += size
        if start >= len(capture.near):
            capture.done.set()
            return np.zeros(size, dtype=np.float32), False
        near = np.zeros(size, dtype=np.float32)
        far = np.zeros(size, dtype=np.float32)
        echo = np.zeros(size, dtype=np.float32)
        take = min(size, len(capture.near) - start)
        near[:take] = capture.near[start : start + take]
        far[:take] = capture.far[start : start + take]
        echo[:take] = capture.echo[start : start + take]
        cleaned = capture.canceller.read(near, far, echo, size)
        return np.asarray(cleaned, dtype=np.float32), False


_ACTIVE: dict[str, Capture | None] = {"capture": None}


def fake_sd():
    class SD:
        def __init__(self):
            self.default = SimpleNamespace(device=(0, 1))

        @staticmethod
        def query_devices(index=None, kind=None):
            device = {
                "name": "Bench Input",
                "hostapi": 0,
                "default_samplerate": RATE,
                "max_input_channels": 1,
                "max_output_channels": 2,
            }
            if kind in ("input", "output") or index is not None:
                return dict(device)
            return [dict(device)]

        @staticmethod
        def query_hostapis():
            return [{"name": "Bench"}]

        @staticmethod
        def InputStream(**kwargs):
            return BenchStream(_ACTIVE["capture"])

    return SD()


def install_fake_audio() -> None:
    audio_io._sd = fake_sd  # type: ignore[assignment]


def synthesize_chunks(tts: TtsEngine, text: str, language: str, voice: str | None = None) -> np.ndarray:
    parts = []
    for chunk in split_speech(text) or [text]:
        samples, rate = tts.synthesize(chunk, language=language, voice=voice)
        parts.append(audio_io.resample_linear(samples, rate, RATE))
    return np.concatenate(parts).astype(np.float32)


def run_watch(mix: Mix, canceller: StreamingFrameCanceller, stt: SttEngine) -> bool:
    """Run the same capture, VAD, STT and stop matching path as the service.

    Return only whether a stop command matched. Transcript text is never retained,
    printed, logged or returned.
    """
    capture = Capture(mix, canceller)
    _ACTIVE["capture"] = capture
    config = {
        "inputDevice": "default",
        "silenceMs": STOP_WATCH_CAPTURE["silenceMs"],
        "maxUtteranceMs": STOP_WATCH_CAPTURE["maxUtteranceMs"],
        "minVoiceMs": MIN_WORDS_FOR_STOP,
    }
    while not capture.done.is_set():
        result = audio_io.record_utterance(config, capture.done, None)
        if result.cancelled or result.reason or result.audio is None:
            break
        raw_text = stt.transcribe(result.audio, languages=list(LANGUAGES)).text
        cleaned, _dropped = guard_transcript(
            raw_text,
            duration_ms=result.duration_ms,
            voiced_ms=result.voiced_ms,
            peak=result.peak,
            min_speech_ms=MIN_WORDS_FOR_STOP,
        )
        if match_stop_command(cleaned, speaking=True):
            return True
    return False


def command_gate_passes(echo_stops: int, plus6: int, zero: int, near_ok: bool) -> bool:
    return echo_stops == 0 and plus6 >= 9 and zero >= 7 and near_ok


def near_gate_passes(candidate: set[str], control: set[str]) -> bool:
    return len(control) == 11 and len(candidate) >= 11 and control <= candidate


def zero_far_gate_passes(candidate: set[str], control: set[str]) -> bool:
    return len(candidate) >= len(control) and control <= candidate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--canceller",
        choices=(
            "none",
            "passthrough",
            "oracle",
            "silence",
            "wrong-reference",
            "pywebrtc",
            "pywebrtc-apm",
            "aec",
            "pyaec",
            "pyaec-pre",
        ),
        default="none",
    )
    parser.add_argument(
        "--delay-hint",
        type=int,
        default=0,
        help="Buffer delay passed to APIs that expose one (0 selects the documented automatic estimate)",
    )
    parser.add_argument("--direct-only", action="store_true", help="Run signal metrics without loading STT")
    parser.add_argument("--controls-only", action="store_true", help="Run only the synthetic signal controls")
    args = parser.parse_args(argv)
    kind = "none" if args.canceller == "passthrough" else args.canceller

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.controls_only:
        failures = 0
        for name in ("passthrough", "oracle", "silence"):
            echo_value, near_value = synthetic_echo_control(name, delay_hint=args.delay_hint)
            expected_echo = name in ("oracle", "silence")
            expected_near = name in ("passthrough", "oracle")
            echo_pass = echo_value.passes
            near_pass = near_value.ratio_db > -6.0 and near_value.correlation > 0.8
            control_ok = echo_pass == expected_echo and near_pass == expected_near
            failures += int(not control_ok)
            print(
                f"control={name} erle_median={echo_value.median_db:.1f} "
                f"erle_min={echo_value.min_db:.1f} ready_ms={echo_value.ready_ms} "
                f"lost_ms={echo_value.lost_ms} near_db={near_value.ratio_db:.1f} "
                f"near_corr={near_value.correlation:.3f} expected_echo={'PASS' if expected_echo else 'FAIL'} "
                f"expected_near={'PASS' if expected_near else 'FAIL'} "
                f"control={'OK' if control_ok else 'BROKEN'}",
                flush=True,
            )
        return 0 if failures == 0 else 1

    log = lambda message: None  # noqa: E731
    # Default config, not the user's live file, so every run is comparable.
    config = normalize_config({})
    config["languages"] = list(LANGUAGES)
    print(
        f"canceller={kind} speed={config['speed']} echo_rms={ECHO_RMS} delay_ms={ECHO_DELAY_MS} "
        f"delay_hint_ms={args.delay_hint}",
        flush=True,
    )

    tts = TtsEngine(config, log)
    tts.load()
    stt = None if args.direct_only else SttEngine(config, log)
    if stt is not None:
        stt.load()
        print(f"stt={stt.device}/{stt.compute_type} tts={tts.engine}", flush=True)
    else:
        print(f"tts={tts.engine} direct_only=true", flush=True)

    references = {lang: synthesize_chunks(tts, ANSWERS[lang], lang) for lang in LANGUAGES}
    impulses = {lang: make_echo(references[lang], np.random.default_rng(1)) for lang in LANGUAGES}
    commands = {
        lang: [(synthesize_chunks(tts, text, lang, voice), text) for text, voice in COMMANDS[lang]]
        for lang in LANGUAGES
    }
    print(
        "reference_ms=" + ",".join(f"{lang}:{len(references[lang]) / RATE * 1000:.0f}" for lang in LANGUAGES),
        flush=True,
    )

    # Direct signal gate on the original echo-only fixture.
    echo_mix = build_mix(
        references["en"],
        impulses["en"],
        noise=np.random.default_rng(1000),
    )
    echo_clean = run_direct(kind, echo_mix, delay_hint=args.delay_hint)
    echo_value = echo_metrics(echo_mix, echo_clean)
    print(
        f"direct_echo windows={echo_value.active_windows} early_median_db={echo_value.early_median_db:.1f} "
        f"median_db={echo_value.median_db:.1f} min_db={echo_value.min_db:.1f} "
        f"ready_ms={echo_value.ready_ms} lost_ms={echo_value.lost_ms} "
        f"gate={'PASS' if echo_value.passes else 'FAIL'}",
        flush=True,
    )

    # Near-end signal measurement with active far reference and no echo.
    near_mix = build_mix(
        references["en"],
        None,
        command=commands["en"][0][0],
        position_s=COMMAND_POSITIONS_S[0],
        level_db=HEADPHONES_LEVEL_DB,
        noise=np.random.default_rng(2000),
    )
    near_clean = run_direct(kind, near_mix, delay_hint=args.delay_hint)
    near_value = near_metrics(near_mix, near_clean)
    print(
        f"direct_near ratio_db={near_value.ratio_db:.1f} correlation={near_value.correlation:.3f}",
        flush=True,
    )

    heldout_results: list[tuple[str, EchoMetrics]] = []
    for path_index, path in enumerate(HELDOUT_PATHS):
        path_echo = make_echo(references["en"], np.random.default_rng(4100 + path_index), path=path)
        path_mix = build_mix(references["en"], path_echo, noise=np.random.default_rng(4200 + path_index))
        path_clean = run_direct(kind, path_mix, delay_hint=args.delay_hint)
        path_value = echo_metrics(path_mix, path_clean)
        heldout_results.append((path.name, path_value))
        print(
            f"direct_heldout fixture={path.name} median_db={path_value.median_db:.1f} "
            f"min_db={path_value.min_db:.1f} ready_ms={path_value.ready_ms} lost_ms={path_value.lost_ms} "
            f"gate={'PASS' if path_value.passes else 'FAIL'}",
            flush=True,
        )
    heldout_signal_ok = all(value.passes for _name, value in heldout_results)

    direct_near_ok = near_value.ratio_db > -6.0 and near_value.correlation > 0.8
    print(f"direct_near_gate {'PASS' if direct_near_ok else 'FAIL'}", flush=True)
    if args.direct_only:
        passed = echo_value.passes and heldout_signal_ok and direct_near_ok
        print(
            f"DIRECT_GATE signal={'PASS' if passed else 'FAIL'} "
            f"heldout={'PASS' if heldout_signal_ok else 'FAIL'} "
            f"near={'PASS' if direct_near_ok else 'FAIL'}"
        )
        return 0 if passed else 1

    assert stt is not None
    install_fake_audio()

    def run_trial(mix: Mix, run_kind: str | None = None) -> bool:
        canceller = service_canceller(run_kind or kind, args.delay_hint)
        return run_watch(mix, canceller, stt)

    started = time.monotonic()
    results: list[TrialResult] = []

    echo_stops = 0
    for index in range(ECHO_ONLY_TRIALS):
        lang = LANGUAGES[index % len(LANGUAGES)]
        mix = build_mix(references[lang], impulses[lang], noise=np.random.default_rng(1000 + index))
        stopped = run_trial(mix)
        if stopped:
            echo_stops += 1
        results.append(TrialResult("echo_only", "development", f"echo-only-{index + 1}", 0.0, "only", stopped))
    print(f"echo-only answers: {echo_stops} / {ECHO_ONLY_TRIALS} stopped", flush=True)

    def trial_sets(
        group: str,
        echo: bool,
        level_db: int | None,
        far_zero: bool = False,
        run_kind: str | None = None,
    ) -> set[str]:
        passed: set[str] = set()
        for lang in LANGUAGES:
            for command_index, (command, _text) in enumerate(commands[lang]):
                for position in COMMAND_POSITIONS_S:
                    trial_id = f"{lang}-cmd{command_index + 1}-pos{position:.1f}"
                    reference = np.zeros_like(references[lang]) if far_zero else references[lang]
                    echo_data = None if not echo else impulses[lang]
                    mix = build_mix(
                        reference,
                        echo_data,
                        command=command,
                        position_s=position,
                        level_db=HEADPHONES_LEVEL_DB if level_db is None else level_db,
                        noise=np.random.default_rng(3000),
                    )
                    stopped = run_trial(mix, run_kind)
                    results.append(
                        TrialResult(
                            group,
                            "development",
                            trial_id,
                            position,
                            "none" if level_db is None else f"{level_db:+d}",
                            stopped,
                        )
                    )
                    if stopped:
                        passed.add(trial_id)
        return passed

    near_candidate = trial_sets("near_active", False, None)
    if kind in ("none", "oracle"):
        near_control = near_candidate
    else:
        near_control = trial_sets("near_control", False, None, run_kind="none")
    zero_candidate = trial_sets("zero_far", False, None, far_zero=True)
    if kind in ("none", "oracle"):
        zero_control = zero_candidate
    else:
        zero_control = trial_sets("zero_control", False, None, far_zero=True, run_kind="none")

    counts: dict[int, set[str]] = {level: set() for level in LEVELS_DB}
    for level in LEVELS_DB:
        counts[level] = trial_sets("double_talk", True, level)

    heldout_commands: dict[str, set[str]] = {}
    for path_index, path in enumerate(HELDOUT_PATHS):
        path_echo = make_echo(references["en"], np.random.default_rng(4100 + path_index), path=path)
        passed: set[str] = set()
        for lang in LANGUAGES:
            for command_index, (command, _text) in enumerate(commands[lang]):
                for position in COMMAND_POSITIONS_S:
                    trial_id = f"{lang}-cmd{command_index + 1}-pos{position:.1f}"
                    mix = build_mix(
                        references[lang],
                        path_echo,
                        command=command,
                        position_s=position,
                        level_db=6,
                        noise=np.random.default_rng(4300 + path_index),
                    )
                    stopped = run_trial(mix)
                    results.append(TrialResult("heldout_command", path.name, trial_id, position, "+6", stopped))
                    if stopped:
                        passed.add(trial_id)
        heldout_commands[path.name] = passed

    print(f"trials_done in {time.monotonic() - started:.1f}s", flush=True)
    print("signal gates:", flush=True)
    print(
        f"  echo_suppression {'PASS' if echo_value.passes else 'FAIL'} "
        f"median_db={echo_value.median_db:.1f} min_db={echo_value.min_db:.1f} "
        f"ready_ms={echo_value.ready_ms} lost_ms={echo_value.lost_ms}",
        flush=True,
    )
    print(
        f"  direct_near {'PASS' if direct_near_ok else 'FAIL'} "
        f"ratio_db={near_value.ratio_db:.1f} correlation={near_value.correlation:.3f}",
        flush=True,
    )
    print(
        f"  near_active {'PASS' if near_gate_passes(near_candidate, near_control) else 'FAIL'} "
        f"candidate={len(near_candidate)}/12 control={len(near_control)}/12 paired={len(near_control & near_candidate)}/12",
        flush=True,
    )
    print(
        f"  zero_far {'PASS' if zero_far_gate_passes(zero_candidate, zero_control) else 'FAIL'} "
        f"candidate={len(zero_candidate)}/12 control={len(zero_control)}/12",
        flush=True,
    )
    print(
        f"  heldout_signal {'PASS' if heldout_signal_ok else 'FAIL'} "
        + " ".join(f"{name}:{value.median_db:.1f}/{value.min_db:.1f}" for name, value in heldout_results),
        flush=True,
    )

    print("per-case commands (1 means the stop command matched):", flush=True)
    for group in (
        "near_active",
        "near_control",
        "zero_far",
        "zero_control",
        "double_talk",
        "heldout_command",
    ):
        rows = [item for item in results if item.group == group]
        if not rows:
            continue
        for item in rows:
            print(
                f"  {group} fixture={item.fixture} id={item.trial_id} pos={item.position_s:.1f} "
                f"level={item.level} stop={int(item.stopped)}",
                flush=True,
            )
    if echo_stops:
        for item in [entry for entry in results if entry.group == "echo_only" and entry.stopped]:
            print(f"  echo_only fixture={item.fixture} id={item.trial_id} false_stop=1", flush=True)

    print("setup                         heard/trials", flush=True)
    print(f"headphones active, no echo    {len(near_candidate):2d} / 12", flush=True)
    print(f"headphones zero far           {len(zero_candidate):2d} / 12", flush=True)
    for level in LEVELS_DB:
        label = f"voice {level:+d} dB vs echo" if level != 0 else "voice equal to echo"
        print(f"{label:<30}{len(counts[level]):2d} / 12", flush=True)
    for name, passed in heldout_commands.items():
        print(f"heldout {name} +6 dB            {len(passed):2d} / 12", flush=True)

    control_valid = len(near_control) == 11
    near_ok = near_gate_passes(near_candidate, near_control)
    zero_ok = zero_far_gate_passes(zero_candidate, zero_control)
    heldout_ok = heldout_signal_ok and all(len(passed) >= 9 for passed in heldout_commands.values())
    passed = (
        control_valid
        and echo_value.passes
        and direct_near_ok
        and command_gate_passes(echo_stops, len(counts[6]), len(counts[0]), near_ok)
        and zero_ok
        and heldout_ok
    )
    print(
        f"GATE control_valid={int(control_valid)} echo_stops={echo_stops} (need 0) "
        f"plus6={len(counts[6])}/12 (need >=9) zero={len(counts[0])}/12 (need >=7) "
        f"near={int(near_ok)} zero_far={int(zero_ok)} heldout={int(heldout_ok)}: "
        f"{'PASS' if passed else 'FAIL'}",
        flush=True,
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
