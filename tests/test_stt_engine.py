import importlib.util
from types import SimpleNamespace

import numpy as np
import pytest

from daemon.stt import SttRuntime
from daemon.stt.whisper import WhisperRecognizer, whisper_runtime_available


def patch_whisper_find_spec(monkeypatch, present: bool) -> None:
    original = importlib.util.find_spec

    def fake(name, package=None):
        if name == "faster_whisper":
            return object() if present else None
        return original(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", fake)


class FakeWhisper:
    """Stand-in for WhisperModel with a CUDA failure switch."""

    def __init__(self, device="cpu", detected="en", prob=0.8, all_probs=None, fail_cuda_warmup=False):
        self.device = device
        self.detected = detected
        self.prob = prob
        self.all_probs = all_probs if all_probs is not None else [(detected, prob)]
        self.fail_cuda_warmup = fail_cuda_warmup
        self.fail_detect_on_cuda = 0
        self.fail_transcribe_on_cuda = 0
        self.fail_always = False
        self.calls = []

    def detect_language(self, audio=None, vad_filter=False):
        self.calls.append(("detect", self.device))
        if self.device == "cuda" and self.fail_detect_on_cuda > 0:
            self.fail_detect_on_cuda -= 1
            raise RuntimeError("cuda detect failed")
        return self.detected, self.prob, list(self.all_probs)

    def transcribe(self, audio, **kwargs):
        self.calls.append(("transcribe", self.device, kwargs.get("language")))
        if self.fail_always or (self.device == "cuda" and (self.fail_transcribe_on_cuda > 0 or self.fail_cuda_warmup)):
            if self.device == "cuda" and self.fail_transcribe_on_cuda > 0:
                self.fail_transcribe_on_cuda -= 1
            raise RuntimeError("transcribe failed on " + self.device)
        info = SimpleNamespace(
            language=kwargs.get("language") or "",
            language_probability=0.9,
            duration=1.0,
        )
        word = SimpleNamespace(word="hello", start=0.0, end=0.5, probability=0.8)
        return iter([SimpleNamespace(text="hello", words=[word])]), info


def make_engine(device="cuda", languages=None, detected="en"):
    engine = WhisperRecognizer({"languages": languages or ["fr", "en"]}, lambda _: None)
    model = FakeWhisper(device=device, detected=detected)
    engine.model = model
    engine.device = device
    engine.compute_type = "float16" if device == "cuda" else "int8"

    def fake_build(next_device, compute_type):
        model.device = next_device
        return model

    engine._build = fake_build
    return engine, model


def test_detection_fails_on_cuda_then_english_is_detected_on_cpu():
    engine, model = make_engine("cuda")
    model.fail_detect_on_cuda = 1
    model.detected = "en"
    model.prob = 0.8
    model.all_probs = [("en", 0.8), ("fr", 0.05)]
    scores = engine.identify(np.zeros(1600, dtype=np.float32), ["fr", "en"])
    result = engine.transcribe(np.zeros(1600, dtype=np.float32), language="en")
    assert engine.device == "cpu"
    assert model.calls[0] == ("detect", "cuda")
    assert model.calls[1] == ("detect", "cpu")
    assert model.calls[2] == ("transcribe", "cpu", "en")
    assert scores["en"] == pytest.approx(0.8)
    assert result.text == "hello"
    assert result.language == "en"


def test_transcription_failure_on_cuda_retries_on_cpu():
    engine, model = make_engine("cuda")
    model.fail_transcribe_on_cuda = 1
    result = engine.transcribe(np.zeros(1600, dtype=np.float32), language="en")
    assert engine.device == "cpu"
    assert model.calls == [
        ("transcribe", "cuda", "en"),
        ("transcribe", "cpu", "en"),
    ]
    assert result.text == "hello"
    assert result.language == "en"
    assert result.min_word_probability == pytest.approx(0.8)


def test_whisper_identify_scores_feed_shared_language_policy():
    engine, model = make_engine("cpu")
    model.detected, model.prob = "de", 0.6
    model.all_probs = [("de", 0.6), ("en", 0.35), ("fr", 0.30)]
    runtime = SttRuntime({"sttEngine": "whisper", "languages": ["fr", "en"]}, lambda _: None)
    runtime.recognizer = engine
    result = runtime.transcribe(np.zeros(1600, dtype=np.float32), languages=["fr", "en"])
    assert result.language == "fr"  # allowed near tie goes to the primary TTS language
    assert result.detected_language == "de"
    assert model.calls == [("detect", "cpu"), ("transcribe", "cpu", "fr")]


def test_whisper_capabilities_supply_language_specific_thresholds():
    caps = WhisperRecognizer({}, lambda _: None).capabilities()
    assert caps.confidence_threshold == pytest.approx(0.15)
    assert caps.confidence_thresholds == {"fr": 0.45, "en": 0.40}


def test_whisper_runtime_available_requires_package_and_model(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path))
    model_dir = tmp_path / "whisper-large-v3-turbo"
    model_dir.mkdir()
    (model_dir / "model.bin").write_bytes(b"x")
    patch_whisper_find_spec(monkeypatch, False)
    assert whisper_runtime_available() is False
    patch_whisper_find_spec(monkeypatch, True)
    assert whisper_runtime_available() is True


def test_missing_faster_whisper_package_fails_before_cuda_attempt(monkeypatch):
    patch_whisper_find_spec(monkeypatch, False)
    logs = []
    engine = WhisperRecognizer({"sttDevice": "auto"}, logs.append)
    built = []

    def fail_build(device, compute_type):
        built.append((device, compute_type))
        raise RuntimeError("build must not run without the package")

    monkeypatch.setattr(engine, "_build", fail_build)
    with pytest.raises(RuntimeError) as excinfo:
        engine.load()
    message = str(excinfo.value)
    assert "scripts\\install.ps1 -WithWhisper" in message
    assert "faster-whisper" in message
    assert "CUDA load failed" not in message
    assert built == []
    assert engine.warning is None
    assert engine.error and "scripts\\install.ps1 -WithWhisper" in engine.error
    assert not any("CUDA load failed" in line for line in logs)


def test_missing_whisper_package_does_not_switch_to_phonon(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path))
    patch_whisper_find_spec(monkeypatch, False)
    runtime = SttRuntime({"sttEngine": "whisper", "sttModel": "large-v3-turbo"}, lambda _: None)
    try:
        with pytest.raises(RuntimeError, match=r"scripts\\install\.ps1 -WithWhisper"):
            runtime.load()
        assert isinstance(runtime.recognizer, WhisperRecognizer)
    finally:
        runtime.close()


def test_missing_whisper_model_error_names_install_command(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_VOICE_MODELS_DIR", str(tmp_path))
    patch_whisper_find_spec(monkeypatch, True)
    engine = WhisperRecognizer({"sttModel": "large-v3-turbo", "sttDevice": "auto"}, lambda _: None)
    with pytest.raises(Exception) as excinfo:
        engine.load()
    message = str(excinfo.value)
    assert "missing" in message.lower()
    assert "scripts\\install.ps1 -WithWhisper" in message
    assert "package" not in message.lower()


def test_failed_cuda_warmup_falls_back_to_cpu(monkeypatch):
    patch_whisper_find_spec(monkeypatch, True)
    made = []

    def fake_build(device, compute_type):
        made.append((device, compute_type))
        return FakeWhisper(device=device, fail_cuda_warmup=device == "cuda")

    engine = WhisperRecognizer({"sttDevice": "auto"}, lambda _: None)
    monkeypatch.setattr(engine, "_build", fake_build)
    engine.load()
    assert made == [("cuda", "float16"), ("cpu", "int8")]
    assert engine.device == "cpu"
    assert engine.compute_type == "int8"
    assert engine.error is None
    assert engine.warning and "CUDA load failed" in engine.warning


def test_failed_cpu_warmup_sets_error(monkeypatch):
    patch_whisper_find_spec(monkeypatch, True)
    model = FakeWhisper(device="cpu", fail_cuda_warmup=True)
    model.fail_always = True
    engine = WhisperRecognizer({"sttDevice": "cpu"}, lambda _: None)
    monkeypatch.setattr(engine, "_build", lambda device, compute_type: model)
    with pytest.raises(RuntimeError):
        engine.load()
    assert engine.error and "STT load failed" in engine.error
