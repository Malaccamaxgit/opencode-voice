"""Phonon 40m adapter. Only this file imports ptts."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ..catalog import TTS_ENGINES
from ..languages import normalize_languages
from ..paths import models_dir
from .types import SynthesisResult

PHONON_MODES = ("dedicated", "multilingual")
DEFAULT_PHONON_MODE = "dedicated"
PHONON_THREADS = 4

_PTTS_THREADS_SET = False
_PHONON_INFO = TTS_ENGINES["phonon"]
PHONON_MODEL_FILES = tuple(asset.remote for asset in _PHONON_INFO.assets["fr"])
_VOICES_BY_LANGUAGE = _PHONON_INFO.voices
_VOICE_NAMES = {
    language: {voice.id: voice.name for voice in voices} for language, voices in _VOICES_BY_LANGUAGE.items()
}


def phonon_model_dir(model: str) -> Path:
    """Local folder for ``fr``, ``en`` or ``multilingual``."""
    return models_dir() / f"phonon-{model}"


def phonon_tts_installed(config: dict[str, Any]) -> bool:
    """Check local model and voice files for the configured languages and mode. Loads no model."""
    mode = str(config.get("phononModel") or DEFAULT_PHONON_MODE).strip().lower()
    if mode not in PHONON_MODES:
        mode = DEFAULT_PHONON_MODE
    languages = normalize_languages(config.get("languages"))
    if mode == "multilingual":
        plan = [("multilingual", list(languages))]
    else:
        plan = [(language, [language]) for language in languages if language in _VOICES_BY_LANGUAGE]
        if not plan:
            return False
    for folder_name, voice_languages in plan:
        folder = phonon_model_dir(folder_name)
        if any(not (folder / name).is_file() for name in PHONON_MODEL_FILES):
            return False
        for language in voice_languages:
            for voice in _VOICES_BY_LANGUAGE.get(language, ()):
                asset = voice.asset
                if asset is None:
                    return False
                if not (models_dir() / asset.local).is_file():
                    return False
    return True


class PhononSynthesizer:
    """Phonon 40m adapter: local models, voice files, audio at speed 1.0."""

    engine = "phonon"

    def __init__(self, config: dict[str, Any], log: Callable[[str], None]):
        self.config = dict(config)
        self.log = log
        self.models: dict[str, Any] = {}
        self.mode = ""
        self.loaded_languages: tuple[str, ...] = ()
        self.voices: list[str] = []
        self._load_lock = threading.Lock()

    def _configured_mode(self) -> str:
        mode = str(self.config.get("phononModel") or DEFAULT_PHONON_MODE).strip().lower()
        return mode if mode in PHONON_MODES else DEFAULT_PHONON_MODE

    def _configured_languages(self) -> list[str]:
        return normalize_languages(self.config.get("languages"))

    def primary_language(self) -> str:
        return self._configured_languages()[0]

    @staticmethod
    def _required_voices(language: str) -> list[tuple[str, Path]]:
        result: list[tuple[str, Path]] = []
        for voice in _VOICES_BY_LANGUAGE.get(language, ()):
            asset = voice.asset
            if asset is None:
                raise FileNotFoundError(f"Phonon voice asset is missing for {voice.id}")
            path = models_dir() / asset.local
            if not path.is_file():
                raise FileNotFoundError(
                    f"Phonon voice file is missing: {path}. "
                    "Run scripts/download_assets.py --phonon after accepting the gated model terms."
                )
            result.append((voice.name, path))
        return result

    def _load_plan(self, mode: str, languages: list[str]) -> list[tuple[str, str, list[str]]]:
        if mode == "multilingual":
            return [("multilingual", "multilingual", list(languages))]
        return [(language, language, [language]) for language in languages if language in _VOICES_BY_LANGUAGE]

    def _build_models(self, mode: str, languages: list[str]) -> tuple[dict[str, Any], list[str]]:
        global _PTTS_THREADS_SET
        import ptts

        if not _PTTS_THREADS_SET:
            ptts.set_num_threads(PHONON_THREADS)
            _PTTS_THREADS_SET = True
        started = time.time()
        models: dict[str, Any] = {}
        plan = self._load_plan(mode, languages)
        if not plan:
            raise RuntimeError("No Phonon language is configured")
        for key, folder_name, voice_languages in plan:
            folder = phonon_model_dir(folder_name)
            missing = [name for name in PHONON_MODEL_FILES if not (folder / name).is_file()]
            if missing:
                raise FileNotFoundError(
                    f"Phonon model is missing in {folder}: {', '.join(missing)}. "
                    "Run scripts/download_assets.py --phonon after accepting the gated model terms."
                )
            voices: list[tuple[str, Path]] = []
            for language in voice_languages:
                voices.extend(self._required_voices(language))
            model = ptts.TTS(str(folder), lang="none", quant="q8")
            for name, path in voices:
                model.add_voice(name, str(path))
            models[key] = model
        self.log(
            f"TTS engine phonon loaded mode={mode} languages={','.join(languages)} "
            f"models={len(models)} voices={sum(len(_VOICES_BY_LANGUAGE.get(code, ())) for code in languages)} "
            f"in {time.time() - started:.1f}s"
        )
        return models, [voice.id for language in languages for voice in _VOICES_BY_LANGUAGE.get(language, ())]

    def _apply_models(self, mode: str, languages: list[str], models: dict[str, Any], voices: list[str]) -> None:
        self.models = models
        self.mode = mode
        self.loaded_languages = tuple(languages)
        self.voices = voices

    def _is_loaded(self, mode: str, languages: list[str]) -> bool:
        return self.mode == mode and set(languages).issubset(self.loaded_languages)

    def _load_models(self, mode: str, languages: list[str]) -> None:
        with self._load_lock:
            if self._is_loaded(mode, languages):
                return
            models, voices = self._build_models(mode, languages)
            self._apply_models(mode, languages, models, voices)

    def _desired_languages(self, extra_languages: list[str] | None = None) -> list[str]:
        languages = self._configured_languages()
        for code in list(self.loaded_languages) + list(extra_languages or []):
            if code in _VOICES_BY_LANGUAGE and code not in languages:
                languages.append(code)
        return languages

    def _ensure_loaded(self, extra_languages: list[str] | None = None) -> None:
        mode = self._configured_mode()
        languages = self._desired_languages(extra_languages)
        if self._is_loaded(mode, languages):
            return
        self._load_models(mode, languages)

    def load(self) -> None:
        self._load_models(self._configured_mode(), self._desired_languages())

    def reconfigure(self, config: dict[str, Any]) -> None:
        self.config = dict(config)
        self._ensure_loaded()

    def _voice_name(self, language: str, voice: str) -> str:
        names = _VOICE_NAMES.get(language, {})
        if voice not in names:
            raise RuntimeError(f"Unknown Phonon voice '{voice}' for language '{language}'")
        return names[voice]

    def synthesize(self, text: str, *, language: str, voice: str) -> SynthesisResult:
        lang = (language or self.primary_language()).lower()
        if lang not in _VOICES_BY_LANGUAGE:
            lang = self.primary_language()
        self._ensure_loaded([lang])
        voice_name = self._voice_name(lang, voice)
        model_key = "multilingual" if self.mode == "multilingual" else lang
        model = self.models.get(model_key)
        if model is None:
            raise RuntimeError(f"Phonon {lang} model is not loaded")
        wav = model.synth(text, voice=voice_name)
        samples = np.asarray(wav, dtype=np.float32)
        rate = int(getattr(model, "sample_rate", 24000) or 24000)
        return SynthesisResult(samples=samples, sample_rate=rate)

    def describe(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "mode": self.mode,
            "languages": list(self.loaded_languages),
            "device": "cpu",
        }

    def close(self) -> None:
        self.models = {}
        self.mode = ""
        self.loaded_languages = ()
        self.voices = []
