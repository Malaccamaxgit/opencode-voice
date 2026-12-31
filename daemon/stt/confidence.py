"""Shared confidence gate for every STT engine.

Engines declare their confidence contract through SttCapabilities. The core
framework resolves the threshold, including language-specific calibration,
so the service never knows engine names or threshold tables.
"""

from __future__ import annotations

import math

from ..text_normalize import language_code
from .types import SttCapabilities

# Below this, at least one word was a guess. Measured on 960 noisy synthetic French and
# English clips: 55% of the wrong transcripts fell below it, and 4 of the 485 good ones.
UNCERTAIN_WORD_PROBABILITY = 0.15


def confidence_threshold(
    capabilities: SttCapabilities | None,
    language: str | None = None,
    *,
    fallback: float = UNCERTAIN_WORD_PROBABILITY,
) -> float:
    """Return the lowest-word threshold for the heard language."""
    if capabilities is None:
        return fallback
    code = language_code(language) if language else ""
    thresholds = capabilities.confidence_thresholds or {}
    if code and code in thresholds:
        return float(thresholds[code])
    if capabilities.confidence_threshold is not None:
        return float(capabilities.confidence_threshold)
    return fallback


def is_uncertain_result(
    capabilities: SttCapabilities | None,
    language: str | None,
    min_word_probability: float | None,
) -> bool:
    """True when the transcript must use the readback guard.

    ``requires_readback`` forces the guard for an engine without a usable
    confidence signal. Otherwise the resolved threshold applies.
    """
    if capabilities is not None and (capabilities.requires_readback or not capabilities.has_word_confidence):
        return True
    if min_word_probability is None:
        return True
    try:
        score = float(min_word_probability)
    except (TypeError, ValueError):
        return True
    if not math.isfinite(score):
        return True
    threshold = confidence_threshold(capabilities, language)
    return score < threshold
