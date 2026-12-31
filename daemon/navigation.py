"""Exact matching of short navigation words for setup."""

from __future__ import annotations

from typing import Any, Iterable

from .text_normalize import normalize_phrase

_POLITE = tuple(
    tuple(normalize_phrase(phrase).split())
    for phrase in ("please", "s'il te plaît", "s'il vous plaît", "ok", "merci", "thanks")
)


def _strip_polite(tokens: list[str]) -> list[str]:
    changed = True
    while changed and tokens:
        changed = False
        for phrase in _POLITE:
            width = len(phrase)
            if not width:
                continue
            if tuple(tokens[:width]) == phrase:
                tokens = tokens[width:]
                changed = True
            if tuple(tokens[-width:]) == phrase:
                tokens = tokens[:-width]
                changed = True
    return tokens


def match_exact(transcript: str, options: Iterable[Any]) -> dict[str, Any] | None:
    """Return the one option whose normalized label or alias equals the transcript, ignoring politeness."""
    opts = [option for option in options if isinstance(option, dict) and option.get("label")]
    tokens = _strip_polite(normalize_phrase(transcript).split())
    if not tokens:
        return None
    wanted = " ".join(tokens)
    matches: list[int] = []
    for index, option in enumerate(opts):
        names = [str(option.get("label", ""))]
        names.extend(str(alias) for alias in (option.get("aliases") or []))
        if any(normalize_phrase(name) == wanted for name in names):
            matches.append(index)
    if len(matches) == 1:
        return opts[matches[0]]
    return None
