import io
import json
import struct

import numpy as np
import pytest

from daemon.stt import SttRuntime, phonon as phonon_stt
from daemon.stt.phonon_protocol import MAX_REQUEST_HEADER_BYTES, MAX_RESPONSE_HEADER_BYTES
from daemon.stt.phonon_worker import _read_request, _require_complete_decode
from daemon.stt.tinylid import TinylidNative


class FakeSidecar:
    ready = {"ok": True, "tinylid": True}
    instances = []

    def __init__(self, log):
        self.log = log
        self.closed = False
        self.identify_calls = []
        FakeSidecar.instances.append(self)

    def start(self):
        return dict(self.ready)

    def transcribe(self, audio):
        return {
            "text": "bonjour",
            "min_word_probability": 0.9123,
            "duration_s": len(audio) / 16000.0,
        }

    def identify(self, audio, candidates):
        self.identify_calls.append(list(candidates))
        return {"fr": 0.8, "en": 0.2}

    def close(self):
        self.closed = True


def make_runtime(monkeypatch, *, spoken=None, ready=None):
    FakeSidecar.instances = []
    FakeSidecar.ready = ready or {"ok": True, "tinylid": True}
    monkeypatch.setattr(phonon_stt, "PhononSidecar", FakeSidecar)
    cfg = {
        "sttEngine": "phonon",
        "languages": ["fr", "en"],
        "spokenLanguages": spoken or ["fr", "en"],
    }
    return SttRuntime(cfg, lambda _: None)


def test_phonon_runtime_uses_tinylid_and_returns_word_scores(monkeypatch):
    runtime = make_runtime(monkeypatch)
    runtime.load()
    result = runtime.transcribe(np.zeros(1600, dtype=np.float32), languages=["fr", "en"])
    assert result.text == "bonjour"
    assert result.language == "fr"
    assert result.detected_language == "fr"
    assert result.min_word_probability == pytest.approx(0.912)
    caps = runtime.capabilities()
    assert caps.requires_readback is False
    assert caps.confidence_threshold == pytest.approx(0.45)
    assert caps.confidence_thresholds == {"fr": 0.35, "en": 0.50}
    assert runtime.describe()["language_id"] == "tinylid"
    assert FakeSidecar.instances[0].identify_calls == [["fr", "en"]]
    runtime.close()
    assert FakeSidecar.instances[0].closed is True


def test_phonon_single_spoken_language_skips_tinylid(monkeypatch):
    ready = {"ok": True, "tinylid": False}
    runtime = make_runtime(monkeypatch, spoken=["en"], ready=ready)
    runtime.load()
    result = runtime.transcribe(np.zeros(1600, dtype=np.float32), languages=["en"])
    assert result.language == "en"
    assert result.detected_language == "en"
    assert result.detected_probability == 1.0
    assert FakeSidecar.instances[0].identify_calls == []
    assert runtime.describe()["language_id"] == "fixed"


def test_phonon_two_spoken_languages_requires_tinylid_at_load(monkeypatch):
    ready = {"ok": True, "tinylid": False, "tinylid_error": "assets missing"}
    runtime = make_runtime(monkeypatch, spoken=["fr", "en"], ready=ready)
    with pytest.raises(RuntimeError, match="needs tinylid"):
        runtime.load()
    assert FakeSidecar.instances[0].closed is True


def test_phonon_rejects_a_live_change_to_two_languages_without_tinylid(monkeypatch):
    runtime = make_runtime(monkeypatch, spoken=["en"], ready={"ok": True, "tinylid": False})
    runtime.load()
    runtime.validate_languages(["en"])
    with pytest.raises(RuntimeError, match="needs tinylid"):
        runtime.validate_languages(["fr", "en"])
    runtime.close()


def test_phonon_capabilities_use_calibrated_confidence_threshold(monkeypatch):
    runtime = make_runtime(monkeypatch)
    caps = runtime.capabilities()
    assert caps.has_language_id is False
    assert caps.has_word_confidence is True
    assert caps.needs_gpu is False
    assert caps.supported_devices == ("cpu",)
    assert caps.requires_readback is False
    assert caps.confidence_threshold == pytest.approx(0.45)
    assert caps.confidence_thresholds == {"fr": 0.35, "en": 0.50}
    assert runtime.describe()["confidence"] == "calibrated-thresholds-fr:0.35,en:0.5"


def test_tinylid_missing_assets_raise_actionable_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="scripts/download_assets.py --phonon-stt"):
        TinylidNative(tmp_path)


def test_phonon_sidecar_missing_interpreter_fails_with_install_instruction(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_VOICE_PHONON_PYTHON", str(tmp_path / "missing-python.exe"))
    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    with pytest.raises(RuntimeError, match="uv sync --locked --extra dev --extra phonon"):
        sidecar.start(timeout=1.0)


class FakeStdin:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, data):
        self.data.extend(data)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeProc:
    def __init__(self):
        self.stdin = FakeStdin()
        self.stdout = io.BytesIO()
        self.stderr = io.BytesIO()
        self.killed = False
        self.returncode = None

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


def sidecar_reply(request_id, **fields):
    return {"ok": True, "request_id": request_id, **fields}


def test_phonon_sidecar_rejects_a_reply_for_another_request():
    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    sent = []

    def fake_send(message, payload=b""):
        sent.append(message["request_id"])
        sidecar._responses.put(sidecar_reply("stale-request", text="previous utterance"))

    sidecar._send = fake_send
    with pytest.raises(RuntimeError, match="unexpected request id"):
        sidecar.request({"cmd": "transcribe"}, timeout=0.2)
    assert len(sent) == 1


def test_phonon_sidecar_timeout_kills_and_a_new_instance_starts_clean():
    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    proc = FakeProc()
    sidecar._proc = proc
    with pytest.raises(RuntimeError, match="timed out"):
        sidecar.request({"cmd": "transcribe"}, timeout=0.001)
    assert proc.killed is True
    assert sidecar._proc is None
    assert sidecar._responses.empty()

    fresh = phonon_stt.PhononSidecar(lambda _: None)
    fresh._send = lambda message, payload=b"": fresh._responses.put(
        sidecar_reply(message["request_id"], text="current utterance", min_word_probability=0.9, duration_s=1.0)
    )
    reply = fresh.request({"cmd": "transcribe"}, timeout=0.2)
    assert reply["text"] == "current utterance"


def test_phonon_sidecar_malformed_reply_kills_the_worker():
    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    proc = FakeProc()
    sidecar._proc = proc
    sidecar._send = lambda message, payload=b"": sidecar._responses.put(
        sidecar_reply(message["request_id"], text="text", min_word_probability="not-a-number", duration_s=1.0)
    )
    with pytest.raises(RuntimeError, match="invalid Phonon response"):
        sidecar.request({"cmd": "transcribe"}, timeout=0.2)
    assert proc.killed is True
    assert sidecar._proc is None


def test_phonon_sidecar_close_sends_shutdown_before_clearing_process():
    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    proc = FakeProc()
    sidecar._proc = proc
    sidecar.close()
    length = struct.unpack("<I", proc.stdin.data[:4])[0]
    message = json.loads(proc.stdin.data[4 : 4 + length])
    assert message["cmd"] == "shutdown"
    assert message["request_id"]
    assert proc.stdin.closed is True
    assert proc.killed is False
    assert sidecar._proc is None


def test_phonon_sidecar_reader_rejects_oversized_header_without_reading_it():
    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    proc = FakeProc()
    proc.stdout = io.BytesIO(struct.pack("<I", MAX_RESPONSE_HEADER_BYTES + 1))
    sidecar._read_stdout(proc)
    fatal = sidecar._responses.get_nowait()
    assert fatal["fatal"] is True
    assert "header" in fatal["error"]


def test_phonon_child_environment_forces_offline_loading(monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    env = sidecar._child_env()
    assert env["HF_HUB_OFFLINE"] == "1"


def test_phonon_worker_missing_profile_reports_install_instruction(monkeypatch):
    import sys
    import types
    from importlib.metadata import version as real_version

    from daemon.stt import phonon_worker

    calls = []

    def load_speech(model, quiet=True):
        calls.append(model)
        raise RuntimeError("not cached")

    fake = types.ModuleType("fermion")
    fake.load_speech = load_speech
    monkeypatch.setitem(sys.modules, "fermion", fake)
    monkeypatch.setattr(
        "importlib.metadata.version",
        lambda name: "0.3.46" if name == "fermion-research" else real_version(name),
    )
    with pytest.raises(RuntimeError, match="scripts/install-phonon-stt.ps1"):
        phonon_worker._load_model()
    assert calls == ["phonon-2.5"]


def test_phonon_worker_refuses_an_incomplete_decode():
    _require_complete_decode(12, 12)
    _require_complete_decode(14, 12)
    with pytest.raises(RuntimeError, match="incomplete"):
        _require_complete_decode(11, 12)


def test_phonon_worker_rejects_oversized_requests_before_payload_read():
    header = json.dumps({"cmd": "transcribe", "payload_bytes": 4}).encode("utf-8")
    assert _read_request(io.BytesIO(struct.pack("<I", MAX_REQUEST_HEADER_BYTES + 1) + header)) is None
    header = json.dumps({"cmd": "transcribe", "payload_bytes": 999_999_999}).encode("utf-8")
    assert _read_request(io.BytesIO(struct.pack("<I", len(header)) + header)) is None


def test_max_utterance_audio_payload_fits_inside_the_sidecar_limit():
    from daemon.config import _NUMERIC_SETTINGS
    from daemon.stt.phonon_protocol import MAX_AUDIO_PAYLOAD_BYTES

    row = next(item for item in _NUMERIC_SETTINGS if item[0] == "maxUtteranceMs")
    max_ms = int(row[3])
    assert max_ms == 180000
    max_bytes = int(max_ms / 1000 * 16000 * 4)
    assert max_bytes == 11_520_000
    assert max_bytes < MAX_AUDIO_PAYLOAD_BYTES


def test_phonon_sidecar_oversized_payload_raises_value_error_and_stays_alive():
    from daemon.stt.phonon_protocol import MAX_AUDIO_PAYLOAD_BYTES

    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    proc = FakeProc()
    sidecar._proc = proc
    with pytest.raises(ValueError, match="exceeds"):
        sidecar.request({"cmd": "transcribe"}, b"x" * (MAX_AUDIO_PAYLOAD_BYTES + 1), timeout=0.2)
    assert proc.killed is False
    assert sidecar._proc is proc


def test_phonon_sidecar_timeout_and_crash_are_inference_worker_errors():
    from daemon.errors import InferenceWorkerError, WorkerTimeoutError

    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    proc = FakeProc()
    sidecar._proc = proc
    with pytest.raises(WorkerTimeoutError) as timeout_error:
        sidecar.request({"cmd": "transcribe"}, timeout=0.001)
    assert isinstance(timeout_error.value, InferenceWorkerError)

    crashed = phonon_stt.PhononSidecar(lambda _: None)
    crashed._proc = FakeProc()
    crashed._send = lambda message, payload=b"": crashed._responses.put(
        {"fatal": True, "error": "Phonon STT sidecar exited"}
    )
    with pytest.raises(InferenceWorkerError):
        crashed.request({"cmd": "transcribe"}, timeout=0.2)


def test_phonon_sidecar_pipe_error_is_an_inference_worker_error_and_aborts():
    from daemon.errors import InferenceWorkerError

    sidecar = phonon_stt.PhononSidecar(lambda _: None)
    proc = FakeProc()
    sidecar._proc = proc

    def broken_pipe(message, payload=b""):
        raise BrokenPipeError("pipe closed")

    sidecar._send = broken_pipe
    with pytest.raises(InferenceWorkerError):
        sidecar.request({"cmd": "transcribe"}, timeout=0.2)
    assert proc.killed is True
    assert sidecar._proc is None


@pytest.mark.parametrize("error_name", ["timeout", "crash"])
def test_phonon_sidecar_timeout_and_crash_make_listen_fatal(monkeypatch, error_name):
    import logging

    from daemon import service as service_mod
    from daemon.audio_io import CaptureResult
    from daemon.config import normalize_config
    from daemon.errors import InferenceWorkerError, WorkerTimeoutError

    error = WorkerTimeoutError("timed out") if error_name == "timeout" else InferenceWorkerError("sidecar exited")

    class ErrorSidecar(FakeSidecar):
        def transcribe(self, audio):
            raise error

    FakeSidecar.instances = []
    monkeypatch.setattr(phonon_stt, "PhononSidecar", ErrorSidecar)
    runtime = SttRuntime(
        {"sttEngine": "phonon", "languages": ["fr"], "spokenLanguages": ["fr"]},
        lambda _: None,
    )
    runtime.load()
    cfg = normalize_config({"languages": ["fr"], "spokenLanguages": ["fr"], "audioSetup": "headphones"})
    logger = logging.getLogger("voice-test")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    svc = service_mod.VoiceService(cfg, logger, 8765, background=False)
    svc.stt = runtime
    svc.stt_ready.set()
    svc.stt_finished.set()
    monkeypatch.setattr(
        service_mod.audio_io,
        "record_utterance",
        lambda cfg, cancel, log: CaptureResult(
            audio=np.ones(1600, dtype=np.float32), duration_ms=900, voiced_ms=400, peak=0.2
        ),
    )
    try:
        result = svc.listen({"clientId": "a", "generation": 1})
        assert result["text"] == ""
        assert result["fatal"] is True
    finally:
        svc.close()
        runtime.close()


def test_phonon_sidecar_restart_after_language_change_validates_the_new_config(monkeypatch):
    class RestartableSidecar(FakeSidecar):
        def __init__(self, log):
            super().__init__(log)
            self.alive = False
            self.starts = 0
            self.ready = {"ok": True, "tinylid": False}

        def start(self):
            self.starts += 1
            self.alive = True
            return dict(self.ready)

    FakeSidecar.instances = []
    monkeypatch.setattr(phonon_stt, "PhononSidecar", RestartableSidecar)
    runtime = SttRuntime(
        {"sttEngine": "phonon", "languages": ["fr"], "spokenLanguages": ["en"]},
        lambda _: None,
    )
    runtime.load()
    runtime.reconfigure({**runtime.config, "languages": ["fr", "en"], "spokenLanguages": ["fr", "en"]})
    runtime.recognizer._client.alive = False
    with pytest.raises(RuntimeError, match="needs tinylid"):
        runtime.recognizer._ensure()
    runtime.close()


def test_phonon_recognizer_restarts_a_dead_sidecar_before_transcribing(monkeypatch):
    class RestartableSidecar(FakeSidecar):
        def __init__(self, log):
            super().__init__(log)
            self.alive = False
            self.starts = 0

        def start(self):
            self.starts += 1
            self.alive = True
            return dict(self.ready)

        def transcribe(self, audio):
            if not self.alive:
                raise AssertionError("dead sidecar used")
            return super().transcribe(audio)

    FakeSidecar.instances = []
    monkeypatch.setattr(phonon_stt, "PhononSidecar", RestartableSidecar)
    runtime = SttRuntime({"sttEngine": "phonon", "languages": ["fr", "en"], "spokenLanguages": ["fr"]}, lambda _: None)
    runtime.load()
    runtime.recognizer._client.alive = False
    result = runtime.transcribe(np.zeros(1600, dtype=np.float32), languages=["fr"])
    assert result.text == "bonjour"
    assert FakeSidecar.instances[0].starts == 2
