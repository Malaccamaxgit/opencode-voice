"""Microphone capture with endpointing, device selection and playback."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from .vad import WINDOW, create_detector

TARGET_RATE = 16000
FRAME_SECONDS = WINDOW / TARGET_RATE
START_TIMEOUT_SECONDS = 60.0
BEEP_RATE = 24000
BEEP_MS = 140
BEEP_HZ = 880.0
BEEP_AMPLITUDE = 0.2

# PortAudio must not open or close two streams at the same time. A stop command is heard
# during playback, so the microphone and the speaker streams now overlap.
_STREAM_LOCK = threading.Lock()
# Streams that exist now. Guarded by _STREAM_LOCK. Restarting PortAudio under one kills the process.
_open_streams = 0


def _stream_opened() -> None:
    global _open_streams
    _open_streams += 1


def _stream_closed() -> None:
    global _open_streams
    _open_streams = max(0, _open_streams - 1)


class AudioError(RuntimeError):
    pass


@dataclass
class CaptureResult:
    cancelled: bool = False
    audio: np.ndarray | None = None
    duration_ms: int = 0
    voiced_ms: int = 0
    peak: float = 0.0
    reason: str | None = None
    overflows: int = 0
    device: str = ""
    host_api: str = ""
    ended_at: float | None = None


def _sd():
    import sounddevice as sd  # imported lazily so tests can import this module headless

    return sd


def _lowpass(data: np.ndarray, rate: int, cutoff: float) -> np.ndarray:
    n = np.arange(-64, 65)
    kernel = np.sinc(2.0 * cutoff / rate * n) * np.hamming(len(n))
    return np.convolve(data, kernel / kernel.sum(), mode="same")


def resample_linear(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    data = np.asarray(samples, dtype=np.float32)
    if src_rate == dst_rate or len(data) == 0:
        return data.astype(np.float32, copy=False)
    if dst_rate < src_rate:
        # Without this filter, sound above the new Nyquist limit folds into speech.
        data = _lowpass(data, src_rate, 0.45 * dst_rate)
    n_out = max(1, int(round(len(data) * dst_rate / src_rate)))
    x_old = np.linspace(0.0, 1.0, len(data), endpoint=False)
    x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
    return np.interp(x_new, x_old, data).astype(np.float32)


def time_stretch(samples: np.ndarray, speed: float, sample_rate: int) -> np.ndarray:
    """Play samples `speed` times faster (or slower) without changing pitch (WSOLA).

    1.0 returns the input unchanged. speed 1.2 makes speech 20% shorter.
    """
    data = np.asarray(samples, dtype=np.float32).reshape(-1)
    factor = float(speed)
    if data.size == 0 or not math.isfinite(factor) or abs(factor - 1.0) < 0.01:
        return data
    factor = max(0.5, min(2.0, factor))
    frame = max(128, int(round(sample_rate * 0.040)))
    frame += frame % 2
    hop = frame // 2
    tolerance = max(1, int(round(sample_rate * 0.010)))
    window = np.hanning(frame + 1)[:-1].astype(np.float32)
    out_len = max(1, int(round(data.size / factor)))
    padded = np.concatenate([data, np.zeros(frame + tolerance, dtype=np.float32)])
    output = np.zeros(out_len + frame, dtype=np.float32)
    squares = np.concatenate([[0.0], np.cumsum(padded.astype(np.float64) ** 2)])
    previous = 0
    out_pos = 0
    index = 0
    while out_pos < out_len:
        # Each output frame is anchored to an absolute input position, so the
        # alignment offset cannot accumulate into drift and lose the ending.
        nominal = int(round(index * hop * factor))
        lo = max(0, nominal - tolerance)
        hi = min(padded.size - frame, nominal + tolerance)
        if lo > hi:
            break
        if index == 0:
            start = 0
        else:
            # Pick the input position near the nominal one whose first half best
            # matches the natural continuation of the frame just written.
            template = padded[previous + hop : previous + frame]
            region = padded[lo : hi + hop]
            corr = np.correlate(region, template, mode="valid")
            energy = squares[lo + hop : lo + hop + len(corr)] - squares[lo : lo + len(corr)]
            score = corr / np.sqrt(np.maximum(energy, 1e-12))
            near = np.flatnonzero(score >= float(np.max(score)) - 0.01)
            zero_offset = nominal - lo
            start = lo + int(near[np.argmin(np.abs(near - zero_offset))])
        output[out_pos : out_pos + frame] += padded[start : start + frame] * window
        previous = start
        out_pos += hop
        index += 1
    result = output[:out_len].copy()
    peak = float(np.max(np.abs(result))) if result.size else 0.0
    if peak > 0.99:
        result *= np.float32(0.99 / peak)
    return np.clip(result, -1.0, 1.0).astype(np.float32)


def rescan_devices() -> bool:
    """Refresh PortAudio's device list. Does nothing and returns False while a stream is open."""
    with _STREAM_LOCK:
        if _open_streams:
            return False
        sd = _sd()
        sd._terminate()
        sd._initialize()
    return True


def list_devices() -> dict[str, Any]:
    """Return input/output devices on the default host API (plus defaults)."""
    sd = _sd()
    try:
        devices = sd.query_devices()
        hostapis = sd.query_hostapis()
        default_in, default_out = sd.default.device
    except Exception as exc:  # PortAudio unavailable
        raise AudioError(f"audio device query failed: {exc}") from exc

    def default_host_api(kind: str) -> int | None:
        idx = default_in if kind == "input" else default_out
        if idx is None or idx < 0 or idx >= len(devices):
            return None
        return int(devices[idx]["hostapi"])

    def collect(kind: str) -> list[dict[str, Any]]:
        key = "max_input_channels" if kind == "input" else "max_output_channels"
        preferred_api = default_host_api(kind)
        rows: list[dict[str, Any]] = []
        for i, dev in enumerate(devices):
            if int(dev.get(key, 0)) <= 0:
                continue
            if preferred_api is not None and int(dev.get("hostapi", -1)) != preferred_api:
                continue
            host = hostapis[int(dev["hostapi"])]["name"] if int(dev["hostapi"]) < len(hostapis) else ""
            rows.append(
                {
                    "index": i,
                    "name": str(dev["name"]),
                    "hostApi": host,
                    "channels": int(dev[key]),
                    "defaultSampleRate": int(dev.get("default_samplerate") or 0),
                    "default": i == (default_in if kind == "input" else default_out),
                }
            )
        return rows

    inputs = collect("input")
    outputs = collect("output")
    return {"inputs": inputs, "outputs": outputs}


def _device_info(kind: str, index: int | None) -> dict[str, Any]:
    sd = _sd()
    if index is None:
        return dict(sd.query_devices(kind=kind))
    return dict(sd.query_devices(index))


def _host_api_name(devices: list[Any], hostapis: list[Any], dev: dict[str, Any]) -> str:
    try:
        index = int(dev.get("hostapi", -1))
        if 0 <= index < len(hostapis):
            return str(hostapis[index].get("name", ""))
    except Exception:
        pass
    return ""


def resolve_device(kind: str, pattern: str) -> tuple[int | None, dict[str, Any]]:
    """Resolve 'default', an exact device name, or an unambiguous substring.

    Missing pinned devices raise AudioError instead of silently using another
    microphone or speaker.
    """
    sd = _sd()
    raw = (pattern or "default").strip()
    try:
        if not raw or raw.lower() == "default":
            return None, _device_info(kind, None)
        devices = list(sd.query_devices())
        hostapis = list(sd.query_hostapis())
        default_idx = sd.default.device[0 if kind == "input" else 1]
        default_api = (
            int(devices[default_idx]["hostapi"])
            if default_idx is not None and 0 <= default_idx < len(devices)
            else None
        )
        key = "max_input_channels" if kind == "input" else "max_output_channels"
        usable = [(i, dict(dev)) for i, dev in enumerate(devices) if int(dev.get(key, 0)) > 0]
        lowered = raw.lower()

        def choose(matches: list[tuple[int, dict[str, Any]]]) -> tuple[int, dict[str, Any]] | None:
            if not matches:
                return None
            if len(matches) == 1:
                return matches[0]
            preferred = [item for item in matches if int(item[1].get("hostapi", -1)) == default_api]
            if len(preferred) == 1:
                return preferred[0]
            names = ", ".join(f"{dev.get('name')} [{_host_api_name(devices, hostapis, dev)}]" for _, dev in matches)
            raise AudioError(
                f'pinned {kind} device "{raw}" matches multiple devices: {names}. '
                "Use one exact device name from the picker."
            )

        exact = choose([item for item in usable if str(item[1]["name"]).lower() == lowered])
        if exact is not None:
            return exact[0], exact[1]
        partial = choose([item for item in usable if lowered and lowered in str(item[1]["name"]).lower()])
        if partial is not None:
            return partial[0], partial[1]
        raise AudioError(f'pinned {kind} device "{raw}" was not found. Choose an available device in Voice settings.')
    except AudioError:
        raise
    except Exception as exc:
        raise AudioError(f"device resolution failed: {exc}") from exc


def _open_input_stream(idx: int | None, native_rate: int):
    """Open at 16 kHz so Windows resamples. Fall back to the native rate."""
    sd = _sd()
    error: Exception | None = None
    for rate in dict.fromkeys((TARGET_RATE, native_rate)):
        block = max(1, int(round(rate * FRAME_SECONDS)))
        try:
            stream = sd.InputStream(device=idx, channels=1, samplerate=rate, dtype="float32", blocksize=block)
            return stream, rate, block
        except Exception as exc:
            error = exc
    raise AudioError(f"cannot open microphone: {error}") from error


@contextmanager
def _running(stream: Any):
    """`with stream:`, but starting and closing under the PortAudio lock."""
    with _STREAM_LOCK:
        try:
            stream.__enter__()
        except BaseException:
            # A stream whose start fails still holds the device until it is closed.
            try:
                stream.close()
            except Exception:
                pass
            _stream_closed()
            raise
    try:
        yield stream
    finally:
        with _STREAM_LOCK:
            try:
                stream.__exit__(None, None, None)
            finally:
                _stream_closed()


def record_utterance(
    config: dict[str, Any],
    cancel_event: threading.Event,
    log: Callable[..., None] | None = None,
    start_timeout_s: float = START_TIMEOUT_SECONDS,
    detector: Callable[[np.ndarray], float] | None = None,
    external_stream: Any | None = None,
) -> CaptureResult:
    """Record until about silenceMs of silence, then return 16 kHz mono audio."""

    def info(msg: str) -> None:
        if log:
            log(msg)

    idx: int | None = None
    if external_stream is None:
        try:
            idx, dev = resolve_device("input", str(config.get("inputDevice", "default")))
        except AudioError as exc:
            return CaptureResult(cancelled=False, reason=f"device_error: {exc}")
        dev_name = str(dev.get("name", "default"))
        host_api = ""
        try:
            hostapis = _sd().query_hostapis()
            host_api = _host_api_name(list(_sd().query_devices()), list(hostapis), dev)
        except Exception:
            host_api = ""
        native = int(dev.get("default_samplerate") or 44100)
        if not (8000 <= native <= 96000):
            native = 44100
    else:
        dev_name = str(getattr(external_stream, "device", "windows-aec"))
        host_api = "Windows communications AEC"
        native = int(getattr(external_stream, "rate", 0) or TARGET_RATE)
    silence_target = float(config.get("silenceMs", 1200))
    min_voice = float(config.get("minVoiceMs", 160))
    max_utterance = float(config.get("maxUtteranceMs", 60000))
    # Build the detector before the microphone is opened, so a detector failure never leaks a stream.
    detect = detector or create_detector()
    speech_start = float(detect.speech_start)
    speech_continue = float(detect.speech_continue)
    if external_stream is None:
        try:
            with _STREAM_LOCK:
                stream, sr, chunk = _open_input_stream(idx, native)
                _stream_opened()
        except AudioError as exc:
            return CaptureResult(cancelled=False, reason=f"device_error: {exc}", device=dev_name, host_api=host_api)
    else:
        stream = external_stream
        sr = native
        chunk = max(1, int(round(sr * FRAME_SECONDS)))
    info(f"listening on input device [{idx if idx is not None else 'default'}] {dev_name} at {sr} Hz")
    in_speech = False
    pre_roll: deque[np.ndarray] = deque(maxlen=max(1, int(round(0.30 / FRAME_SECONDS))))
    frames: list[np.ndarray] = []
    voiced_ms = 0.0
    silence_ms = 0.0
    total_ms = 0.0
    overflows = 0
    started = time.monotonic()

    try:
        with _running(stream) if external_stream is None else nullcontext(stream):
            while True:
                if cancel_event.is_set():
                    return CaptureResult(cancelled=True, reason="cancelled", device=dev_name, host_api=host_api)
                try:
                    if external_stream is not None:
                        data = external_stream.read(chunk)
                        overflow = False
                    else:
                        data, overflow = stream.read(chunk)
                except Exception as exc:
                    return CaptureResult(
                        cancelled=False,
                        reason=f"device_error: stream read failed: {exc}",
                        overflows=overflows,
                        device=dev_name,
                        host_api=host_api,
                    )
                if overflow:
                    overflows += 1
                x = np.asarray(data, dtype=np.float32).reshape(-1)
                if len(x) == 0:
                    continue
                frame_len_ms = len(x) / sr * 1000.0
                window = x if sr == TARGET_RATE else resample_linear(x, sr, TARGET_RATE)
                if len(window) != WINDOW:
                    window = np.pad(window, (0, max(0, WINDOW - len(window))))[:WINDOW]
                probability = detect(window)
                if not in_speech:
                    pre_roll.append(x)
                    if probability >= speech_start:
                        in_speech = True
                        frames = list(pre_roll)
                        voiced_ms = frame_len_ms
                        silence_ms = 0.0
                        total_ms = frame_len_ms * len(frames)
                    elif time.monotonic() - started > start_timeout_s:
                        return CaptureResult(
                            cancelled=False,
                            reason="no_speech_timeout",
                            overflows=overflows,
                            device=dev_name,
                            host_api=host_api,
                        )
                else:
                    frames.append(x)
                    total_ms += frame_len_ms
                    if probability < speech_continue:
                        silence_ms += frame_len_ms
                    else:
                        voiced_ms += frame_len_ms
                        silence_ms = 0.0
                    if silence_ms >= silence_target or total_ms >= max_utterance:
                        if voiced_ms >= min_voice:
                            break
                        # Too short to be speech: keep listening.
                        in_speech = False
                        frames = []
                        voiced_ms = 0.0
                        silence_ms = 0.0
                        total_ms = 0.0
                        pre_roll.clear()
    except AudioError:
        raise
    except Exception as exc:
        return CaptureResult(
            cancelled=False,
            reason=f"device_error: {exc}",
            overflows=overflows,
            device=dev_name,
            host_api=host_api,
        )

    if not frames:
        return CaptureResult(
            cancelled=False,
            reason="no_speech_timeout",
            overflows=overflows,
            device=dev_name,
            host_api=host_api,
        )
    audio = np.concatenate(frames).astype(np.float32)
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    audio16 = resample_linear(audio, sr, TARGET_RATE)
    duration_ms = int(round(len(audio) / sr * 1000.0))
    info(
        f"captured {duration_ms} ms, voiced {int(voiced_ms)} ms, peak {peak:.4f} overflows {overflows} from {dev_name}"
    )
    return CaptureResult(
        cancelled=False,
        audio=audio16,
        duration_ms=duration_ms,
        voiced_ms=int(voiced_ms),
        peak=peak,
        overflows=overflows,
        device=dev_name,
        host_api=host_api,
        ended_at=time.monotonic(),
    )


def beep_samples(
    rate: int = BEEP_RATE,
    duration_ms: int = BEEP_MS,
    frequency: float = BEEP_HZ,
    amplitude: float = BEEP_AMPLITUDE,
) -> np.ndarray:
    """A short in-memory sine tone with fades, used as an output device check."""
    count = max(1, int(round(rate * duration_ms / 1000.0)))
    t = np.arange(count, dtype=np.float32) / float(rate)
    wave = np.sin(2.0 * np.pi * frequency * t).astype(np.float32) * float(amplitude)
    fade = min(int(rate * 0.012), count // 4)
    if fade > 0:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        wave[:fade] *= ramp
        wave[-fade:] *= ramp[::-1]
    return wave.astype(np.float32)


def _device_channels(info: dict[str, Any]) -> int:
    max_out = int(info.get("max_output_channels") or 1)
    return 1 if max_out < 2 else 2


class PartialPlaybackError(AudioError):
    """Output failed after some audio was already written."""


def _native_format(dev: dict[str, Any]) -> tuple[int, int]:
    out_sr = int(dev.get("default_samplerate") or 44100)
    if not (8000 <= out_sr <= 192000):
        out_sr = 44100
    return out_sr, _device_channels(dev)


def _output_payload(samples: np.ndarray, sample_rate: int, out_sr: int, channels: int):
    data = resample_linear(samples, sample_rate, out_sr)
    if channels > 1:
        data = np.repeat(data[:, None], channels, axis=1)
    block = max(1, int(out_sr * 0.05))
    return data, block


def play_audio(
    samples: np.ndarray,
    sample_rate: int,
    config: dict[str, Any],
    stop_event: threading.Event,
    log: Callable[..., None] | None = None,
    *,
    on_fallback: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Play mono float32 samples and report the device actually used."""
    sd = _sd()
    device_index, dev = resolve_device("output", str(config.get("outputDevice", "default")))
    requested_name = str(dev.get("name", "default"))

    def attempt(idx: int | None, device_info: dict[str, Any]) -> int:
        """Try the synthesis rate in mono first, then the device's native format."""
        native_sr, native_channels = _native_format(device_info)
        formats = [(sample_rate, 1)]
        if (native_sr, native_channels) != formats[0]:
            formats.append((native_sr, native_channels))
        last_exc: Exception | None = None
        for out_sr, channels in formats:
            if not (8000 <= out_sr <= 192000):
                continue
            data, block = _output_payload(samples, sample_rate, out_sr, channels)
            stream = None
            opened = False
            written = 0
            try:
                with _STREAM_LOCK:
                    stream = sd.OutputStream(
                        device=idx,
                        channels=channels,
                        samplerate=out_sr,
                        dtype="float32",
                        blocksize=block,
                    )
                    _stream_opened()
                    stream.start()
                opened = True
                for start in range(0, len(data), block):
                    if stop_event.is_set():
                        break
                    stream.write(np.ascontiguousarray(data[start : start + block]))
                    written += 1
                return written
            except Exception as exc:
                if written > 0:
                    raise PartialPlaybackError(f"playback failed after {written} blocks: {exc}") from exc
                last_exc = exc
            finally:
                if stream is not None:
                    try:
                        if opened:
                            if stop_event.is_set():
                                stream.abort()
                            else:
                                stream.stop()
                    except Exception:
                        pass
                    try:
                        with _STREAM_LOCK:
                            try:
                                stream.close()
                            finally:
                                _stream_closed()
                    except Exception:
                        pass
        raise last_exc or AudioError("no usable output format")

    fallback = False
    warning_text: str | None = None
    actual_name = requested_name
    try:
        blocks = attempt(device_index, dev)
    except PartialPlaybackError:
        raise
    except Exception as first_exc:
        if device_index is None:
            raise AudioError(f"playback failed: {first_exc}") from first_exc
        fallback_dev = _device_info("output", None)
        actual_name = str(fallback_dev.get("name", "default"))
        warning_text = (
            f'pinned output device "{requested_name}" failed to open ({first_exc}); using Windows default {actual_name}'
        )
        if callable(on_fallback):
            on_fallback()
        if log:
            log(f"WARN {warning_text}")
        try:
            blocks = attempt(None, fallback_dev)
        except Exception as second_exc:
            raise AudioError(f"playback failed: {first_exc}; default: {second_exc}") from second_exc
        fallback = True
    if log:
        suffix = " fallback=true" if fallback else ""
        log(
            f"playing on output device [{device_index if device_index is not None else 'default'}] {actual_name}{suffix}"
        )
    return {
        "device": actual_name,
        "requested": requested_name,
        "fallback": fallback,
        "warning": warning_text,
        "blocks": blocks,
    }
