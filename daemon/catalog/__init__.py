"""Static engine catalogue: identifiers, voices, settings and texts."""

from __future__ import annotations

from collections.abc import Iterable

from . import stt_phonon, stt_whisper, tts_phonon
from .types import SUPPORTED_LANGUAGES, AssetFile, EngineInfo, LocalText, SettingSpec, Voice

DEFAULT_STT = "phonon"
DEFAULT_TTS = "phonon"
STT_ENGINES: dict[str, EngineInfo] = {
    stt_phonon.INFO.id: stt_phonon.INFO,
    stt_whisper.INFO.id: stt_whisper.INFO,
}
TTS_ENGINES: dict[str, EngineInfo] = {
    tts_phonon.INFO.id: tts_phonon.INFO,
}


def language_problem(info: EngineInfo, languages: Iterable[str]) -> str | None:
    missing = [code for code in languages if code not in info.languages]
    if not missing:
        return None
    return (
        f"engine '{info.id}' does not support: {', '.join(missing)}. "
        f"It supports: {', '.join(info.languages)}. Change the languages in config.json or select another engine."
    )


__all__ = [
    "AssetFile",
    "DEFAULT_STT",
    "DEFAULT_TTS",
    "EngineInfo",
    "LocalText",
    "STT_ENGINES",
    "SUPPORTED_LANGUAGES",
    "SettingSpec",
    "TTS_ENGINES",
    "Voice",
    "language_problem",
]
