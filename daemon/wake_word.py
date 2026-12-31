"""Resolve and match the optional spoken wake word."""

from __future__ import annotations

import re
from typing import Any

from .catalog import DEFAULT_TTS, SUPPORTED_LANGUAGES, TTS_ENGINES
from .text_normalize import normalize_phrase

AUTO_WAKE_WORD = "auto"
_TOKEN_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)


def configured_wake_word(config: dict[str, Any]) -> str:
    """Return the active phrase. Auto follows the primary configured voice name."""
    raw = config.get("wakeWord")
    if isinstance(raw, str):
        phrase = " ".join(raw.split())
        if phrase and phrase.lower() != AUTO_WAKE_WORD:
            return phrase
    engine_name = str(config.get("ttsEngine") or DEFAULT_TTS).strip().lower()
    info = TTS_ENGINES.get(engine_name) or TTS_ENGINES[DEFAULT_TTS]
    languages = config.get("languages")
    language = SUPPORTED_LANGUAGES[0]
    if isinstance(languages, (list, tuple)) and languages:
        candidate = str(languages[0]).lower()
        if candidate in info.voice_keys:
            language = candidate
    key = info.voice_keys.get(language) or next(iter(info.voice_keys.values()), "")
    default_id = info.default_voices.get(language, "")
    voice_id = str(config.get(key) or default_id) if key else default_id
    names = {voice.id: voice.name for voice in info.voices.get(language, ())}
    return names.get(voice_id, voice_id.title())


def _build_wake_aliases() -> tuple[frozenset[str], ...]:
    groups: list[frozenset[str]] = []
    for info in TTS_ENGINES.values():
        for voices in info.voices.values():
            for voice in voices:
                if not voice.wake_aliases:
                    continue
                names = {normalize_phrase(voice.name)}
                names.update(normalize_phrase(alias) for alias in voice.wake_aliases)
                names.discard("")
                if len(names) > 1:
                    groups.append(frozenset(names))
    return tuple(groups)


_WAKE_ALIASES = _build_wake_aliases()
_LEADING_SEPARATORS_RE = re.compile(r"^(?:[\s,;:!?…–—\"”»-]|\.(?=\s|$))+")


def _same_phrase(heard: str, wanted: str) -> bool:
    if heard == wanted:
        return True
    return any(heard in pair and wanted in pair for pair in _WAKE_ALIASES)


def split_wake_word(text: str, phrase: str) -> tuple[bool, str]:
    """Return whether the utterance starts with the wake phrase, and the command text after it.

    The phrase and command may be spoken in one breath: "Noémie, lance les tests."
    returns True and "lance les tests.". The wake phrase is removed; the rest is
    kept as spoken.
    """
    source = text or ""
    wanted = normalize_phrase(phrase or "").split()
    if not wanted:
        return False, ""
    heard: list[str] = []
    end = 0
    for match in _TOKEN_RE.finditer(source):
        heard.extend(normalize_phrase(match.group(0)).split())
        if len(heard) >= len(wanted):
            end = match.end()
            break
    if not end or not _same_phrase(" ".join(heard[: len(wanted)]), " ".join(wanted)):
        return False, ""
    rest = _LEADING_SEPARATORS_RE.sub("", source[end:]).strip()
    return True, rest if any(character.isalnum() for character in rest) else ""


def matches_wake_word(text: str, phrase: str) -> bool:
    """True only when the whole utterance is the wake phrase."""
    matched, remainder = split_wake_word(text, phrase)
    return matched and not remainder
