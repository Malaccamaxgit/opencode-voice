"""Shared language choice policy for every STT engine."""

from __future__ import annotations

from typing import Any, Callable, Mapping

import numpy as np

from ..languages import normalize_languages
from ..text_normalize import language_code

NEAR_TIE_MARGIN = 0.1
# Below this top score, language ID is too weak to justify overriding the top language for the primary bias.
PRIMARY_TIE_MIN_CONFIDENCE = 0.12


def choose_language(
    scores: Mapping[str, float] | None,
    languages: Any,
    primary: str | None = None,
    *,
    detected_language: str = "",
    detected_probability: float | None = None,
) -> tuple[str, dict[str, Any]]:
    """Pick the allowed language, breaking a near tie toward the primary TTS language.

    One allowed language is asserted and skips scoring entirely.
    """
    langs = normalize_languages(languages)
    if len(langs) == 1:
        return langs[0], {"detected_language": langs[0], "detected_probability": 1.0}
    primary_code = language_code(primary) if primary else ""
    if primary_code not in langs:
        primary_code = langs[0]
    probabilities = {str(code).lower(): float(value) for code, value in (scores or {}).items()}
    detected_code = str(detected_language or "").lower()
    if not detected_code and probabilities:
        detected_code = max(probabilities, key=lambda code: probabilities[code])
    if detected_probability is None:
        detected_probability = probabilities.get(detected_code, 0.0)
    allowed_scores = {code: probabilities.get(code, 0.0) for code in langs}
    ordered = sorted(langs, key=lambda code: allowed_scores[code], reverse=True)
    chosen = ordered[0]
    top_score = allowed_scores[ordered[0]]
    if (
        len(ordered) > 1
        and top_score >= PRIMARY_TIE_MIN_CONFIDENCE
        and top_score - allowed_scores[ordered[1]] < NEAR_TIE_MARGIN
        and primary_code in ordered[:2]
    ):
        chosen = primary_code
    return chosen, {
        "detected_language": detected_code,
        "detected_probability": round(float(detected_probability), 3),
    }


def resolve_language(
    audio: np.ndarray,
    languages: Any,
    primary: str | None,
    recognizer: Any,
    identifier: Any | None,
    log: Callable[[str], None],
) -> tuple[str, dict[str, Any]]:
    """Choose the language before transcription. Uses engine scores or a separate identifier."""
    langs = normalize_languages(languages)
    if len(langs) == 1:
        return choose_language(None, langs, primary)
    caps = recognizer.capabilities()
    scores: Mapping[str, float] | None = None
    detected = ""
    detected_probability: float | None = None
    try:
        source = recognizer if caps.has_language_id else identifier
        if source is not None:
            raw = source.identify(audio, langs)
            if isinstance(raw, Mapping):
                scores = {str(code).lower(): float(value) for code, value in raw.items()}
                detected = max(scores, key=lambda code: scores[code]) if scores else ""
                detected_probability = scores.get(detected, 0.0) if detected else 0.0
    except Exception as exc:
        log(f"WARN language detection failed, using {langs[0]}: {exc}")
        return langs[0], {"detected_language": "", "detected_probability": 0.0}
    if not scores:
        log(f"WARN language identification unavailable, using {langs[0]}")
        return langs[0], {"detected_language": "", "detected_probability": 0.0}
    return choose_language(
        scores,
        langs,
        primary,
        detected_language=detected,
        detected_probability=detected_probability,
    )
