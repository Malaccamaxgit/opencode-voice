import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from daemon import audio_io
from daemon import cuda as cuda_mod
from daemon.vad import SileroDetector


class FakeInputSD:
    def __init__(self, devices, default=(0, 2)):
        self.devices = devices
        self.default = SimpleNamespace(device=default)

    def query_devices(self, index=None, kind=None):
        if kind == "input":
            return dict(self.devices[self.default.device[0]])
        if kind == "output":
            return dict(self.devices[self.default.device[1]])
        if index is not None:
            return dict(self.devices[index])
        return [dict(item) for item in self.devices]

    def query_hostapis(self):
        return [{"name": "WASAPI"}]


class FakeStream:
    """Play scripted blocks, then silence. Each item is (samples, overflow)."""

    def __init__(self, blocks):
        self.blocks = list(blocks)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size):
        if self.blocks:
            return self.blocks.pop(0)
        return np.zeros(size, dtype=np.float32), False


class LevelDetector:
    speech_start = 0.5
    speech_continue = 0.35

    def __call__(self, window):
        return 1.0 if float(np.max(np.abs(window))) > 0.1 else 0.0


class ConstantDetector:
    speech_start = 0.5
    speech_continue = 0.35

    def __init__(self, value):
        self.value = value

    def __call__(self, window):
        return self.value


class ScriptedDetector:
    def __init__(self, probabilities, *, speech_start=0.5, speech_continue=0.35):
        self.probabilities = iter(probabilities)
        self.speech_start = speech_start
        self.speech_continue = speech_continue

    def __call__(self, window):
        return next(self.probabilities, 0.0)


def capture(monkeypatch, blocks, *, rate=16000, start_timeout_s=1.0, detector=None, **config):
    monkeypatch.setattr(
        audio_io,
        "resolve_device",
        lambda kind, pattern: (0, {"name": "Fake Mic", "hostapi": 0, "default_samplerate": rate}),
    )
    size = int(round(rate * audio_io.FRAME_SECONDS))
    monkeypatch.setattr(audio_io, "_open_input_stream", lambda idx, native: (FakeStream(blocks), rate, size))
    monkeypatch.setattr(audio_io, "_sd", lambda: FakeInputSD([{"name": "Fake Mic", "hostapi": 0}], (0, 0)))
    settings = {"silenceMs": 320, "minVoiceMs": 160, "maxUtteranceMs": 5000, **config}
    return audio_io.record_utterance(
        settings,
        threading.Event(),
        lambda *_: None,
        start_timeout_s=start_timeout_s,
        detector=detector or LevelDetector(),
    )


LOUD = np.full(512, 0.2, dtype=np.float32)
QUIET = np.zeros(512, dtype=np.float32)


def test_voiced_time_excludes_trailing_silence_and_tracks_overflow(monkeypatch):
    blocks = [(QUIET, False)] * 12 + [(LOUD, i == 0) for i in range(12)]
    result = capture(monkeypatch, blocks)
    assert result.cancelled is False and result.reason is None
    assert result.voiced_ms == 12 * 32
    assert result.duration_ms >= result.voiced_ms + 320
    assert result.overflows == 1
    assert result.device == "Fake Mic"
    assert result.host_api == "WASAPI"


def test_capture_result_records_when_capture_ended(monkeypatch):
    before = time.monotonic()
    result = capture(monkeypatch, [(LOUD, False)] * 12 + [(QUIET, False)] * 12)
    after = time.monotonic()
    assert result.ended_at is not None
    assert before <= result.ended_at <= after


def test_click_plus_silence_is_not_captured_as_speech(monkeypatch):
    result = capture(monkeypatch, [(LOUD, False)], start_timeout_s=0.02)
    assert result.audio is None
    assert result.reason == "no_speech_timeout"


def test_short_reply_is_kept(monkeypatch):
    result = capture(monkeypatch, [(QUIET, False)] * 5 + [(LOUD, False)] * 6)
    assert result.reason is None
    assert result.voiced_ms == 192


def test_utterance_stops_at_the_maximum_length(monkeypatch):
    result = capture(monkeypatch, [(LOUD, False)] * 500, maxUtteranceMs=1000)
    assert 1000 <= result.duration_ms <= 1100


def test_native_rate_capture_is_resampled(monkeypatch):
    loud = np.full(1536, 0.2, dtype=np.float32)
    result = capture(monkeypatch, [(loud, False)] * 10, rate=48000)
    assert result.reason is None
    assert abs(len(result.audio) / 16000 * 1000 - result.duration_ms) < 5


def test_real_detector_ignores_steady_noise(monkeypatch):
    rng = np.random.default_rng(0)
    blocks = [(rng.normal(0, 0.03, 512).astype(np.float32), False) for _ in range(200)]
    result = capture(monkeypatch, blocks, start_timeout_s=0.0, detector=SileroDetector())
    assert result.reason == "no_speech_timeout"


def test_detector_thresholds_control_when_speech_starts_and_stops(monkeypatch):
    blocks = [(LOUD, False)] * 40
    never_starts = capture(
        monkeypatch,
        blocks,
        start_timeout_s=0.02,
        detector=ScriptedDetector([0.75] * 12, speech_start=0.8, speech_continue=0.7),
    )
    assert never_starts.reason == "no_speech_timeout"
    starts_lower = capture(
        monkeypatch,
        blocks,
        detector=ScriptedDetector([0.3] * 6 + [0.05] * 20, speech_start=0.2, speech_continue=0.1),
    )
    assert starts_lower.reason is None
    assert starts_lower.voiced_ms == 6 * 32


def test_silero_detectors_share_the_session_and_keep_their_own_state():
    first = SileroDetector()
    second = SileroDetector()
    assert first._session is second._session
    first(np.full(512, 0.05, dtype=np.float32))
    assert np.any(first._h != 0) or np.any(first._c != 0)
    assert not np.any(second._h)
    assert not np.any(second._c)
    assert not np.any(second._context)


def test_downsampling_removes_sound_above_the_new_limit():
    tone = np.sin(2 * np.pi * 10000 * np.arange(48000) / 48000).astype(np.float32)
    speech = np.sin(2 * np.pi * 1000 * np.arange(48000) / 48000).astype(np.float32)
    assert float(np.sqrt(np.mean(audio_io.resample_linear(tone, 48000, 16000) ** 2))) < 0.02
    assert float(np.sqrt(np.mean(audio_io.resample_linear(speech, 48000, 16000) ** 2))) > 0.65


def test_microphone_falls_back_to_the_native_rate(monkeypatch):
    opened = []

    class SD:
        @staticmethod
        def InputStream(**kwargs):
            opened.append(kwargs["samplerate"])
            if kwargs["samplerate"] == 16000:
                raise RuntimeError("Invalid sample rate")
            return "stream"

    monkeypatch.setattr(audio_io, "_sd", lambda: SD)
    assert audio_io._open_input_stream(1, 48000) == ("stream", 48000, 1536)
    assert opened == [16000, 48000]


def test_input_stream_is_closed_when_it_cannot_start(monkeypatch):
    class FailingStream:
        def __init__(self):
            self.closed = 0

        def __enter__(self):
            raise RuntimeError("device busy")

        def close(self):
            self.closed += 1

    stream = FailingStream()
    monkeypatch.setattr(
        audio_io,
        "resolve_device",
        lambda kind, pattern: (0, {"name": "Fake Mic", "hostapi": 0, "default_samplerate": 16000}),
    )
    monkeypatch.setattr(audio_io, "_open_input_stream", lambda idx, native: (stream, 16000, 512))
    monkeypatch.setattr(audio_io, "_sd", lambda: FakeInputSD([{"name": "Fake Mic", "hostapi": 0}], (0, 0)))
    result = audio_io.record_utterance(
        {"silenceMs": 320, "minVoiceMs": 160, "maxUtteranceMs": 5000},
        threading.Event(),
        lambda *_: None,
        detector=ConstantDetector(0.0),
    )
    assert result.reason.startswith("device_error:")
    assert stream.closed == 1


def test_a_detector_failure_opens_no_microphone(monkeypatch):
    opened = []

    class Stream:
        closed = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            self.closed += 1

    monkeypatch.setattr(
        audio_io,
        "resolve_device",
        lambda kind, pattern: (0, {"name": "Fake Mic", "hostapi": 0, "default_samplerate": 16000}),
    )
    monkeypatch.setattr(audio_io, "_sd", lambda: FakeInputSD([{"name": "Fake Mic", "hostapi": 0}], (0, 0)))
    monkeypatch.setattr(audio_io, "_open_input_stream", lambda idx, native: opened.append(Stream()))
    monkeypatch.setattr(audio_io, "create_detector", lambda: (_ for _ in ()).throw(RuntimeError("vad unavailable")))
    with pytest.raises(RuntimeError, match="vad unavailable"):
        audio_io.record_utterance(
            {"silenceMs": 320, "minVoiceMs": 160, "maxUtteranceMs": 5000}, threading.Event(), lambda *_: None
        )
    assert opened == []


def test_device_resolution_prefers_exact_and_rejects_ambiguous_pins(monkeypatch):
    devices = [
        {
            "name": "Microphone A",
            "hostapi": 0,
            "max_input_channels": 1,
            "max_output_channels": 0,
            "default_samplerate": 48000,
        },
        {
            "name": "Microphone B",
            "hostapi": 0,
            "max_input_channels": 1,
            "max_output_channels": 0,
            "default_samplerate": 48000,
        },
        {
            "name": "Speakers X",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 2,
            "default_samplerate": 48000,
        },
        {
            "name": "Speakers Y",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 2,
            "default_samplerate": 48000,
        },
    ]
    fake = FakeInputSD(devices, (0, 2))
    monkeypatch.setattr(audio_io, "_sd", lambda: fake)
    idx, dev = audio_io.resolve_device("input", "Microphone A")
    assert idx == 0 and dev["name"] == "Microphone A"
    with pytest.raises(audio_io.AudioError, match="matches multiple devices"):
        audio_io.resolve_device("input", "microphone")
    with pytest.raises(audio_io.AudioError, match="was not found"):
        audio_io.resolve_device("output", "Missing DAC")
    idx, dev = audio_io.resolve_device("output", "default")
    assert idx is None and dev["name"] == "Speakers X"


def test_output_fallback_rebuilds_format_for_default_device(monkeypatch):
    streams = []
    fallback_calls = []
    devices = [
        {
            "name": "Pinned DAC",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 2,
            "default_samplerate": 48000,
        },
        {
            "name": "Default Output",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 1,
            "default_samplerate": 44100,
        },
    ]
    fake = FakeInputSD(devices, (0, 1))
    opened = []

    class OutputStream:
        def __init__(self, device, channels, samplerate, dtype, blocksize):
            opened.append({"device": device, "channels": channels, "rate": samplerate})
            self.writes = 0
            streams.append(self)
            if device == 0:
                raise RuntimeError("pinned open failed")

        def start(self):
            return None

        def stop(self):
            return None

        def close(self):
            return None

        def write(self, data):
            self.writes += 1

    fake.OutputStream = OutputStream
    monkeypatch.setattr(audio_io, "_sd", lambda: fake)
    logs = []
    result = audio_io.play_audio(
        np.ones(24000, dtype=np.float32),
        24000,
        {"outputDevice": "Pinned DAC"},
        threading.Event(),
        lambda message: logs.append(str(message)),
        on_fallback=lambda: fallback_calls.append(sum(stream.writes for stream in streams)),
    )
    assert result["fallback"] is True
    assert result["device"] == "Default Output"
    assert "Pinned DAC" in result["warning"]
    assert opened[0] == {"device": 0, "channels": 1, "rate": 24000}
    assert {"device": 0, "channels": 2, "rate": 48000} in opened
    assert opened[-1] == {"device": None, "channels": 1, "rate": 24000}
    assert any("fallback=true" in line for line in logs)
    assert fallback_calls == [0]


def test_output_refusing_24k_uses_native_rate_on_the_same_device(monkeypatch):
    devices = [
        {
            "name": "Pinned DAC",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 2,
            "default_samplerate": 48000,
        },
    ]
    fake = FakeInputSD(devices, (0, 0))
    opened = []

    class OutputStream:
        def __init__(self, device, channels, samplerate, dtype, blocksize):
            opened.append({"device": device, "channels": channels, "rate": samplerate})
            if samplerate == 24000:
                raise RuntimeError("Invalid sample rate")
            self.writes = 0

        def start(self):
            return None

        def stop(self):
            return None

        def close(self):
            return None

        def write(self, data):
            self.writes += 1

    fake.OutputStream = OutputStream
    monkeypatch.setattr(audio_io, "_sd", lambda: fake)
    result = audio_io.play_audio(
        np.ones(24000, dtype=np.float32),
        24000,
        {"outputDevice": "Pinned DAC"},
        threading.Event(),
        lambda *_: None,
    )
    assert result["fallback"] is False
    assert result["device"] == "Pinned DAC"
    assert result["blocks"] > 0
    assert opened == [
        {"device": 0, "channels": 1, "rate": 24000},
        {"device": 0, "channels": 2, "rate": 48000},
    ]


def test_hush_aborts_the_stream_instead_of_draining_it(monkeypatch):
    devices = [
        {
            "name": "Pinned DAC",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 1,
            "default_samplerate": 24000,
        },
    ]
    fake = FakeInputSD(devices, (0, 0))
    stop = threading.Event()
    calls = []

    class OutputStream:
        def __init__(self, device, channels, samplerate, dtype, blocksize):
            self.blocksize = blocksize

        def start(self):
            return None

        def write(self, data):
            stop.set()

        def stop(self):
            calls.append("stop")

        def abort(self):
            calls.append("abort")

        def close(self):
            calls.append("close")

    fake.OutputStream = OutputStream
    monkeypatch.setattr(audio_io, "_sd", lambda: fake)
    result = audio_io.play_audio(
        np.ones(24000, dtype=np.float32),
        24000,
        {"outputDevice": "Pinned DAC"},
        stop,
        lambda *_: None,
    )
    assert calls == ["abort", "close"]
    assert result["blocks"] == 1


def test_partial_output_failure_never_restarts_on_default(monkeypatch):
    devices = [
        {
            "name": "Pinned DAC",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 1,
            "default_samplerate": 8000,
        },
        {
            "name": "Default Output",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 1,
            "default_samplerate": 8000,
        },
    ]
    fake = FakeInputSD(devices, (0, 1))
    opened = []

    class OutputStream:
        def __init__(self, device, channels, samplerate, dtype, blocksize):
            opened.append(device)
            self.writes = 0

        def start(self):
            return None

        def stop(self):
            return None

        def close(self):
            return None

        def write(self, data):
            self.writes += 1
            if self.writes >= 2:
                raise RuntimeError("write failed midstream")

    fake.OutputStream = OutputStream
    monkeypatch.setattr(audio_io, "_sd", lambda: fake)
    with pytest.raises(audio_io.PartialPlaybackError):
        audio_io.play_audio(
            np.ones(3200, dtype=np.float32),
            8000,
            {"outputDevice": "Pinned DAC"},
            threading.Event(),
            lambda *_: None,
        )
    assert opened == [0]


def test_cuda_dll_directory_handles_are_retained(monkeypatch, tmp_path):
    cuda_dir = tmp_path / "cuda-bin"
    cuda_dir.mkdir()
    handle = object()
    monkeypatch.setattr(cuda_mod, "cuda_bin_dir", lambda: cuda_dir)
    monkeypatch.setattr(cuda_mod.os, "add_dll_directory", lambda path: handle)
    monkeypatch.setenv("PATH", "C:\\Windows\\System32")
    cuda_mod._DLL_DIRECTORY_HANDLES.clear()
    added = cuda_mod.add_cuda_dll_dirs()
    assert str(cuda_dir) in added
    assert handle in cuda_mod._DLL_DIRECTORY_HANDLES


def test_beep_signal_is_short_faded_and_bounded():
    samples = audio_io.beep_samples()
    assert samples.dtype == np.float32
    duration_ms = len(samples) / audio_io.BEEP_RATE * 1000.0
    assert 100.0 <= duration_ms <= 200.0
    assert float(np.max(np.abs(samples))) <= 0.21
    assert abs(float(samples[0])) < 0.001
    assert abs(float(samples[-1])) < 0.001
    assert audio_io.BEEP_AMPLITUDE <= 0.25


def test_rescan_devices_restarts_portaudio(monkeypatch):
    calls = []

    class SD:
        @staticmethod
        def _terminate():
            calls.append("terminate")

        @staticmethod
        def _initialize():
            calls.append("initialize")

    monkeypatch.setattr(audio_io, "_sd", lambda: SD)
    audio_io.rescan_devices()
    assert calls == ["terminate", "initialize"]


def _rescan_recorder():
    calls = []

    class SD:
        @staticmethod
        def _terminate():
            calls.append("terminate")

        @staticmethod
        def _initialize():
            calls.append("initialize")

    return calls, SD


def test_rescan_devices_refuses_while_an_input_stream_is_open(monkeypatch):
    calls, SD = _rescan_recorder()
    entered = threading.Event()
    release = threading.Event()

    class BlockingStream(FakeStream):
        def __enter__(self):
            entered.set()
            return self

        def read(self, size):
            release.wait(2)
            raise RuntimeError("stream ended")

    monkeypatch.setattr(
        audio_io,
        "resolve_device",
        lambda kind, pattern: (0, {"name": "Fake Mic", "hostapi": 0, "default_samplerate": 16000}),
    )
    size = int(round(16000 * audio_io.FRAME_SECONDS))
    monkeypatch.setattr(audio_io, "_open_input_stream", lambda idx, native: (BlockingStream([]), 16000, size))
    monkeypatch.setattr(
        audio_io,
        "_sd",
        lambda: SimpleNamespace(
            _terminate=SD._terminate,
            _initialize=SD._initialize,
            query_devices=lambda: [],
            query_hostapis=lambda: [],
        ),
    )
    thread = threading.Thread(
        target=lambda: audio_io.record_utterance(
            {"silenceMs": 320}, threading.Event(), None, start_timeout_s=1.0, detector=ConstantDetector(0.0)
        )
    )
    thread.start()
    try:
        assert entered.wait(2)
        assert audio_io.rescan_devices() is False
        assert calls == []
    finally:
        release.set()
        thread.join(timeout=3)
    assert audio_io.rescan_devices() is True
    assert calls == ["terminate", "initialize"]


def test_rescan_devices_refuses_while_an_output_stream_is_open(monkeypatch):
    calls, SD = _rescan_recorder()
    devices = [
        {
            "name": "Pinned DAC",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 2,
            "default_samplerate": 24000,
        }
    ]
    fake = FakeInputSD(devices, (0, 0))
    fake._terminate = SD._terminate
    fake._initialize = SD._initialize
    during = []

    class OutputStream:
        def __init__(self, device, channels, samplerate, dtype, blocksize):
            self.blocksize = blocksize

        def start(self):
            return None

        def write(self, data):
            during.append(audio_io.rescan_devices())

        def stop(self):
            return None

        def close(self):
            return None

    fake.OutputStream = OutputStream
    monkeypatch.setattr(audio_io, "_sd", lambda: fake)
    result = audio_io.play_audio(
        np.ones(24000, dtype=np.float32),
        24000,
        {"outputDevice": "Pinned DAC"},
        threading.Event(),
        lambda *_: None,
    )
    assert result["blocks"] > 0
    assert during and set(during) == {False}
    assert calls == []
    assert audio_io.rescan_devices() is True
    assert calls == ["terminate", "initialize"]


def test_input_stream_that_fails_to_start_leaves_no_open_stream(monkeypatch):
    class FailingStream:
        def __enter__(self):
            raise RuntimeError("device busy")

        def close(self):
            return None

    monkeypatch.setattr(
        audio_io,
        "resolve_device",
        lambda kind, pattern: (0, {"name": "Fake Mic", "hostapi": 0, "default_samplerate": 16000}),
    )
    monkeypatch.setattr(audio_io, "_open_input_stream", lambda idx, native: (FailingStream(), 16000, 512))
    monkeypatch.setattr(audio_io, "_sd", lambda: FakeInputSD([{"name": "Fake Mic", "hostapi": 0}], (0, 0)))
    audio_io.record_utterance(
        {"silenceMs": 320, "minVoiceMs": 160, "maxUtteranceMs": 5000},
        threading.Event(),
        lambda *_: None,
        detector=ConstantDetector(0.0),
    )
    assert audio_io._open_streams == 0


def _dominant_hz(samples, rate):
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    frequencies = np.fft.rfftfreq(len(samples), 1.0 / rate)
    return float(frequencies[int(np.argmax(spectrum))])


def test_time_stretch_changes_duration_and_keeps_pitch():
    rate = 24000
    tone = np.sin(2 * np.pi * 440 * np.arange(rate * 2) / rate).astype(np.float32)
    unchanged = audio_io.time_stretch(tone, 1.0, rate)
    assert np.array_equal(unchanged, tone)
    for speed, expected in [(0.8, 60000), (1.2, 40000), (1.5, 32000), (2.0, 24000)]:
        stretched = audio_io.time_stretch(tone, speed, rate)
        assert abs(len(stretched) - expected) <= 2
        assert abs(_dominant_hz(stretched, rate) - 440.0) < 2.0
        assert float(np.max(np.abs(stretched))) <= 0.991
        assert float(np.sqrt(np.mean(stretched**2))) == pytest.approx(0.707, rel=0.12)
    short = np.sin(2 * np.pi * 300 * np.arange(int(rate * 0.2)) / rate).astype(np.float32)
    assert len(audio_io.time_stretch(short, 1.5, rate)) == round(len(short) / 1.5)


def test_time_stretch_keeps_every_segment_and_the_ending():
    rate = 24000
    t = np.arange(rate * 3) / rate
    tone = np.where(
        t < 1.0,
        np.sin(2 * np.pi * 300 * t),
        np.where(t < 2.0, np.sin(2 * np.pi * 500 * t), np.sin(2 * np.pi * 800 * t)),
    ).astype(np.float32)
    for speed in (0.9, 1.1, 1.2, 1.5):
        stretched = audio_io.time_stretch(tone, speed, rate)
        duration = len(stretched) / rate
        b1, b2 = 1.0 / speed, 2.0 / speed
        first = stretched[int(0.2 * b1 * rate) : int(0.5 * b1 * rate)]
        second = stretched[int((b1 + 0.25 * (b2 - b1)) * rate) : int((b1 + 0.65 * (b2 - b1)) * rate)]
        third = stretched[int((b2 + 0.3 * (duration - b2)) * rate) : int((duration - 0.05) * rate)]
        assert abs(_dominant_hz(first, rate) - 300.0) < 5.0, speed
        assert abs(_dominant_hz(second, rate) - 500.0) < 5.0, speed
        assert abs(_dominant_hz(third, rate) - 800.0) < 5.0, speed
        # The end of the speech is still there at full level, not cut off.
        assert float(np.sqrt(np.mean(stretched[-int(0.05 * rate) :] ** 2))) > 0.2, speed
