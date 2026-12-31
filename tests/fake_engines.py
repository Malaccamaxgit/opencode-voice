"""Fake TTS and STT engines used to prove the registry seams without editing production code."""

from __future__ import annotations

from typing import Any, Callable

import numpy as np

from daemon.catalog import EngineInfo, SettingSpec, Voice
from daemon.stt.types import SttCapabilities, SttResult
from daemon.tts.types import SynthesisResult

FAKE_TTS_INFO = EngineInfo(
    id="fake_tts",
    label="Fake TTS",
    licence="MIT",
    ask={"fr": "Fake TTS synthetise en local.", "en": "Fake TTS synthesizes locally."},
    help={"fr": "Fake TTS fonctionne en memoire.", "en": "Fake TTS runs in memory."},
    recap={"fr": "synthese Fake TTS", "en": "Fake TTS synthesis"},
    option={"fr": "Fake TTS en memoire", "en": "Fake TTS in memory"},
    aliases={"fr": ("fake tts", "fake"), "en": ("fake tts", "fake")},
    settings=(
        SettingSpec(
            key="fakeVoiceFr",
            default="fake_fr",
            choices=("fake_fr", "fake_fr_alt"),
            preview=True,
            label={"fr": "voix francaise", "en": "French voice"},
        ),
        SettingSpec(
            key="fakeVoiceEn",
            default="fake_en",
            choices=("fake_en",),
            preview=True,
            label={"fr": "voix anglaise", "en": "English voice"},
        ),
        SettingSpec(
            key="fakeTtsMode",
            default="ok",
            choices=("ok", "fail"),
            label={"fr": "mode Fake TTS", "en": "Fake TTS mode"},
        ),
    ),
    voices={
        "fr": (
            Voice(
                id="fake_fr",
                name="Fake FR",
                label="Fake FR (female)",
                gender="female",
                wake_aliases=("fakie",),
            ),
            Voice(id="fake_fr_alt", name="Fake FR Alt", label="Fake FR Alt (male)", gender="male"),
        ),
        "en": (Voice(id="fake_en", name="Fake EN", label="Fake EN (male)", gender="male"),),
    },
    voice_keys={"fr": "fakeVoiceFr", "en": "fakeVoiceEn"},
    default_voices={"fr": "fake_fr", "en": "fake_en"},
)

FAKE_STT_INFO = EngineInfo(
    id="fake_stt",
    label="Fake STT",
    licence="MIT",
    ask={"fr": "Fake STT reconnait en local.", "en": "Fake STT recognizes locally."},
    help={"fr": "Fake STT fonctionne en memoire.", "en": "Fake STT runs in memory."},
    recap={"fr": "reconnaissance Fake STT", "en": "Fake STT recognition"},
    option={"fr": "Fake STT en memoire", "en": "Fake STT in memory"},
    aliases={"fr": ("fake stt",), "en": ("fake stt",)},
)


class FakeSpeechSynthesizer:
    """Minimal SpeechSynthesizer adapter that returns a short in-memory tone."""

    instances: list[FakeSpeechSynthesizer] = []

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self._config = dict(config)
        self.log = log
        self.loaded = False
        self.closed = False
        self.calls: list[dict[str, str]] = []
        self.reconfigured: list[dict[str, Any]] = []
        FakeSpeechSynthesizer.instances.append(self)

    def load(self) -> None:
        self.loaded = True

    def reconfigure(self, config: dict[str, Any]) -> None:
        self._config = dict(config)
        self.reconfigured.append(dict(config))

    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult:
        self.calls.append({"text": text, "language": language, "voice": voice})
        if self._config.get("fakeTtsMode") == "fail":
            raise RuntimeError("fake synth failed")
        scale = 0.1 + 0.05 * (sum(ord(char) for char in voice) % 10)
        tone = scale * np.sin(np.linspace(0.0, 24.0, 2400, dtype=np.float32))
        return SynthesisResult(samples=tone.astype(np.float32), sample_rate=24000)

    def describe(self) -> dict[str, Any]:
        return {
            "engine": "fake_tts",
            "mode": "fake",
            "languages": list(self._config.get("languages") or ("fr", "en")),
        }

    def close(self) -> None:
        self.closed = True
        self.loaded = False


class FakeSttRecognizer:
    """Minimal SpeechRecognizer adapter that returns fixed text."""

    engine = "fake_stt"

    instances: list[FakeSttRecognizer] = []

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.config = dict(config)
        self.log = log
        self.device = "cpu"
        self.compute_type = "fake"
        self.warning: str | None = None
        self.loaded = False
        self.closed = False
        self.calls: list[str | None] = []
        self.validated: list[str] = []
        FakeSttRecognizer.instances.append(self)

    def load(self) -> None:
        self.loaded = True

    def reconfigure(self, config: dict[str, Any]) -> None:
        self.config = dict(config)

    def make_identifier(self):
        return None

    def identify(self, audio: np.ndarray, candidates) -> dict[str, float]:
        return {str(code): (1.0 if str(code) == "en" else 0.0) for code in candidates}

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> SttResult:
        self.calls.append(language)
        return SttResult(
            text="fake heard",
            language=language or "",
            language_probability=1.0,
            detected_language="",
            detected_probability=0.0,
            min_word_probability=0.99,
        )

    def describe(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "model": "fake-1",
            "device": self.device,
            "compute": self.compute_type,
            "warning": self.warning,
        }

    def capabilities(self) -> SttCapabilities:
        return SttCapabilities(
            has_language_id=True,
            has_word_confidence=True,
            needs_gpu=False,
            supported_devices=("cpu",),
            requires_readback=False,
            confidence_threshold=0.1,
            confidence_thresholds={"fr": 0.1, "en": 0.1},
        )

    def validate_languages(self, languages) -> None:
        self.validated = list(languages)

    def close(self) -> None:
        self.closed = True
        self.loaded = False


def make_fake_tts_runtime(config: dict[str, Any], log: Callable[[str], None]):
    """Child-process factory: register the fake TTS engine in this process, then return TtsRuntime."""
    from daemon import catalog, tts as tts_mod

    catalog.TTS_ENGINES[FAKE_TTS_INFO.id] = FAKE_TTS_INFO
    tts_mod._SYNTHESIZERS[FAKE_TTS_INFO.id] = tts_mod.SynthesizerEntry(FakeSpeechSynthesizer, lambda _config: True)
    return tts_mod.TtsRuntime(config, log)


def make_fake_stt_runtime(config: dict[str, Any], log: Callable[[str], None]):
    """Child-process factory: register the fake STT engine in this process, then return SttRuntime."""
    from daemon import catalog, stt as stt_mod

    catalog.STT_ENGINES[FAKE_STT_INFO.id] = FAKE_STT_INFO
    stt_mod._RECOGNIZERS[FAKE_STT_INFO.id] = stt_mod.RecognizerEntry(FakeSttRecognizer, lambda _config: True, False)
    return stt_mod.SttRuntime(config, log)
