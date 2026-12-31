"""Shared language normalization for config, speech and recognition policy."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .catalog import SUPPORTED_LANGUAGES
from .text_normalize import language_code


def normalize_languages(languages: Any, default: Sequence[str] = SUPPORTED_LANGUAGES) -> list[str]:
    """Return unique supported language codes in the order given."""
    if isinstance(languages, str):
        raw: Any = [part for part in languages.replace(",", " ").split() if part]
    elif isinstance(languages, (list, tuple)):
        raw = languages
    else:
        raw = default
    result: list[str] = []
    for item in raw:
        code = language_code(item)
        if code in SUPPORTED_LANGUAGES and code not in result:
            result.append(code)
    return result or list(default)


def spoken_languages(config: Mapping[str, Any] | None) -> list[str]:
    """Return spokenLanguages, or languages when spokenLanguages is empty."""
    cfg = config or {}
    return normalize_languages(cfg.get("spokenLanguages") or cfg.get("languages"))
