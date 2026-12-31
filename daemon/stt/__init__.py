"""STT engine registry and the engine-neutral runtime used by the service."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from ..catalog import DEFAULT_STT, STT_ENGINES, language_problem
from ..languages import normalize_languages, spoken_languages
from ..text_normalize import language_code
from .confidence import confidence_threshold, is_uncertain_result
from .language import resolve_language
from .phonon import PhononRecognizer, phonon_runtime_available
from .types import LanguageIdentifier, SpeechRecognizer, SttCapabilities, SttResult
from .whisper import WhisperRecognizer, whisper_runtime_available

__all__ = [
    "RecognizerEntry",
    "SttResult",
    "SttRuntime",
    "available_engines",
    "confidence_threshold",
    "create_recognizer",
    "create_stt",
    "installed_engines",
    "is_uncertain_result",
    "phonon_runtime_available",
    "whisper_runtime_available",
]


@dataclass(frozen=True)
class RecognizerEntry:
    factory: Callable[..., SpeechRecognizer]
    installed: Callable[[dict[str, Any]], bool]
    isolate: bool  # True: run SttRuntime in a child. False: the adapter has its own killable process.


def _engine_setting_default(engine: str, key: str) -> str:
    info = STT_ENGINES.get(engine)
    if info is None:
        return ""
    for spec in info.settings:
        if spec.key == key:
            return spec.default
    return ""


def _phonon_installed(config: dict[str, Any]) -> bool:
    return phonon_runtime_available(spoken_languages(config))


def _whisper_installed(config: dict[str, Any]) -> bool:
    return whisper_runtime_available(str(config.get("sttModel") or _engine_setting_default("whisper", "sttModel")))


_RECOGNIZERS: dict[str, RecognizerEntry] = {
    "phonon": RecognizerEntry(PhononRecognizer, _phonon_installed, False),
    "whisper": RecognizerEntry(WhisperRecognizer, _whisper_installed, True),
}


def available_engines() -> tuple[str, ...]:
    """Registered engine names, in the order shown to users."""
    return tuple(_RECOGNIZERS)


def installed_engines(config: dict[str, Any] | None = None) -> tuple[str, ...]:
    """Engines this machine can run now, according to each engine's installed check."""
    current = config or {}
    return tuple(name for name, entry in _RECOGNIZERS.items() if entry.installed(current))


def create_recognizer(engine: str, config: dict[str, Any], log: Callable[[str], None]) -> SpeechRecognizer:
    name = str(engine or DEFAULT_STT).strip().lower()
    entry = _RECOGNIZERS.get(name)
    if entry is None:
        choices = ", ".join(available_engines())
        raise RuntimeError(
            f"unknown STT engine '{engine}'. Available engines: {choices}. Edit config.json and restart."
        )
    return entry.factory(config, log)


def create_stt(config: dict[str, Any], log: Callable[[str], None]) -> Any:
    """Return an in-process SttRuntime or the isolated proxy for the configured engine."""
    name = str(config.get("sttEngine") or DEFAULT_STT).strip().lower()
    entry = _RECOGNIZERS.get(name)
    if entry is None:
        choices = ", ".join(available_engines())
        raise RuntimeError(
            f"unknown STT engine '{config.get('sttEngine')}'. Available engines: {choices}. Edit config.json and restart."
        )
    if entry.isolate:
        from ..inference_worker import IsolatedSttRuntime

        return IsolatedSttRuntime(config, log)
    return SttRuntime(config, log)


class SttRuntime:
    """High-level STT facade: shared language policy, one active recognizer, stable health fields."""

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.config = dict(config)
        self.log = log
        self.engine_name = str(self.config.get("sttEngine") or DEFAULT_STT).strip().lower()
        self.recognizer: SpeechRecognizer = create_recognizer(self.engine_name, self.config, self.log)
        self.identifier: LanguageIdentifier | None = self.recognizer.make_identifier()

    @property
    def device(self) -> str:
        return str(self.recognizer.device)

    @property
    def compute_type(self) -> str:
        return str(self.recognizer.compute_type)

    @property
    def warning(self) -> str | None:
        return self.recognizer.warning

    def reconfigure(self, config: dict[str, Any]) -> None:
        self.config = dict(config)
        self.recognizer.reconfigure(dict(self.config))

    def load(self) -> None:
        try:
            self.recognizer.load()
            self.validate_languages(spoken_languages(self.config))
            if self.identifier is not None:
                self.identifier.load()
        except Exception as exc:
            self.close()
            self.log(f"ERROR STT load failed: {exc}")
            raise

    def validate_languages(self, languages: Any) -> None:
        normalized = normalize_languages(languages)
        info = STT_ENGINES.get(self.engine_name)
        if info is not None:
            problem = language_problem(info, normalized)
            if problem:
                raise ValueError(problem)
        self.recognizer.validate_languages(normalized)

    def transcribe(
        self,
        audio: np.ndarray,
        languages: Any = None,
        language: str | None = None,
    ) -> SttResult:
        started = time.time()
        spoken = languages or spoken_languages(self.config)
        langs = normalize_languages(spoken)
        self.validate_languages(langs)
        primary_list = normalize_languages(self.config.get("languages") or langs)
        primary = primary_list[0] if primary_list else langs[0]
        requested = language_code(language)
        if requested:
            chosen = requested
            detection = {"detected_language": chosen, "detected_probability": 1.0}
        else:
            chosen, detection = resolve_language(
                audio,
                langs,
                primary,
                self.recognizer,
                self.identifier,
                self.log,
            )
        result = self.recognizer.transcribe(audio, language=chosen)
        if not result.language:
            result.language = chosen
        result.detected_language = str(detection.get("detected_language", ""))
        result.detected_probability = float(detection.get("detected_probability", 0.0) or 0.0)
        result.transcribe_ms = int(round((time.time() - started) * 1000))
        return result

    def describe(self) -> dict[str, Any]:
        described = dict(self.recognizer.describe())
        described.setdefault("engine", self.engine_name)
        caps = self.capabilities()
        described["has_language_id"] = caps.has_language_id
        described["has_word_confidence"] = caps.has_word_confidence
        described["needs_gpu"] = caps.needs_gpu
        described["supported_devices"] = list(caps.supported_devices)
        described["requires_readback"] = caps.requires_readback
        described["confidence_threshold"] = caps.confidence_threshold
        described["confidence_thresholds"] = (
            dict(caps.confidence_thresholds) if caps.confidence_thresholds is not None else None
        )
        spoken = spoken_languages(self.config)
        if len(spoken) == 1:
            described["language_id"] = "fixed"
        elif self.identifier is not None:
            described["language_id"] = str(self.identifier.name)
        else:
            described.setdefault("language_id", "engine" if caps.has_language_id else "none")
        return described

    def capabilities(self) -> SttCapabilities:
        return self.recognizer.capabilities()

    def close(self) -> None:
        try:
            self.recognizer.close()
        finally:
            if self.identifier is not None:
                self.identifier.close()
