import io
import threading

import numpy as np
import pytest

from daemon import audio_io, windows_aec
from daemon import service as service_mod
from daemon.audio_io import CaptureResult
from daemon.config import normalize_config
from daemon.stt import SttResult


@pytest.mark.parametrize(
    ("bits", "is_float", "is_raw", "accepted"),
    [
        (32, "yes", "no", True),
        (16, "no", "no", True),
        (32, "no", "no", True),
        (24, "no", "no", False),
        (16, "no", "yes", False),
    ],
)
def test_aec_accepts_only_wire_formats_the_helper_converts(bits, is_float, is_raw, accepted):
    session = windows_aec.WindowsAecSession("Mic", "Speaker")
    status = (
        f"capture_rate=16000\ncapture_bits={bits}\ncapture_float={is_float}\n"
        f"capture_raw={is_raw}\ncapture_started=yes\n"
    ).encode("ascii")
    session._read_status(io.BytesIO(status))
    assert session._started.is_set()
    assert (session._error is None) is accepted
    if accepted:
        assert session.rate == 16000


def test_aec_rejects_malformed_capture_width():
    session = windows_aec.WindowsAecSession("Mic", "Speaker")
    status = b"capture_rate=16000\ncapture_bits=wide\ncapture_float=no\ncapture_raw=no\ncapture_started=yes\n"
    session._read_status(io.BytesIO(status))
    assert session._error is not None


class FakeSession:
    def __init__(self, fail=False):
        self.device = "Mic Test"
        self.reference = "Speaker Test"
        self.rate = 48000
        self.started = 0
        self.closed = 0
        self.fail = fail

    def start(self):
        self.started += 1
        if self.fail:
            raise windows_aec.AecError("effect not active")

    def close(self):
        self.closed += 1


def setup_speaker_service(monkeypatch):
    svc = service_mod.VoiceService(
        normalize_config({"languages": ["fr", "en"], "audioSetup": "speakers"}),
        __import__("logging").getLogger("voice-aec-test"),
        8765,
        background=False,
    )
    svc.stt = type(
        "Stt",
        (),
        {
            "validate_languages": lambda self, languages: None,
            "reconfigure": lambda self, config: None,
            "transcribe": lambda self, audio, languages=None: SttResult(text="Stop.", language="fr"),
        },
    )()
    svc.tts = type(
        "Tts",
        (),
        {
            "engine": "fake",
            "voice_config_keys": lambda self: {"fr": "phononVoiceFr", "en": "phononVoiceEn"},
            "reconfigure": lambda self, config: None,
            "synthesize": lambda self, text, language=None, voice=None, speed=None: (np.ones(160), 16000),
        },
    )()
    svc.stt_ready.set()
    svc.stt_finished.set()
    svc.tts_ready.set()
    svc.tts_finished.set()
    return svc


def patch_devices(monkeypatch):
    def resolve(kind, pattern):
        return (0, {"name": "Mic Test"}) if kind == "input" else (1, {"name": "Speaker Test"})

    monkeypatch.setattr(service_mod.audio_io, "resolve_device", resolve)


def test_windows_aec_speakers_enable_the_stop_watch_and_close_the_session(monkeypatch):
    svc = setup_speaker_service(monkeypatch)
    session = FakeSession()
    monkeypatch.setattr(service_mod.windows_aec, "available", lambda: True)
    monkeypatch.setattr(service_mod.windows_aec, "WindowsAecSession", lambda *args, **kwargs: session)
    patch_devices(monkeypatch)
    seen = []
    played = threading.Event()

    def record(cfg, cancel, log, external_stream=None):
        seen.append(external_stream)
        played.wait(2)
        return CaptureResult(audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2)

    def play(samples, sr, cfg, hush, log, *, on_fallback=None):
        played.set()
        hush.wait(0.3)

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", record)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", play)
    monkeypatch.setattr(service_mod, "split_speech", lambda text: ["One.", "Two.", "Three."])
    result = svc.speak("One. Two. Three.", owner={"clientId": "a", "generation": 1}, watch_stop=True)
    assert result["command"] == "stop"
    assert result["interrupted"] is True
    assert seen == [session]
    assert session.started == 1
    assert session.closed == 1
    assert not [thread for thread in threading.enumerate() if thread.name == "voice-stop-watch"]


def test_windows_aec_start_failure_falls_back_to_key_only_and_plays(monkeypatch):
    svc = setup_speaker_service(monkeypatch)
    session = FakeSession(fail=True)
    monkeypatch.setattr(service_mod.windows_aec, "available", lambda: True)
    monkeypatch.setattr(service_mod.windows_aec, "WindowsAecSession", lambda *args, **kwargs: session)
    patch_devices(monkeypatch)

    def record(*args, **kwargs):
        raise AssertionError("record_utterance must not run without an echo-cancelled stream")

    def play(samples, sr, cfg, hush, log, *, on_fallback=None):
        hush.wait(0.05)

    monkeypatch.setattr(service_mod.audio_io, "record_utterance", record)
    monkeypatch.setattr(service_mod.audio_io, "play_audio", play)
    monkeypatch.setattr(service_mod, "split_speech", lambda text: ["One.", "Two."])
    result = svc.speak("One. Two.", owner={"clientId": "a", "generation": 1}, watch_stop=True)
    assert "command" not in result
    assert result["spoken_chunks"] == 2
    assert session.closed == 1


def test_started_capture_error_falls_back_to_key_only(monkeypatch):
    class BrokenPipe:
        def __init__(self, data=b""):
            self.data = data
            self.closed = False

        def read(self, size=-1):
            if not self.closed:
                chunk, self.data = self.data, b""
                if chunk:
                    return chunk
            raise OSError("pipe closed")

        def readline(self):
            return b""

        def close(self):
            self.closed = True

    class FakeProcess:
        def __init__(self, command, **kwargs):
            self.stdout = BrokenPipe()
            self.stderr = BrokenPipe(b"capture_error=effect not active\n")
            self.stdin = None
            self.returncode = None

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = 0

        def wait(self, timeout=None):
            self.returncode = 0
            return 0

    session = windows_aec.WindowsAecSession("Mic", "Speaker", popen=FakeProcess)
    with pytest.raises(windows_aec.AecError):
        session.start(timeout=1.0)
    session.close()


def test_audio_record_uses_external_stream_without_opening_a_device(monkeypatch):
    class External:
        device = "Mic AEC"
        rate = 16000

        def __init__(self):
            self.reads = 0

        def read(self, frames):
            self.reads += 1
            if self.reads == 1:
                return np.ones(frames, dtype=np.float32) * 0.1
            return np.zeros(frames, dtype=np.float32)

    external = External()
    monkeypatch.setattr(
        audio_io,
        "resolve_device",
        lambda *args: (_ for _ in ()).throw(AssertionError("device lookup")),
    )
    cancel = threading.Event()
    probabilities = iter([0.9] * 6 + [0.0] * 100)

    def detector(window):
        return next(probabilities)

    detector.speech_start = 0.5
    detector.speech_continue = 0.35
    result = audio_io.record_utterance(
        {"silenceMs": 400, "minVoiceMs": 160, "maxUtteranceMs": 4000},
        cancel,
        external_stream=external,
        detector=detector,
    )
    assert result.reason is None
    assert result.device == "Mic AEC"
    assert result.host_api == "Windows communications AEC"
    assert external.reads >= 2


def test_bundled_aec_helper_hash_matches_the_notice():
    import hashlib
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    notice = (root / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    heading = "## Bundled Windows echo-cancellation helper"
    assert heading in notice
    section = notice.split(heading, 1)[1].split("\n## ", 1)[0]
    assert "daemon/windows_aec_helper.cs" in section
    assert "scripts/build_windows_aec_helper.ps1" in section
    recorded = re.search(r"SHA-256:\s*([0-9A-F]{64})", section)
    assert recorded is not None
    digest = hashlib.sha256((root / "daemon" / "bin" / "windows-aec-helper.exe").read_bytes()).hexdigest().upper()
    assert recorded.group(1) == digest


def test_stop_watch_with_missing_stream_keeps_the_answer(monkeypatch):
    svc = setup_speaker_service(monkeypatch)
    session = FakeSession()
    session.device = "Mic Test"
    monkeypatch.setattr(service_mod.windows_aec, "available", lambda: True)
    monkeypatch.setattr(service_mod.windows_aec, "WindowsAecSession", lambda *args, **kwargs: session)
    patch_devices(monkeypatch)
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda *args, **kwargs: CaptureResult(reason="device_error: capture stream ended"),
    )
    monkeypatch.setattr(service_mod.audio_io, "play_audio", lambda *args, **kwargs: {"device": "Speaker Test"})
    result = svc.speak("Hello there.", owner={"clientId": "a", "generation": 1}, watch_stop=True)
    assert "error" not in result
    assert "command" not in result
    assert session.closed == 1
