"""TTS contract, registry and shared runtime."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from .. import audio_io
from ..catalog import DEFAULT_TTS, SUPPORTED_LANGUAGES, TTS_ENGINES, language_problem
from ..errors import InferenceWorkerError
from ..languages import normalize_languages
from .phonon import PhononSynthesizer, phonon_tts_installed
from .types import SpeechSynthesizer, SynthesisResult


@dataclass(frozen=True)
class SynthesizerEntry:
    factory: Callable[[dict[str, Any], Callable[[str], None]], SpeechSynthesizer]
    installed: Callable[[dict[str, Any]], bool]


_SYNTHESIZERS: dict[str, SynthesizerEntry] = {
    "phonon": SynthesizerEntry(PhononSynthesizer, phonon_tts_installed),
}


def available_engines() -> tuple[str, ...]:
    """Registered TTS engine names, in the order shown to users."""
    return tuple(_SYNTHESIZERS)


def installed_engines(config: dict[str, Any] | None = None) -> tuple[str, ...]:
    """TTS engines this machine can run now, from local files only."""
    current = config or {}
    return tuple(name for name, entry in _SYNTHESIZERS.items() if entry.installed(current))


STALL_FRAME_SECONDS = 0.02
STALL_RMS_THRESHOLD = 0.005
STALL_LIMIT_SECONDS = 2.0


def _shares_words(message: str, text: str) -> bool:
    """True when a word of four or more letters or digits from text is in message."""
    text_words = set(re.findall(r"\w{4,}", text.casefold()))
    if not text_words:
        return False
    message_words = set(re.findall(r"\w{4,}", message.casefold()))
    return bool(text_words & message_words)


def _longest_near_silence_seconds(samples: np.ndarray, sample_rate: int) -> float:
    frame_size = max(1, int(round(sample_rate * STALL_FRAME_SECONDS)))
    longest = 0.0
    current = 0.0
    for start in range(0, samples.size, frame_size):
        chunk = samples[start : start + frame_size]
        rms = float(np.sqrt(np.mean(np.square(chunk, dtype=np.float64))))
        duration = chunk.size / float(sample_rate)
        if rms < STALL_RMS_THRESHOLD:
            current += duration
            if current > longest:
                longest = current
        else:
            current = 0.0
    return longest


def engine_info(config: dict[str, Any]) -> Any:
    name = str(config.get("ttsEngine") or DEFAULT_TTS).strip().lower()
    return TTS_ENGINES.get(name)


def voices_by_language_data(info: Any, languages: list[str]) -> dict[str, list[dict[str, str]]]:
    return {
        language: [
            {
                "value": voice.id,
                "label": voice.label,
                "name": voice.name,
                "gender": voice.gender,
                "wakeAliases": list(voice.wake_aliases),
            }
            for voice in (info.voices.get(language, ()) if info else ())
        ]
        for language in languages
    }


def voice_config_keys_for(info: Any) -> dict[str, str]:
    return dict(info.voice_keys) if info else {}


def default_voice_for(
    info: Any,
    config: dict[str, Any],
    languages: list[str],
    language: str | None = None,
) -> str:
    primary = languages[0] if languages else SUPPORTED_LANGUAGES[0]
    lang = (language or primary).lower()
    voices = info.voices.get(lang, ()) if info else ()
    if not voices:
        lang = primary
        voices = info.voices.get(lang, ()) if info else ()
    if not voices:
        lang = SUPPORTED_LANGUAGES[0]
        voices = info.voices.get(lang, ()) if info else ()
    if not voices:
        return ""
    key = info.voice_keys.get(lang, "") if info else ""
    configured = str(config.get(key) or "") if key else ""
    ids = {voice.id for voice in voices}
    if configured in ids:
        return configured
    default = info.default_voices.get(lang, "") if info else ""
    return default if default in ids else voices[0].id


def defaults_for(info: Any, config: dict[str, Any], languages: list[str]) -> dict[str, str]:
    return {language: default_voice_for(info, config, languages, language) for language in languages}


class TtsRuntime:
    """Shared TTS facade: engine choice, voice resolution, sample checks and speed."""

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.log = log
        self.engine_name = str(config.get("ttsEngine") or DEFAULT_TTS).strip().lower()
        entry = _SYNTHESIZERS.get(self.engine_name)
        if entry is None:
            choices = ", ".join(_SYNTHESIZERS)
            raise RuntimeError(
                f"unknown TTS engine '{config.get('ttsEngine')}'. Available engines: {choices}. "
                "Edit config.json and restart."
            )
        self._config = dict(config)
        self.synthesizer: SpeechSynthesizer = entry.factory(dict(config), self.log)
        self.engine: str | None = None
        self.error: str | None = None
        self._info = engine_info(config)

    @property
    def config(self) -> dict[str, Any]:
        return dict(self._config)

    @config.setter
    def config(self, value: dict[str, Any]) -> None:
        self.reconfigure(value)

    @property
    def mode(self) -> str:
        return str(self.synthesizer.describe().get("mode", ""))

    @property
    def loaded_languages(self) -> tuple[str, ...]:
        return tuple(self.synthesizer.describe().get("languages", ()))

    @property
    def models(self) -> dict[str, Any]:
        return getattr(self.synthesizer, "models", {})

    @property
    def voices(self) -> list[str]:
        return getattr(self.synthesizer, "voices", [])

    def load(self) -> None:
        self.error = None
        try:
            if self._info is not None:
                problem = language_problem(self._info, self.languages())
                if problem:
                    raise ValueError(problem)
            self.synthesizer.load()
            self.engine = self.engine_name
        except Exception as exc:
            self.error = f"TTS load failed: {exc}"
            self.log(f"ERROR {self.error}")
            raise

    def reconfigure(self, config: dict[str, Any]) -> None:
        updated = dict(config)
        info = engine_info(updated) or self._info
        if info is not None:
            problem = language_problem(info, normalize_languages(updated.get("languages")))
            if problem:
                self.error = f"TTS load failed: {problem}"
                self.log(f"ERROR {self.error}")
                raise ValueError(problem)
        try:
            self.synthesizer.reconfigure(dict(updated))
        except Exception as exc:
            self.error = f"TTS load failed: {exc}"
            self.log(f"ERROR {self.error}")
            raise
        self._config = updated

    def describe(self) -> dict[str, Any]:
        try:
            described = dict(self.synthesizer.describe())
        except Exception:
            described = {}
        return {
            "engine": self.engine,
            "mode": described.get("mode", ""),
            "languages": self.languages(),
            "device": str(described.get("device") or ""),
            "compute": str(described.get("compute") or ""),
            "warning": described.get("warning") or None,
        }

    def languages(self) -> list[str]:
        return normalize_languages(self.config.get("languages"))

    def primary_language(self) -> str:
        return self.languages()[0]

    def voice_key(self, language: str) -> str:
        return self._info.voice_keys.get((language or "fr").lower(), "") if self._info else ""

    def voices_by_language(self) -> dict[str, list[dict[str, str]]]:
        return voices_by_language_data(self._info, self.languages())

    def voice_config_keys(self) -> dict[str, str]:
        return voice_config_keys_for(self._info)

    def default_voice(self, language: str | None = None) -> str:
        return default_voice_for(self._info, self.config, self.languages(), language)

    def resolve_voice(self, language: str | None = None, voice: str | None = None) -> str:
        lang = (language or self.primary_language()).lower()
        allowed = {item.id for item in (self._info.voices.get(lang, ()) if self._info else ())}
        chosen = str(voice or "")
        return chosen if chosen in allowed else self.default_voice(lang)

    def defaults(self) -> dict[str, str]:
        return defaults_for(self._info, self.config, self.languages())

    def synthesize(
        self,
        text: str,
        language: str | None = None,
        voice: str | None = None,
        speed: float | None = None,
    ) -> tuple[np.ndarray, int]:
        if self.engine != self.engine_name:
            raise RuntimeError("TTS engine is not loaded")
        lang = (language or self.primary_language()).lower()
        supported = self._info.voices if self._info else {}
        if lang not in supported:
            problem = language_problem(self._info, [lang]) if self._info is not None else None
            raise ValueError(problem or f"TTS language '{lang}' is not supported")
        chosen = self.resolve_voice(lang, voice)
        samples: np.ndarray | None = None
        rate = 0
        for attempt in range(2):
            try:
                result = self.synthesizer.synthesize(text, language=lang, voice=chosen)
            except FileNotFoundError as exc:
                self.error = f"TTS load failed: {exc}"
                self.log(f"ERROR {self.error}")
                raise
            except Exception as exc:
                if not isinstance(exc, InferenceWorkerError) and _shares_words(str(exc), text):
                    raise RuntimeError(f"{self.engine_name} synthesis failed ({type(exc).__name__})") from None
                raise
            candidate = np.asarray(result.samples)
            if candidate.ndim != 1:
                raise RuntimeError("TTS samples must be a one-dimensional mono array")
            candidate = candidate.astype(np.float32, copy=False)
            if candidate.size == 0:
                raise RuntimeError(f"{self.engine_name} returned no audio")
            if not np.isfinite(candidate).all():
                raise RuntimeError("TTS returned non-finite audio")
            candidate_rate = int(result.sample_rate)
            if candidate_rate <= 0:
                raise RuntimeError("TTS returned an invalid sample rate")
            stall = _longest_near_silence_seconds(candidate, candidate_rate)
            if stall <= STALL_LIMIT_SECONDS:
                samples = candidate
                rate = candidate_rate
                break
            if attempt == 0:
                self.log(f"WARN TTS near-silence {stall:.2f}s; retrying once")
                continue
            self.log(f"ERROR TTS near-silence {stall:.2f}s; retry stalled")
            raise RuntimeError(f"TTS stalled on near-silence ({stall:.2f}s) after retry")
        if samples is None:
            raise RuntimeError("TTS returned no audio")
        if speed is None:
            try:
                speed = float(self.config.get("speed", 1.0))
            except (TypeError, ValueError):
                speed = 1.0
        return audio_io.time_stretch(samples, speed, rate), rate

    def close(self) -> None:
        self.synthesizer.close()


def create_tts(config: dict[str, Any], log: Callable[[str], None]) -> Any:
    from ..inference_worker import IsolatedTtsEngine

    return IsolatedTtsEngine(config, log)


__all__ = [
    "SpeechSynthesizer",
    "SynthesisResult",
    "SynthesizerEntry",
    "TtsRuntime",
    "available_engines",
    "create_tts",
    "installed_engines",
]
