import numpy as np
import pytest

import daemon.stt as stt_mod
from daemon.stt import (
    SttRuntime,
    available_engines,
    confidence_threshold,
    create_recognizer,
    installed_engines,
    is_uncertain_result,
)
from daemon.stt.language import choose_language, normalize_languages
from daemon.stt.types import SttCapabilities, SttResult


class FakeRecognizer:
    def __init__(self, *, has_language_id=False, requires_readback=False):
        self.device = "cpu"
        self.compute_type = "fake"
        self.warning = None
        self.config = {}
        self.calls = []
        self._caps = SttCapabilities(
            has_language_id=has_language_id,
            has_word_confidence=has_language_id,
            needs_gpu=False,
            supported_devices=("cpu",),
            requires_readback=requires_readback,
        )

    def load(self):
        self.loaded = True

    def reconfigure(self, config):
        self.config = dict(config)
        self.reconfigured = dict(config)

    def make_identifier(self):
        return None

    def validate_languages(self, languages):
        self.validated = list(languages)

    def transcribe(self, audio, language=None):
        self.calls.append(language)
        return SttResult(text="bonjour", language=language or "", min_word_probability=0.8)

    def describe(self):
        return {"engine": "fake", "model": "fake-1", "device": "cpu", "compute": "fake", "language_id": "none"}

    def capabilities(self):
        return self._caps

    def close(self):
        self.closed = True


class FakeIdentifier:
    def __init__(self, scores, name="tinylid"):
        self.scores = scores
        self.name = name
        self.calls = []
        self.loaded = False

    def load(self):
        self.loaded = True

    def identify(self, audio, candidates):
        self.calls.append(list(candidates))
        return dict(self.scores)

    def close(self):
        self.closed = True


def test_registry_defaults_to_phonon_and_unknown_engine_fails_with_choices():
    engines = available_engines()
    assert engines[0] == "phonon"
    assert "whisper" in engines
    with pytest.raises(RuntimeError, match="unknown STT engine"):
        create_recognizer("missing", {}, lambda _: None)
    assert isinstance(create_recognizer("phonon", {}, lambda _: None), object)
    assert isinstance(create_recognizer("whisper", {}, lambda _: None), object)


def test_normalize_languages_keeps_order_and_drops_unknown():
    assert normalize_languages(["EN", "fr", "de", "en"]) == ["en", "fr"]
    assert normalize_languages("en, fr") == ["en", "fr"]
    assert normalize_languages(None) == ["fr", "en"]


def test_spoken_languages_and_normalize_languages_have_one_source():
    from daemon.languages import normalize_languages as shared_normalize
    from daemon.languages import spoken_languages

    assert shared_normalize(["EN", "fr", "de", "en"]) == ["en", "fr"]
    assert shared_normalize(None) == ["fr", "en"]
    assert spoken_languages({"spokenLanguages": ["en"], "languages": ["fr", "en"]}) == ["en"]
    assert spoken_languages({"spokenLanguages": [], "languages": ["en"]}) == ["en"]
    assert spoken_languages({}) == ["fr", "en"]


def test_choose_language_asserts_a_single_language_without_scores():
    chosen, detection = choose_language({"en": 0.99}, ["fr"], primary="fr")
    assert chosen == "fr"
    assert detection == {"detected_language": "fr", "detected_probability": 1.0}


@pytest.mark.parametrize(
    ("scores", "primary", "expected"),
    [
        ({"fr": 0.50, "en": 0.48}, "fr", "fr"),
        ({"fr": 0.48, "en": 0.50}, "en", "en"),
        ({"fr": 0.35, "en": 0.32}, "en", "en"),
        ({"fr": 0.30, "en": 0.25}, "en", "en"),
        ({"fr": 0.30, "en": 0.25}, "fr", "fr"),
    ],
)
def test_choose_language_bias_follows_primary_tts_language(scores, primary, expected):
    chosen, _ = choose_language(scores, ["fr", "en"], primary=primary)
    assert chosen == expected


def test_choose_language_keeps_detected_english_when_scores_are_below_the_low_confidence_floor():
    # Observed on real short English replies: Yes, Hello and Cancel had tiny language scores with English on top.
    chosen, detection = choose_language({"en": 0.105, "fr": 0.041}, ["fr", "en"], primary="fr")
    assert chosen == "en"
    assert detection["detected_language"] == "en"
    chosen, _ = choose_language({"en": 0.016, "fr": 0.006}, ["fr", "en"], primary="fr")
    assert chosen == "en"


def test_choose_language_still_prefers_primary_on_a_confident_near_tie():
    chosen, _ = choose_language({"en": 0.35, "fr": 0.32}, ["fr", "en"], primary="fr")
    assert chosen == "fr"
    # Synthetic French Oui can produce this top English score; it stays above the low-confidence floor.
    chosen, _ = choose_language({"en": 0.135, "fr": 0.037}, ["fr", "en"], primary="fr")
    assert chosen == "fr"


def test_runtime_uses_identifier_when_recognizer_has_no_language_id():
    runtime = SttRuntime(
        {"sttEngine": "whisper", "languages": ["en", "fr"], "spokenLanguages": ["fr", "en"]}, lambda _: None
    )
    recognizer = FakeRecognizer(has_language_id=False)
    identifier = FakeIdentifier({"fr": 0.49, "en": 0.5})
    runtime.recognizer = recognizer
    runtime.identifier = identifier
    result = runtime.transcribe(np.zeros(1600, dtype=np.float32), languages=["fr", "en"])
    assert identifier.calls == [["fr", "en"]]
    assert recognizer.calls == ["en"]  # near tie goes to primary TTS language (en is first in languages)
    assert result.detected_language == "en"
    assert result.language == "en"


def test_runtime_reconfigure_passes_the_new_config_to_the_recognizer():
    runtime = SttRuntime({"sttEngine": "whisper"}, lambda _: None)
    recognizer = FakeRecognizer()
    runtime.recognizer = recognizer
    runtime.reconfigure({"sttEngine": "whisper", "spokenLanguages": ["en"]})
    assert runtime.config["spokenLanguages"] == ["en"]
    assert recognizer.reconfigured["spokenLanguages"] == ["en"]


def test_runtime_asserts_single_spoken_language_and_skips_identifier():
    runtime = SttRuntime({"sttEngine": "whisper", "languages": ["fr", "en"], "spokenLanguages": ["fr"]}, lambda _: None)
    recognizer = FakeRecognizer(has_language_id=False)
    identifier = FakeIdentifier({"fr": 0.01, "en": 0.99})
    runtime.recognizer = recognizer
    runtime.identifier = identifier
    result = runtime.transcribe(np.zeros(1600, dtype=np.float32), languages=["fr"])
    assert identifier.calls == []
    assert recognizer.calls == ["fr"]
    assert result.detected_language == "fr"
    assert result.detected_probability == 1.0


def test_installed_engines_checks_whisper_model_and_tinylid_for_both_languages(monkeypatch):
    monkeypatch.setattr(
        stt_mod,
        "phonon_runtime_available",
        lambda spoken_languages=None: spoken_languages is None or len(spoken_languages) <= 1,
    )
    monkeypatch.setattr(stt_mod, "whisper_runtime_available", lambda model=None: True)
    installed = installed_engines({"languages": ["fr"]})
    assert "phonon" in installed and "whisper" in installed
    assert installed.index("phonon") < installed.index("whisper")
    installed = installed_engines({"languages": ["fr", "en"]})
    assert "phonon" not in installed and "whisper" in installed
    monkeypatch.setattr(stt_mod, "whisper_runtime_available", lambda model=None: False)
    installed = installed_engines({"languages": ["fr"]})
    assert "phonon" in installed and "whisper" not in installed
    installed = installed_engines({"languages": ["fr", "en"]})
    assert "phonon" not in installed and "whisper" not in installed


def test_core_confidence_policy_resolves_language_thresholds_and_readback():
    caps = SttCapabilities(
        has_language_id=True,
        has_word_confidence=True,
        needs_gpu=False,
        supported_devices=("cpu",),
        confidence_threshold=0.45,
        confidence_thresholds={"fr": 0.45, "en": 0.50},
    )
    assert confidence_threshold(caps, "en") == pytest.approx(0.50)
    assert confidence_threshold(caps, "fr") == pytest.approx(0.45)
    assert confidence_threshold(caps, "de") == pytest.approx(0.45)
    assert confidence_threshold(None, "en") == pytest.approx(0.15)
    assert is_uncertain_result(caps, "en", 0.49) is True
    assert is_uncertain_result(caps, "en", 0.50) is False
    assert is_uncertain_result(caps, "fr", 0.44) is True
    assert is_uncertain_result(caps, "fr", 0.45) is False
    assert is_uncertain_result(caps, "fr", None) is True
    for invalid in (float("nan"), float("inf"), float("-inf")):
        assert is_uncertain_result(caps, "fr", invalid) is True
    no_confidence = SttCapabilities(
        has_language_id=True,
        has_word_confidence=False,
        needs_gpu=False,
        supported_devices=("cpu",),
        confidence_threshold=0.45,
    )
    assert is_uncertain_result(no_confidence, "fr", 0.99) is True
    forced = SttCapabilities(
        has_language_id=False,
        has_word_confidence=False,
        needs_gpu=False,
        supported_devices=("cpu",),
        requires_readback=True,
    )
    assert is_uncertain_result(forced, "fr", 0.99) is True
    assert "confidence_thresholds" in runtime_described_thresholds()


def runtime_described_thresholds():
    runtime = SttRuntime({"sttEngine": "whisper"}, lambda _: None)
    runtime.recognizer = FakeRecognizer()
    runtime.recognizer._caps = SttCapabilities(
        has_language_id=True,
        has_word_confidence=True,
        needs_gpu=False,
        supported_devices=("cpu",),
        confidence_threshold=0.4,
        confidence_thresholds={"fr": 0.4, "en": 0.5},
    )
    return runtime.describe()


def test_runtime_describe_sends_every_capability_field():
    runtime = SttRuntime({"sttEngine": "whisper"}, lambda _: None)
    recognizer = FakeRecognizer(has_language_id=True)
    recognizer._caps = SttCapabilities(
        has_language_id=True,
        has_word_confidence=True,
        needs_gpu=False,
        supported_devices=("auto", "cuda", "cpu"),
        requires_readback=False,
        confidence_threshold=0.15,
        confidence_thresholds={"fr": 0.45, "en": 0.40},
    )
    runtime.recognizer = recognizer
    runtime.identifier = None
    described = runtime.describe()
    assert described["has_language_id"] is True
    assert described["has_word_confidence"] is True
    assert described["needs_gpu"] is False
    assert tuple(described["supported_devices"]) == ("auto", "cuda", "cpu")
    assert described["requires_readback"] is False
    assert described["confidence_threshold"] == 0.15
    assert described["confidence_thresholds"] == {"fr": 0.45, "en": 0.40}


def test_runtime_exposes_readback_capability_and_describes_language_source():
    runtime = SttRuntime({"sttEngine": "whisper"}, lambda _: None)
    runtime.recognizer = FakeRecognizer(requires_readback=True)
    runtime.identifier = FakeIdentifier({"fr": 0.9})
    assert runtime.capabilities().requires_readback is True
    described = runtime.describe()
    assert described["engine"] == "fake"
    assert described["language_id"] == "tinylid"


def test_runtime_describe_uses_the_identifier_name():
    runtime = SttRuntime(
        {"sttEngine": "whisper", "languages": ["fr", "en"], "spokenLanguages": ["fr", "en"]}, lambda _: None
    )
    runtime.recognizer = FakeRecognizer(has_language_id=False)
    runtime.identifier = FakeIdentifier({"fr": 0.9}, name="acme-lid")
    assert runtime.describe()["language_id"] == "acme-lid"


def test_stt_runtime_validate_languages_checks_the_catalogue_first(monkeypatch):
    from dataclasses import replace

    from daemon import catalog

    english = replace(catalog.STT_ENGINES["phonon"], languages=("en",))
    monkeypatch.setitem(catalog.STT_ENGINES, "phonon", english)
    runtime = SttRuntime(
        {"sttEngine": "phonon", "languages": ["en"], "spokenLanguages": ["en"]},
        lambda _: None,
    )
    try:
        with pytest.raises(ValueError) as excinfo:
            runtime.validate_languages(["fr"])
        assert "phonon" in str(excinfo.value)
        assert "fr" in str(excinfo.value)
    finally:
        runtime.close()


def test_create_stt_returns_runtime_or_isolated_proxy():
    from daemon.inference_worker import IsolatedSttRuntime
    from daemon.stt import create_stt

    phonon = create_stt({"sttEngine": "phonon"}, lambda _: None)
    try:
        assert type(phonon) is SttRuntime
    finally:
        phonon.close()
    whisper = create_stt({"sttEngine": "whisper"}, lambda _: None)
    try:
        assert isinstance(whisper, IsolatedSttRuntime)
    finally:
        whisper.close()
    with pytest.raises(RuntimeError, match="unknown STT engine"):
        create_stt({"sttEngine": "missing"}, lambda _: None)
